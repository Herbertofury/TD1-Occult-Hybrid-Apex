"""Seatweave schedules app-owned operations, without access to the desktop."""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Any

from cli_anything.sims4.utils.sims4_backend import Context, checksum, plain, strict_json

PROTOCOL = "seatweave/operations-1"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{7,95}")
OFFLINE = {"tools", "save", "mods", "household", "tray", "project", "part", "color", "preview", "transfer"}


def digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def identity(ctx: Context) -> Path:
    pin = ctx.tools.get("seatweave")
    if not isinstance(pin, dict) or not isinstance(pin.get("path"), str):
        raise ValueError("Bind the reviewed Seatweave operations build in the local tools file.")
    exe = plain(Path(pin["path"]))
    if exe.name.lower() != "seatweave-operations.exe" or checksum(exe) != pin.get("sha256"):
        raise ValueError("Seatweave build changed. Rebind the reviewed scheduler.")
    return exe


def footprint(name: str, scope: str, args: dict) -> tuple[list[str], list[str]]:
    """Compute conflicts from the registered route. Clients cannot declare their own footprint."""
    domain = name.partition("_")[0]
    reads, writes = set(), set()
    mutating = scope != "read"
    if domain not in OFFLINE or (domain == "preview" and args.get("recipe") == "internal-cas"):
        # Window, simulation and CAS owners share one process. Serialize even
        # read transactions so none observes a half-applied game mutation.
        writes.add("game-owner")
    if domain in {"mods", "household", "save", "link", "preview"}:
        reads.add("profile-provider")
    if domain in {"project", "color", "part", "tray", "household", "save", "preview", "transfer"}:
        if domain == "transfer":
            for item in args.values():
                if isinstance(item, dict):
                    for slot in ("project","save","name","file"):
                        if isinstance(item.get(slot), str):
                            reads.add("file:" + digest(item[slot].casefold()))
            reads.add("profile-provider")
        for field in ("project", "save", "branch"):
            if args.get(field):
                reads.add("file:" + digest(str(args[field]).casefold()))
        if domain == "save" and name == "save_compare":
            for field in ("before", "after"):
                reads.add("file:" + digest(str(args[field]).casefold()))
        if mutating and args.get("output"):
            writes.add("file:" + digest(args["output"].casefold()))
        if name == "household_import":
            writes.add("file:" + digest(args["project"].casefold()))
        if name in {"project_open", "project_undo", "project_redo", "project_history"}:
            (writes if mutating else reads).add("history:" + digest(args.get("seat", "default").casefold()))
        if domain == "preview" and args.get("project"):
            (writes if mutating else reads).add("preview:" + digest(args["project"].casefold()))
    if domain == "tools":
        (writes if mutating else reads).add("tool:" + name)
    if name in {"game_launch", "game_exit", "game_home_exit", "game_save", "game_save_exit", "game_load"}:
        writes.add("profile-provider")
    if not reads and not writes:
        reads.add("catalog:" + domain)
    return sorted(reads - writes), sorted(writes)


def prepare(api, jobs: list[dict], parallelism: int) -> tuple[dict, dict]:
    if not jobs or parallelism < 1:
        raise ValueError("Supply jobs and a positive concurrency budget.")
    prepared = {}
    records = []
    for job in jobs:
        if not {"id", "operation", "seat"} <= job.keys() or set(job) - {
                "id", "seat", "operation", "arguments", "after", "execute_write"}:
            raise ValueError("Use a dispatch ID, seat and registered operation for every task.")
        ident, seat, name = job["id"], job["seat"], job["operation"]
        if (not all(isinstance(v, str) for v in (ident, name, seat)) or not ID.fullmatch(ident)
                or ident in prepared or name.startswith(("seatweave_", "bridge_cancel"))
                or name not in api.actions):
            raise ValueError("Unknown, recursive or duplicate task. Use an independent ID per dispatch.")
        op = api.actions[name]
        permit = job.get("execute_write", False)
        if type(permit) is not bool or (op.scope != "read" and (not permit or op.scope not in api.ctx.scopes)):
            raise ValueError(f"Job {ident} requires explicit execution consent and the {op.scope} scope.")
        args = op.args.model_validate(job.get("arguments", {}), strict=True).model_dump(mode="json")
        reads, writes = footprint(name, op.scope, args)
        fingerprint = digest([api.ctx.binding, name, args, seat, ident, op.scope])
        previous = job.get("after", [])
        if not isinstance(previous, list) or any(not isinstance(v, str) or v not in prepared for v in previous):
            raise ValueError("Dependencies must refer to earlier jobs.")
        prepared[ident] = (name, args, permit, fingerprint)
        records.append(dict(id=ident, seat=seat, fingerprint=fingerprint, reads=reads,
                            writes=writes, after=previous))
    return {"protocol": PROTOCOL, "parallelism": parallelism, "jobs": records}, prepared


def frame(data: dict) -> bytes:
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    if len(payload) > 4 * 1024 * 1024:
        raise ValueError("Request exceeds the local scheduler frame budget.")
    return payload


