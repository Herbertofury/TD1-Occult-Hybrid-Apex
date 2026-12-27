"""Compare the two read-only Seatweave paths on a paused fully audited household."""
import argparse
import json
import os
from pathlib import Path
from . import qualify_forms as forms
from . import qualify as q
from .sdk import Client


class ReadOnlySnapshots(forms.FormsTest):
    """The outer Seatweave operation needs project access for immutable receipts."""
    def call(self, key, operation, args, *, write=False):
        q.require(not write and operation in ("sim_status", "sim_native_form", "occult_owners_native"),
                  "snapshot_only", "Only paused ownership observations are permitted.")
        return super().call(key, operation, args)


def sample(root, method, owner):
    root = q.plain(Path(root).absolute(), directory=True)
    src = root / "forms"
    prior = q.read_json(src / "result.json")
    plan = forms.validate_plan(q.read_json(src / "plan.json"))
    q.require(plan["schema"] == forms.SWITCH_SCHEMA and prior["state"] == "passed"
              and prior["plan_sha256"] == q.digest(plan) and prior["returned_to_human"] is True
              and prior["peer_preserved"] is True and prior["saving_attempted"] is False,
              "prior_unverified", "A completed switches-only run in the current session is required.")
    target, lifecycle = forms.bind_lifecycle(root, plan)
    q.require(method in ("per-form", "native") and owner in ("hybrid", "peer"),
              "snapshot_mode", "Use one known snapshot method and household member.")
    sid = plan["existing_sim"]["sim_id"] if owner == "hybrid" else target["sim_id"]
    plan.pop("snapshot_mode", None)
    if method == "native":
        plan["snapshot_mode"] = "native-one-request"
    work = root / ("snapshot-comparison-" + owner + "-" + method)
    work.mkdir(exist_ok=True)
    work = q.plain(work, directory=True)
    journal = work / "journal"
    journal.mkdir(exist_ok=True)
    journal = q.plain(journal, directory=True)
    config = dict(q.read_json(Path(os.environ["SIMS4_CONFIG"])), scratch=str(journal), scopes=["project", "read"])
    binding = work / "runtime.local.json"
    if not binding.exists():
        q.write_json(binding, config)
    q.require(q.read_json(binding) == config, "snapshot_binding", "The comparison binding changed.")
    client = Client(binding, grants={"project", "read"})
    live = q.success(client.game_status())
    q.require(live.get("pid") == plan["expected_pid"] and live.get("script_sha256") == plan["expected_script_sha256"]
              and all(live.get(k) is True for k in ("isolated", "script_connected", "owner_ready", "event_loop_ready")),
              "snapshot_binding", "The approved isolated game session changed.")
    batch = ReadOnlySnapshots(work, client, plan, target, lifecycle)
    start = batch.state["observations"]
    status, recorded, members = batch.snapshots(sid, "comparison-" + str(start))
    reference = prior["final_forms"] if owner == "hybrid" else q.read_json(src / "state.json")["peer_baseline"]["forms"]
    reference = {int(k): v for k, v in reference.items()}
    forms.preserve(reference, recorded, active_target=1 if owner == "hybrid" else None)
    q.require(status["clock_speed"] == 0 and status["sim"]["current_form"] == 1
              and members == ({2, 4, 8, 16, 32, 64} if owner == "hybrid" else set())
              and batch.state["actions"] == {} and batch.state["observations"] - start == (1 if method == "native" else 8),
              "snapshot_drift", "The stopped household or read-only boundary changed.")
    fingerprint = q.digest([status["sim"], status["revision"], sorted(members), recorded])
    common = root / ("snapshot-equality-" + owner + ".json")
    if not common.exists():
        with common.open("x", encoding="utf-8") as out:
            json.dump({"sha256": fingerprint, "plan": prior["plan_sha256"]}, out)
    q.require(q.read_json(common) == {"sha256": fingerprint, "plan": prior["plan_sha256"]},
              "snapshot_drift", "The live revisions or native payload descriptors changed between comparisons.")
    return {"method": method, "observations": batch.state["observations"] - start, "owner": owner,
            "fields": sum(len(v["look"]["field_sha256"]) for v in recorded.values() if v),
            "sha256": fingerprint, "game_mutations": 0}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run", type=Path, required=True)
    cli.add_argument("--method", choices=("per-form", "native"), required=True)
    cli.add_argument("--owner", choices=("hybrid", "peer"), default="hybrid")
    args = cli.parse_args()
    print(json.dumps(sample(args.run, args.method, args.owner)))


if __name__ == "__main__":
    main()
