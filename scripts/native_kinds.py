"""List the features the reader leaves opaque in each design of a folder, with what cadmpeg typed.

    python scripts/native_kinds.py FOLDER [--dumps DIR]

For every `.f3d` and `.f3z` under FOLDER: cadmpeg dumps the design (CADIR 11), the reader translates
it, and every feature it leaves opaque is listed with the operation kind cadmpeg gave and the keys of
that operation's payload. JSON on stdout, one entry per design:

    {"<file>": [{"ordinal", "name", "tag", "reader", "cadmpeg_kind", "payload_keys"}, ...]}
    {"<file>": {"error": "<why the design could not be read>"}}

`reader` says which side the gap is on: `native` is cadmpeg's own opaque record (`native` or
`unresolved`), a decoder gap; `untranslated` is an operation cadmpeg typed and the reader does not
translate yet; `shell: removed faces native` is a shell whose removed faces the reader leaves
opaque. Rerun at each cadmpeg release.
cadmpeg is found as the converter finds it (`F3D2SC_CADMPEG`, then `PATH`). Run it in the bench:

    F3D2SC_FIXTURES=<folder> F3D2SC_OUT=<scratch> docker/run.sh \\
        python scripts/native_kinds.py /fixtures --dumps /out/dumps
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from f3d2solidcraft.reader.cadir import dump_cadir
from f3d2solidcraft.reader.cadir11 import _tagged, translate
from f3d2solidcraft.reader.locale import normalize_labels
from f3d2solidcraft.tools import ToolFailed, locate_cadmpeg

#: The design files the converter reads.
SUFFIXES = (".f3d", ".f3z")


def opaque_features(doc: dict) -> list[dict]:
    """The features of a CADIR 11 document the reader leaves opaque, with what cadmpeg typed for each."""
    raw = {
        f["id"]: f
        for f in doc.get("design", {}).get("features", [])
        if isinstance(f, dict) and isinstance(f.get("id"), str)
    }
    rows = []
    for record in translate(doc)["model"]["features"]:
        definition = record["definition"]
        if definition.get("definition") == "native":
            reader = "native"
        elif definition.get("untranslated"):
            reader = "untranslated"
        elif (
            definition.get("definition") == "shell"
            and definition.get("removed_faces", {}).get("kind") == "native"
        ):
            reader = "shell: removed faces native"
        else:
            continue
        operation = raw[record["id"]].get("definition", {}).get("operation")
        kind, payload = _tagged(operation)
        rows.append(
            {
                "ordinal": record["ordinal"],
                "name": record.get("name"),
                "tag": record.get("source_tag"),
                "reader": reader,
                "cadmpeg_kind": kind,
                "payload_keys": sorted(payload) if isinstance(payload, dict) else [],
            }
        )
    return rows


def survey(folder: Path, cadmpeg: Path, dumps: Path) -> dict[str, object]:
    out: dict[str, object] = {}
    for path in sorted(p for p in folder.rglob("*") if p.suffix.lower() in SUFFIXES):
        key = str(path.relative_to(folder))
        dump = dumps / (key.replace("/", "__") + ".cadir.json")
        try:
            if not dump.exists():
                with tempfile.TemporaryDirectory() as work:
                    decodable, _, _ = normalize_labels(path, Path(work))
                    dump_cadir(cadmpeg, decodable, dump)
            out[key] = opaque_features(json.loads(dump.read_text(encoding="utf-8")))
        except (ToolFailed, OSError, ValueError, KeyError, NotImplementedError, zipfile.BadZipFile) as exc:
            out[key] = {"error": str(exc)[-300:]}
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--dumps", type=Path, help="keep the CADIR dumps here and reuse them")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as scratch:
        dumps = args.dumps or Path(scratch)
        dumps.mkdir(parents=True, exist_ok=True)
        json.dump(survey(args.folder, locate_cadmpeg(), dumps), sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
