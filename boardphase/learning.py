"""Local empirical repair journal; feedback prioritizes only existing safe rules.

Never stores entire board, model hypotheses, raw netlist or changes the checks.
Saved hashes prove consistency, not signed authenticity or physical performance.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .board_context import hash_json, read_artifact
from .repair_report import build_report
from .kicad import verify as verify_kicad

SCHEMA = "boardphase.learning/1"


class JournalError(ValueError):
    pass


class LearningJournal:
    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.parent.is_dir() or self.path.is_symlink():
            raise JournalError("学习数据库父目录必须存在且不能是符号链接文件")
        existed = self.path.exists()
        with sqlite3.connect(self.path) as db:
            if existed:
                row = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='bp_meta'").fetchone()
                if not row or db.execute("SELECT value FROM bp_meta WHERE key='schema'").fetchone() != (SCHEMA,):
                    raise JournalError("拒绝修改其他 SQLite 数据库")
            else:
                db.executescript("""
                CREATE TABLE bp_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE bp_trials(case_id TEXT PRIMARY KEY,engine TEXT,engine_version TEXT,
                    rule TEXT,kind TEXT,design_key TEXT,outcome TEXT,proof TEXT,conflict INTEGER DEFAULT 0);
                CREATE TABLE bp_runs(run_id TEXT PRIMARY KEY,engine TEXT,scope TEXT,accepted INTEGER,
                    rolled_back INTEGER,proof TEXT);
                CREATE TABLE bp_cgk(receipt_id TEXT PRIMARY KEY,claim TEXT,source_a TEXT,source_b TEXT,
                    scope TEXT);
                """)
                db.execute("INSERT INTO bp_meta VALUES('schema',?)",(SCHEMA,))

    def ingest(self, root: Path) -> dict:
        root=Path(root).resolve()
        report=build_report(root)  # never trust a supplied standalone report JSON
        if report["verification"]!="evidence_consistent" or report["candidate_verification"]!="candidate_files_verified":
            raise JournalError("学习要求完整修复证据和候选文件哈希一致")
        attempts=report["attempts"]
        if report["engine"]=="KiCad":
            source, source_sha=read_artifact(root/"source-check.json")
            verify_kicad(source)
            if source["sha256"]!=report["evidence"]["source_sha256"]:
                raise JournalError("源证据发生变化")
            # Stable design/content fingerprint, not engine dates; rerunning
            # the identical source/plan must not inflate observed sample count.
            design=hash_json(source["project_files"])
            run_key=hash_json([design,source["engine_version"],source["result"]["policy"],
                               [(a["kind"],a["rule"],a["uuid"],a["parameters"],a["status"])
                                for a in attempts]])
        else:
            summary,_=read_artifact(root/"repair.json")
            design=hash_json(summary.get("source_files_sha256",{}))
            run_key=hash_json([design,"EasyEDA",[(a["kind"],a["rule"],a["uuid"],a["parameters"],a["status"])
                                              for a in attempts]])
            source_sha=None
        added,conflicts,ignored=0,0,0
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT OR IGNORE INTO bp_runs VALUES(?,?,?,?,?,?)",
                       (run_key,report["engine"],"independent_trials_available" if report["engine"]=="KiCad"
                        else "aggregate_native_recheck_only",report["counts"]["accepted"],
                        report["counts"]["rolled_back"],hash_json(report["evidence"])))
            if report["engine"]=="KiCad":
                for i,a in enumerate(attempts):
                    proof=a["evidence"]
                    valid=(a["status"]=="accepted_candidate" and a["verification"]=="trial_consistent"
                           and proof.get("trial_sha256")) or (
                           a["status"]=="rolled_back" and a["verification"]=="rollback_consistent"
                           and proof.get("trial_sha256") and proof.get("rollback_sha256"))
                    if not valid:
                        ignored+=1
                        continue
                    # Case includes rule and requested parameters, excluding
                    # result-dependent "retained" field. Opposite outcomes on
                    # the same case become conflict, not extra votes.
                    params={k:v for k,v in a["parameters"].items() if k!="retained"}
                    # Determine correct pre-attempt PCB fingerprint from the saved chain,
                    # not just whole-project input. No arbitrary file names from the model.
                    previous=root/"initial.json"
                    for j in range(i-1,-1,-1):
                        old=attempts[j]
                        if old["status"]=="accepted_candidate":
                            previous=root/f"attempt-{j:02d}-check.json";break
                        if old["status"]=="rolled_back":
                            previous=root/f"attempt-{j:02d}-rollback.json";break
                    pre,_=read_artifact(previous)
                    verify_kicad(pre)
                    if pre["sha256"]!=proof["before_sha256"]:
                        raise JournalError("试修前证据链发生变化")
                    case=hash_json([pre["project_files"],pre["engine_version"],pre["result"]["policy"],
                                    a["kind"],a["rule"],a["uuid"],params])
                    outcome=a["status"]
                    existed=db.execute("SELECT outcome,conflict FROM bp_trials WHERE case_id=?",(case,)).fetchone()
                    if existed:
                        if existed[0]!=outcome and not existed[1]:
                            db.execute("UPDATE bp_trials SET conflict=1 WHERE case_id=?",(case,))
                            conflicts+=1
                        else:
                            ignored+=1
                        continue
                    db.execute("INSERT INTO bp_trials VALUES(?,?,?,?,?,?,?,?,0)",
                               (case,"KiCad",source["engine_version"],a["rule"],a["kind"],design,
                                outcome,hash_json([source_sha,proof])))
                    added+=1
            else:
                # Native v1.0 has independent aggregate before/reopen-after,
                # not a separate signed engine snapshot per trial. Record run
                # feedback, but do NOT learn per-rule trial acceptance from it.
                ignored=len(attempts)
        return {"schema":SCHEMA,"run_id":run_key,"added_verified_trials":added,
                "conflicting_cases":conflicts,"ignored_or_duplicate_trials":ignored,
                "aggregate_feedback_recorded":True,"network_calls":0,
                "scope":"artifact_consistency_not_electrical_truth","report_counts":report["counts"]}

    def strategy(self, engine: str = "KiCad") -> dict:
        with sqlite3.connect(self.path) as db:
            rows=db.execute("""
              SELECT engine,engine_version,rule,kind,
                SUM(CASE WHEN outcome='accepted_candidate' AND conflict=0 THEN 1 ELSE 0 END),
                SUM(CASE WHEN outcome='rolled_back' AND conflict=0 THEN 1 ELSE 0 END),
                COUNT(DISTINCT CASE WHEN conflict=0 THEN design_key END),
                SUM(conflict)
              FROM bp_trials WHERE engine=? GROUP BY engine,engine_version,rule,kind
              ORDER BY engine_version,rule,kind
            """,(engine,)).fetchall()
            native=db.execute("SELECT COUNT(*),COALESCE(SUM(accepted),0),COALESCE(SUM(rolled_back),0) FROM bp_runs WHERE scope='aggregate_native_recheck_only'").fetchone()
        priorities=[]
        for e,v,rule,kind,a,b,boards,conflicts in rows:
            total=a+b
            # Only order existing supported candidates, never change thresholds,
            # permitted rules, rollback requirements, or make success estimates.
            caution=bool(b or conflicts)
            preference=1 if caution else -1 if a>=3 and boards>=2 else 0
            priorities.append({"engine":e,"engine_version":v,"rule":rule,"kind":kind,
                               "accepted_observations":a,"rollback_observations":b,
                               "distinct_source_design_digests":boards,"conflicting_cases":conflicts,
                               "priority_weight":preference,
                               "advice":"prioritize_manual_review" if caution else
                               "prefer_existing_repair_order" if preference<0 else "insufficient_history"})
        return {"schema":SCHEMA,"priorities":priorities,
                "native_aggregate":{"runs":native[0],"accepted":native[1],"rolled_back":native[2],
                                    "scope":"not_per_trial_training"},
                "safety":"排序参考；不会增加修复权限或降低任何规则、网表、回滚门槛"}

    def remember_cgk(self, receipt: dict) -> bool:
        with sqlite3.connect(self.path) as db:
            cursor=db.execute("INSERT OR IGNORE INTO bp_cgk VALUES(?,?,?,?,?)",
                              (receipt["receipt_id"],receipt["claim"],*receipt["source_hashes"],
                               receipt["scope"]))
            return cursor.rowcount==1

    def cgk_receipts(self, limit: int = 20) -> list[dict]:
        with sqlite3.connect(self.path) as db:
            rows=db.execute("SELECT receipt_id,claim,source_a,source_b,scope FROM bp_cgk ORDER BY receipt_id LIMIT ?",(limit,)).fetchall()
        return [{"receipt_id":i,"claim":c,"source_hashes":[a,b],"scope":s} for i,c,a,b,s in rows]