def decode(raw: bytes) -> dict:
    result = strict_json(raw)
    if result.get("protocol") != PROTOCOL or result.get("error"):
        raise ValueError(result.get("error", "Unexpected Seatweave protocol."))
    return result


def batch_run(api, jobs: list[dict], parallelism: int, *, plan: bool) -> dict:
    ctx = api.ctx
    spec, prepared = prepare(api, jobs, parallelism)
    args = [str(identity(ctx)), "plan" if plan else "run"]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if plan:
        child = subprocess.run(args, input=frame(spec), capture_output=True, cwd=ctx.scratch,
                               shell=False, timeout=10, creationflags=flags)
        reply = decode(child.stdout)
        if child.returncode or [j["id"] for j in reply["plan"]] != list(prepared):
            raise RuntimeError("Planner returned an incomplete task inventory.")
        return dict(reply, dispatched=0)

    work, results, times = {}, {}, {}
    start = time.perf_counter_ns()

    def execute(i: str) -> tuple[dict, tuple[int, int]]:
        name, values, allowed, _ = prepared[i]
        tick = time.perf_counter_ns()
        result = api.call(name, values, dispatch_id=i, execute_write=allowed)
        return result, (tick-start, time.perf_counter_ns()-start)

    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=flags, cwd=ctx.scratch,
                          shell=False) as worker:
        def exchange(item):
            worker.stdin.write(frame(item))
            worker.stdin.flush()
            line = worker.stdout.readline(16*1024*1024+1)
            if not line or not line.endswith(b"\n"):
                raise RuntimeError("Lost Seatweave receipt. Inspect submitted jobs individually, never replay.")
            return decode(line)

        try:
            reply = exchange(spec)
            capacity = reply["capacity"]
            if not 1 <= capacity <= min(len(jobs), parallelism):
                raise ValueError("Untrusted scheduler capacity.")
            with ThreadPoolExecutor(max_workers=capacity, thread_name_prefix="sims4-owner") as pool:
                while not reply["done"]:
                    for offer in reply["offers"]:
                        job_id = offer["id"]
                        if (job_id not in prepared or job_id in results or job_id in work.values()
                                or offer["fingerprint"] != prepared[job_id][3]
                                or any(not results.get(j, {}).get("ok") for j in offer["predecessors"])):
                            raise RuntimeError("Stale, repeated, or blocked task returned by scheduler.")
                        work[pool.submit(execute, job_id)] = job_id
                    if not work or len(work) != reply["active"]:
                        raise RuntimeError("Seatweave active inventory mismatch.")
                    completed = next(iter(wait(work, return_when=FIRST_COMPLETED).done))
                    job_id = work.pop(completed)
                    result, span = completed.result()
                    results[job_id] = result
                    times[job_id] = {"start_ns": span[0], "finish_ns": span[1]}
                    state = ("completed" if result["ok"] and result["state"] == "completed"
                             else result["state"] if result["state"] in ("cancelled", "refused") else "unresolved")
                    reply = exchange({"ack": dict(id=job_id, fingerprint=prepared[job_id][3],
                                                 state=state, result_sha256=digest(result))})
            if work or [r["id"] for r in reply["results"]] != list(prepared):
                raise RuntimeError("No complete Seatweave readback. Inspect request IDs before retry.")
            for row in reply["results"]:
                job_id = row["id"]
                if job_id in results:
                    if row["result_sha256"] != digest(results[job_id]):
                        raise RuntimeError("Independent receipt digest did not match.")
                    row.update(receipt=results[job_id], timing=times[job_id])
                elif row["state"] != "blocked":
                    raise RuntimeError("Missing task receipt.")
            if worker.wait(timeout=5):
                raise RuntimeError("Seatweave did not exit normally.")
        finally:
            worker.stdin.close()
            if worker.poll() is None:
                try:
                    worker.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    worker.kill()
    ok = all(row["state"] == "completed" for row in reply["results"])
    return dict(reply, ok=ok, confirmed=ok, dispatched=len(results),
                message="All tasks returned verified receipts." if ok else "Review failed and blocked tasks individually.")


def register(api, ctx: Context) -> None:
    @api.operation("seatweave_status")
    def status() -> dict:
        """Verify the local scheduler build and its supported protocol. No desktop permission is needed."""
        exe = identity(ctx)
        response = subprocess.run([str(exe), "schema"], capture_output=True,
                                  stdin=subprocess.DEVNULL, cwd=ctx.scratch, timeout=8,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
        return dict(decode(response.stdout), sha256=checksum(exe))

    @api.operation("seatweave_plan")
    def plan(jobs: list[dict], parallelism: int = 4) -> dict:
        """Inspect ordering and conflicting resources without running any job or opening the game."""
        return batch_run(api, jobs, parallelism, plan=True)

    @api.operation("seatweave_run", scope="project")
    def run(jobs: list[dict], parallelism: int = 4) -> dict:
        """Run independent bound operations. Conflicting actions wait, failed dependencies block, and inputs never replay."""
        return batch_run(api, jobs, parallelism, plan=False)
