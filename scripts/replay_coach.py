"""Build a private audit manifest and run read-only coach experiments."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from triplan.control.coach_audit import DEFAULT_ZONE, SCHEMA_VERSION, build_manifest
from triplan.paths import DATA_DIR


def _positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--experiment", choices=[f"EXP-{number:03}" for number in range(11, 16)])
    parser.add_argument("--manifest", type=Path, default=DATA_DIR / "coach" / "replay.json")
    parser.add_argument("--timezone", default=DEFAULT_ZONE)
    parser.add_argument("--workers", type=_positive, default=1)
    parser.add_argument("--repeats", type=_positive, default=5)
    args = parser.parse_args(argv)
    if args.audit:
        path = args.manifest.resolve()
        if not path.is_relative_to(DATA_DIR.resolve()):
            parser.error("audit manifests must be saved inside gitignored data/")
        manifest = build_manifest(args.timezone, args.workers)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp",
                                delete=False) as stream:
            temporary = Path(stream.name)
            try:
                json.dump(manifest, stream, indent=2, allow_nan=False)
                stream.write("\n")
                stream.close()
                temporary.replace(path)
            finally:
                stream.close()
                temporary.unlink(missing_ok=True)
        print(json.dumps({
            "manifest": str(path), "record_count": len(manifest["records"]),
            "source_count": len(manifest["sources"]), "eligibility": manifest["eligibility"],
        }, indent=2))
        return
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != SCHEMA_VERSION:
        parser.error("unsupported manifest schema version")
    suffix = {"EXP-011": "cold_start", "EXP-012": "rescue"}.get(args.experiment, "research")
    module = importlib.import_module(f"triplan.control.coach_{suffix}")
    print(json.dumps(module.run(args.experiment, manifest, args.repeats), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
