"""Private SQLite journal and branching pointers to immutable native projects."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import stat
from pathlib import Path
import sqlite3
from typing import Iterator

from cli_anything.sims4.utils.sims4_backend import plain, label


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Journal:
    """Commit dispatch intent before sending. Never retry an unknown write."""

    def __init__(self, root: Path, binding: str):
        self.path = plain(root, directory=True) / "bridge-v1.sqlite"
        self.binding = binding

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        plain(self.path.parent, directory=True)
        for suffix in ("", "-journal", "-wal", "-shm"):
            candidate = Path(str(self.path) + suffix)
            # The parent has already passed the complete component walk.
            # SQLite can unlink a sibling rollback journal on any commit.
            # Test existence, type, redirection and link count in *one*
            # metadata snapshot. Never reopen a transient leaf after stat.
            try:
                info=candidate.lstat()
            except FileNotFoundError:
                continue
            if (not stat.S_ISREG(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400
                    or info.st_nlink!=1):
                raise ValueError("Untrusted shared journal entry.")
        db = sqlite3.connect(self.path, timeout=4, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("pragma trusted_schema=off")
            db.execute("pragma synchronous=full")
            db.execute("begin immediate")
            app = db.execute("pragma application_id").fetchone()[0]
            if app != 0x534D3401:
                if app or db.execute("select 1 from sqlite_master limit 1").fetchone():
                    raise ValueError("Different database at the journal path.")
                db.execute("pragma application_id=0x534D3401")
                db.execute("""create table requests(
                    binding text, uid text, operation text, fingerprint text,
                    started text, finished text, phase text, response text,
                    primary key(binding,uid))""")
                db.execute("""create table events(
                    binding text, uid text, operation text, time text, phase text)""")
                db.execute("""create table nodes(
                    binding text, name text collate nocase, revision text,
                    parent text collate nocase, made text, primary key(binding,name))""")
                db.execute("""create table sessions(
                    binding text, slot text collate nocase, generation integer,
                    name text collate nocase, primary key(binding,slot))""")
            yield db
            db.commit()
        finally:
            db.close()

    def start(self, uid: str, op: str, digest: str) -> dict | None:
        with self.transaction() as db:
            row = db.execute("select * from requests where binding=? and uid=?",
                             (self.binding, uid)).fetchone()
            if row:
                if row["operation"] != op or row["fingerprint"] != digest:
                    raise ValueError("Request ID already belongs to a different operation or input.")
                if row["response"] is None:
                    raise RuntimeError("Dispatch pending or interrupted. Inspect the target first.")
                return json.loads(row["response"])
            ts = now()
            db.execute("insert into requests values(?,?,?,?,?,NULL,'submitted',NULL)",
                       (self.binding, uid, op, digest, ts))
            db.execute("insert into events values(?,?,?,?,'submitted')", (self.binding, uid, op, ts))
            return None

    def finish(self, uid: str, op: str, result: dict) -> None:
        raw = json.dumps(result, separators=(",", ":"), allow_nan=False)
        with self.transaction() as db:
            phase = result["state"]
            ts = now()
            changed = db.execute("""update requests set response=?, finished=?, phase=?
                                where binding=? and uid=? and operation=? and response is null""",
                                (raw, ts, phase, self.binding, uid, op))
            if changed.rowcount != 1:
                raise RuntimeError("Request was not durably matched. Inspect the target.")
            db.execute("insert into events values(?,?,?,?,?)", (self.binding, uid, op, ts, phase))

    def lookup(self, uid: str) -> dict:
        with self.transaction() as db:
            row = db.execute("""select operation,started,finished,phase,response from requests
                                where binding=? and uid=?""", (self.binding, uid)).fetchone()
            if not row:
                raise ValueError("No such dispatch in this workspace.")
            result = dict(row)
            if result["response"]:
                result["response"] = json.loads(result["response"])
            return result


class Session:
    """Move the selected project pointer. No historical data is overwritten."""

    def __init__(self, ctx, journal: Journal):
        self.ctx, self.journal = ctx, journal
        self.namespace = journal.binding

    def snapshot(self, name: str, revision: str, parent: str | None = None) -> None:
        with self.journal.transaction() as db:
            key = (self.namespace, label(name))
            row = db.execute("select revision from nodes where binding=? and name=?", key).fetchone()
            if row and row["revision"] != revision:
                raise ValueError("Project replaced. History cannot be retargeted.")
            db.execute("insert or ignore into nodes values(?,?,?,?,?)", (*key, revision, parent, now()))

    def head(self, seat: str) -> dict:
        with self.journal.transaction() as db:
            current = db.execute("""select generation,n.name,n.revision,n.parent from sessions s
                                    join nodes n using(binding,name) where s.binding=? and slot=?""",
                                 (self.namespace, label(seat))).fetchone()
            if not current:
                return {"seat": seat, "generation": 0, "project": None, "branches": []}
            branches = db.execute("""select name,revision from nodes where binding=? and parent=?
                                     order by made,name""", (self.namespace, current["name"])).fetchall()
            return {"seat": seat, "generation": current["generation"], "project": current["name"],
                    "revision": current["revision"], "parent": current["parent"],
                    "branches": list(map(dict, branches))}

    def select(self, seat: str, generation: int, project: str) -> dict:
        """Validate the exact new head with the native reader before moving."""
        preview = self.ctx.native("editor", "inspect", self.ctx.project(project))
        if preview.get("conflicts") or preview.get("source_conflicts"):
            raise ValueError("Review source conflicts before switching.")
        self.snapshot(project, preview["revision"])
        with self.journal.transaction() as db:
            key = (self.namespace, label(seat))
            current = db.execute("select generation from sessions where binding=? and slot=?", key).fetchone()
            if (current["generation"] if current else 0) != generation:
                raise ValueError("Another session changed the selection. Read the current generation.")
            db.execute("insert or replace into sessions values(?,?,?,?)", (*key, generation + 1, project))
            return {"seat": seat, "generation": generation + 1, "project": project,
                    "revision": preview["revision"]}

    def undo(self, seat: str, generation: int) -> dict:
        state = self.head(seat)
        if state["generation"] != generation or not state.get("parent"):
            raise ValueError("Stale selection or no earlier revision.")
        return self.select(seat, generation, state["parent"])

    def redo(self, seat: str, generation: int, branch: str) -> dict:
        state = self.head(seat)
        if state["generation"] != generation or branch not in {v["name"] for v in state["branches"]}:
            raise ValueError("Stale selection or no such child revision.")
        return self.select(seat, generation, branch)
