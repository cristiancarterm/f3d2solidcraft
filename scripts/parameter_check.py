"""Prove a converted design parametric: change each parameter and compare with what Fusion gave.

    python3 scripts/parameter_check.py <design.solidcraft>... --reference <folder> [--out <folder>]

The folder holds the `<design>.parameters.json` files `scripts/fusion_parameters.py` recorded, found
by the converted design's name; Fusion itself is not needed. One JSON object goes to stdout: per
design the counts of each result and each defect, and with `--out` every parameter of it in
`<design>.parameter-check.json`. Exit 0 when every design is proven, 1 when one is not, 2 when one has
no reference.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

from f3d2solidcraft import parametric
from f3d2solidcraft.engine import Engine
from f3d2solidcraft.tools import locate_solidcraft

_SUFFIX = ".parameters.json"
_FINE = {
    parametric.SAME,
    parametric.SAME_SPLIT,
    parametric.INERT,
    parametric.NOT_CHANGED,
    parametric.FAILS_IN_BOTH,
}


def reference_for(design: Path, folder: Path) -> dict | None:
    """The reference named as the design, however the file system spells its accents."""
    wanted = unicodedata.normalize("NFC", design.stem)
    for path in sorted(folder.glob(f"*{_SUFFIX}")):
        if unicodedata.normalize("NFC", path.name.removesuffix(_SUFFIX)) == wanted:
            return json.loads(path.read_text(encoding="utf-8"))
    return None


def placed_by(design: Path) -> dict[str, list[str]] | None:
    """The dimensions each parameter drives, from the conversion's report where it lies beside the design."""
    report = design.with_name(f"{design.stem}.report.json")
    if not report.is_file():
        return None
    sketches = json.loads(report.read_text(encoding="utf-8"))["dimensions"]["sketches"]
    return {name: ids for row in sketches for name, ids in (row.get("placed") or {}).items()}


def summary(check: parametric.ParameterCheck, seconds: float) -> dict:
    return {
        "design": check.design,
        "proven": check.proven,
        "results": check.counts(),
        "presence": check.presences(),
        "bodies_unmatched": check.unmatched,
        "sketches_freer_than_fusion": [s["sketch"] for s in check.sketches if s.get("freer")],
        "defects": [dataclasses.asdict(o) for o in check.outcomes if o.result not in _FINE],
        "seconds": round(seconds, 1),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("designs", nargs="+", type=Path)
    ap.add_argument("--reference", type=Path, required=True)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    rows, code = [], 0
    for design in args.designs:
        reference = reference_for(design, args.reference)
        if reference is None:
            rows.append({"design": design.stem, "error": "no reference recorded in Fusion"})
            code = 2
            continue
        started = time.monotonic()
        with tempfile.TemporaryDirectory() as folder:
            # A copy: the engine is never given the user's own file.
            copy = Path(folder).resolve() / design.name
            copy.write_bytes(design.read_bytes())
            with Engine(locate_solidcraft(), [copy.parent]) as engine:
                check = parametric.check_parameters(engine, copy, reference, placed_by(design))
        row = summary(check, time.monotonic() - started)
        rows.append(row)
        code = max(code, 0 if check.proven else 1)
        if args.out:
            every = {
                **row,
                "sketches": check.sketches,
                "all": [dataclasses.asdict(o) for o in check.outcomes],
            }
            target = args.out / f"{design.stem}.parameter-check.json"
            target.write_text(json.dumps(every, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{design.stem}: {row['results']}", file=sys.stderr, flush=True)
    print(json.dumps({"designs": rows}, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
