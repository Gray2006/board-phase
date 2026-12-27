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

            # Additive migration for existing 1.1 journals. No changes to old
            # repair samples or CGK receipts, and no raw board content stored.
            db.executescript("""
            CREATE TABLE IF NOT EXISTS bp_trial_context(
                case_id TEXT PRIMARY KEY,context TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS bp_board_snapshots(
                board_key TEXT NOT NULL,snapshot_id TEXT NOT NULL,
                first_artifact TEXT NOT NULL,receipt TEXT NOT NULL,
                PRIMARY KEY(board_key,snapshot_id));
            CREATE TABLE IF NOT EXISTS bp_board_observations(
                board_key TEXT NOT NULL,artifact_sha TEXT NOT NULL,
                snapshot_id TEXT NOT NULL,
                PRIMARY KEY(board_key,artifact_sha));
            """)

    @staticmethod
    def _board_key(key: str) -> str:
        if not isinstance(key,str) or not 1<=len(key)<=64 or not key.isprintable() or not key.strip():
            raise JournalError("板子标识应为 1–64 个可打印字符")
        return key

    def remember_board(self, path: Path, board_key: str) -> dict:
        from .board_topology import BoardTopology
        key=self._board_key(board_key)
        s=BoardTopology(path).snapshot()  # replay original evidence, never trust supplied digest
        receipt={k:s[k] for k in ("schema","evidence_schema","topology_sha256",
                                  "bounded_metadata_sha256","snapshot_id","structural_counts",
                                  "scope")}
        with sqlite3.connect(self.path) as db:
            previous=db.execute("SELECT snapshot_id FROM bp_board_snapshots WHERE board_key=? ORDER BY rowid DESC LIMIT 1",(key,)).fetchone()
            old=db.execute("SELECT snapshot_id FROM bp_board_observations WHERE board_key=? AND artifact_sha=?",
                           (key,s["artifact_sha256"])).fetchone()
            if old and old[0]!=s["snapshot_id"]:
                raise JournalError("相同证据对应不同结构指纹，需重新核查版本")
            added=db.execute("INSERT OR IGNORE INTO bp_board_snapshots VALUES(?,?,?,?)",
                             (key,s["snapshot_id"],s["artifact_sha256"],json.dumps(receipt,sort_keys=True))).rowcount==1
            observation=db.execute("INSERT OR IGNORE INTO bp_board_observations VALUES(?,?,?)",
                                   (key,s["artifact_sha256"],s["snapshot_id"])).rowcount==1
        return {"schema":"boardphase.board-history/1","board_key":key,"snapshot":s,
                "new_snapshot":added,"new_evidence_artifact":observation,
                "last_new_snapshot_id":previous[0] if previous else None,
                "scope":"operator_key_not_proven_board_identity; repeated captures_not_independent_samples",
                "network_calls":0}

    def board_history(self, board_key: str, offset: int=0, limit: int=32) -> dict:
        key=self._board_key(board_key)
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100:
            raise JournalError("无效历史分页参数")
        with sqlite3.connect(self.path) as db:
            total=db.execute("SELECT COUNT(*) FROM bp_board_snapshots WHERE board_key=?",(key,)).fetchone()[0]
            rows=db.execute("""
              SELECT s.receipt,s.first_artifact,
                     (SELECT COUNT(*) FROM bp_board_observations o WHERE o.board_key=s.board_key AND o.snapshot_id=s.snapshot_id)
              FROM bp_board_snapshots s WHERE s.board_key=? ORDER BY s.rowid DESC LIMIT ? OFFSET ?
            """,(key,limit,offset)).fetchall()
        return {"schema":"boardphase.board-history/1","board_key":key,"total":total,
                "offset":offset,"limit":limit,"next_offset":offset+limit if offset+limit<total else None,
                "items":[{**json.loads(r),"first_artifact_sha256":sha,"distinct_evidence_artifacts":n} for r,sha,n in rows],
                "scope":"hashes_and_counts_not_raw_netlists_or_independent_physical_evidence",
                "network_calls":0}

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
        added,conflicts,ignored,context_added=0,0,0,0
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
                    from .repair import priority_context
                    # Parameter context is reconstructed only from an already
                    # verified plan in the original evidence chain. Historical
                    # rows can be upgraded by re-ingesting the saved transaction.
                    plan={"kind":a["kind"]}
                    if a["kind"]=="minimum_width":
                        plan["min_width_mm"]=params["trial_mm"]
                    else:
                        plan.update(dx_mm=params["delta_x_mm"],dy_mm=params["delta_y_mm"])
                    context=priority_context(plan)
                    existing_context=db.execute("SELECT context FROM bp_trial_context WHERE case_id=?",(case,)).fetchone()
                    if existing_context and existing_context[0]!=context:
                        raise JournalError("已有案例的参数上下文发生冲突")
                    context_added+=db.execute("INSERT OR IGNORE INTO bp_trial_context VALUES(?,?)",(case,context)).rowcount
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
                "added_verified_contexts":context_added,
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
            contextual=db.execute("""
              SELECT t.engine,t.engine_version,t.rule,t.kind,c.context,
                SUM(CASE WHEN t.outcome='accepted_candidate' AND t.conflict=0 THEN 1 ELSE 0 END),
                SUM(CASE WHEN t.outcome='rolled_back' AND t.conflict=0 THEN 1 ELSE 0 END),
                COUNT(DISTINCT CASE WHEN t.conflict=0 THEN t.design_key END), SUM(t.conflict)
              FROM bp_trials t JOIN bp_trial_context c ON t.case_id=c.case_id
              WHERE t.engine=? GROUP BY t.engine,t.engine_version,t.rule,t.kind,c.context
              ORDER BY t.engine_version,t.rule,t.kind,c.context
            """,(engine,)).fetchall()
            legacy=db.execute("SELECT COUNT(*) FROM bp_trials t LEFT JOIN bp_trial_context c ON t.case_id=c.case_id WHERE t.engine=? AND c.case_id IS NULL",(engine,)).fetchone()[0]
            native=db.execute("SELECT COUNT(*),COALESCE(SUM(accepted),0),COALESCE(SUM(rolled_back),0) FROM bp_runs WHERE scope='aggregate_native_recheck_only'").fetchone()
        priorities=[]
        for e,v,rule,kind,a,b,boards,conflicts in rows:
            # Only order existing supported candidates, never change thresholds,
            # permitted rules, rollback requirements, or make success estimates.
            caution=bool(b or conflicts)
            preference=1 if caution else -1 if a>=3 and boards>=2 else 0
            priorities.append({"engine":e,"engine_version":v,"rule":rule,"kind":kind,
                               "accepted_observations":a,"rollback_observations":b,
                               "distinct_source_design_digests":boards,"conflicting_cases":conflicts,
                               "priority_weight":preference,"scope":"aggregate_review_only_not_agent_ordering",
                               "advice":"prioritize_manual_review" if caution else
                               "prefer_existing_repair_order" if preference<0 else "insufficient_history"})
        detailed=[]
        for e,v,rule,kind,context,a,b,boards,conflicts in contextual:
            caution=bool(b or conflicts)
            weight=1 if caution else -1 if a>=3 and boards>=2 else 0
            detailed.append({"engine":e,"engine_version":v,"rule":rule,"kind":kind,"context":context,
                             "accepted_observations":a,"rollback_observations":b,
                             "distinct_source_design_digests":boards,"conflicting_cases":conflicts,
                             "priority_weight":weight,"scope":"exact_action_magnitude_ordering_only","advice":"prioritize_manual_review" if caution else
                             "prefer_existing_repair_order" if weight<0 else "insufficient_history"})
        return {"schema":SCHEMA,"priorities":priorities,"contextual_priorities":detailed,
                "legacy_trials_without_context":legacy,
                "ordering_policy":"exact_engine_rule_kind_action_magnitude_only; broad_statistics_for_review; unmatched_neutral",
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
