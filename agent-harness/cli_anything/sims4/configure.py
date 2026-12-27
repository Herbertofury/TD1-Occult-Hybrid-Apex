"""Create an explicit local binding. Configurations and pins stay out of Git."""
import argparse
import json
from pathlib import Path

from cli_anything.sims4 import PROTOCOL
from cli_anything.sims4.utils.sims4_backend import BINARIES, Context, SCOPES, checksum, plain, strict_json


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apex", required=True, type=Path)
    parser.add_argument("--native", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    for field in ("game", "state", "tray", "profile", "original", "pairing", "tools"):
        parser.add_argument("--" + field, type=Path)
    parser.add_argument("--allow", action="append", choices=sorted(SCOPES), default=[])
    args = parser.parse_args()
    config = {"schema": PROTOCOL, "scopes": sorted(set(args.allow) | {"read"}), "pins": {}}
    for field in ("game", "state", "tray", "profile", "original", "scratch", "workspace", "apex", "pairing"):
        path = getattr(args, field)
        if path is not None:
            config[field] = str(path.absolute())
    if args.tools:
        config["tools"] = strict_json(plain(args.tools.absolute()).read_bytes())
    for field, name in BINARIES.items():
        exe = plain(args.native.absolute(), directory=True) / (name + ".exe")
        if exe.is_file():
            config[field] = str(exe)
            config["pins"][field] = checksum(exe)
    if not config["pins"]:
        raise ValueError("Point --native at the directory of the reviewed native executables.")
    cfg = args.output.absolute()
    plain(cfg.parent, directory=True)
    if not cfg.name.endswith(".local.json"):
        raise ValueError("Choose a private .local.json configuration.")
    trial = Context(**{k: Path(v) for k, v in config.items()
                       if k not in ("pins", "tools", "scopes", "schema")})
    trial.bind()
    for root in (trial.profile, trial.original, trial.tray, trial.game):
        if root and root in cfg.parents:
            raise ValueError("Configurations must stay outside the game and profiles.")
    with cfg.open("x", encoding="utf-8") as stream:
        json.dump(config, stream, ensure_ascii=False, indent=2)
    Context.load(cfg)
    print(json.dumps({"schema": PROTOCOL, "scopes":config["scopes"], "pinned": sorted(config["pins"])}))


if __name__ == "__main__":
    main()
