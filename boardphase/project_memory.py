"""User-maintained project decisions stored outside the design tree."""
import hashlib
import os
import sqlite3
from contextlib import closing
from pathlib import Path


def notes(root: Path, source: Path, text: str | None = None) -> str:
    source = source.resolve()
    root = root.resolve()
    if root.is_relative_to(source.parent):
        raise ValueError("记忆目录必须在工程外")
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(source)))).hexdigest()
    db = root / "project-notes.sqlite3"
    if text is None and not db.exists():
        return ""
    if text is not None and len(text) > 4000:
        raise ValueError("工程记忆最多 4000 字")
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db, timeout=2)) as conn, conn:
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute("CREATE TABLE IF NOT EXISTS notes (project TEXT PRIMARY KEY, body TEXT NOT NULL)")
        if text is not None:
            if text.strip():
                conn.execute("INSERT OR REPLACE INTO notes VALUES (?, ?)", (key, text.strip()))
            else:
                conn.execute("DELETE FROM notes WHERE project=?", (key,))
        row = conn.execute("SELECT body FROM notes WHERE project=?", (key,)).fetchone()
        return row[0] if row else ""
