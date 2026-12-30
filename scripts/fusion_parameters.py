"""Record how a design answers to each of its parameters in Fusion, as a reference to compare with.

    python3 scripts/fusion_parameters.py <design.f3d|.f3z> --out <folder>

It writes `<design>.parameters.json`: every parameter (the user's and the model's), every sketch with
what constrains it, the bodies as they are, and for each parameter the bodies once it alone is changed
by a step (`step_of`). `scripts/parameter_check.py` compares a converted design with it, without Fusion.

Each change is made in an import of its own, a new untitled document closed without saving: no document
of the user's is touched, and nothing is left of the change before. It talks to Fusion's local MCP server as `fusion_definitions.py` does, one
short script at a time under a lock (`/tmp/fusion.lock`), and refuses to start while a document that
is not an untitled one is open. An interrupted run is taken up where the file on disk left it.

Units: millimetres and degrees; bodies are in the coordinates of the component that holds them.
"""

import argparse
import json
import os
import sys
import tempfile
import time
import zipfile
from pathlib import Path

FORMAT = "f3d2solidcraft.fusion-parameters"
VERSION = 3
LOCK = Path("/tmp/fusion.lock")
REQUEST = {}  # the host writes the request here before it sends this file to Fusion

# No `from __future__` import here: Fusion runs this file after lines of its own.

_CM = 10.0
_DEGREES = 180.0 / 3.141592653589793
_ANGLES = {"deg", "rad", "grad"}


def step_of(value: float, unit: str, is_count: bool) -> float:
    """The value a parameter is changed to, in its own terms (mm, degrees, a plain number).

    About 5 %: enough to move a body past any tolerance, little enough to keep the topology. A count
    takes one more. A value at zero (a start offset, a taper) has no percentage: it goes to 0.5 mm, to
    1 degree. An angle near the full turn goes down, as there is nothing above it.
    """
    if is_count:
        return value + 1
    if abs(value) < 1e-9:
        return 1.0 if unit in _ANGLES else 0.5
    if unit in _ANGLES and abs(value) * 1.05 > 360.0:
        return value * 0.95
    return value * 1.05


def steps_of(value: float, unit: str, is_count: bool) -> list[float]:
    """The values to try, in order: the step, and as much the other way where that keeps its sign."""
    first = step_of(value, unit, is_count)
    back = 2 * value - first
    return [first] if abs(value) < 1e-9 or (is_count and back < 2) else [first, back]


# --- inside Fusion --------------------------------------------------------------------------------


def _try(read, otherwise=None):
    try:
        return read()
    except Exception:  # noqa: BLE001  (Fusion raises RuntimeError and its own kinds alike)
        return otherwise


def _type(entity):
    return _try(lambda: entity.objectType.split("::")[-1])


def _all(collection) -> list:
    return [collection.item(i) for i in range(_try(lambda: collection.count, 0) or 0)]


def _mm(point) -> list:
    return [point.x * _CM, point.y * _CM, point.z * _CM]


def _bodies(design) -> list:
    out = []
    for component in _all(design.allComponents):
        for body in _all(component.bRepBodies):
            measured = _try(lambda b=body: b.getPhysicalProperties(3))
            box = _try(lambda b=body: b.preciseBoundingBox) or _try(lambda b=body: b.boundingBox)
            out.append(
                {
                    "name": body.name,
                    "component": component.name,
                    "solid": _try(lambda b=body: b.isSolid),
                    "faces": _try(lambda b=body: b.faces.count),
                    "volume": _try(lambda m=measured: m.volume * _CM**3),
                    "centre": _try(lambda m=measured: _mm(m.centerOfMass)),
                    "box": _try(lambda b=box: [_mm(b.minPoint), _mm(b.maxPoint)]),
                }
            )
    return out


def _timeline(timeline) -> list:
    """Every item of the timeline, groups opened."""
    out = []
    for item in _all(timeline):
        out.extend(_timeline(item) if _try(lambda i=item: i.isGroup) else [item])
    return out


def _unhealthy(design) -> list:
    """The timeline items Fusion marks: name, state (1 a warning, 2 an error) and what it says."""
    out = []
    for item in _timeline(design.timeline):
        state = _try(lambda i=item: i.healthState, 0)
        if state in (1, 2):
            said = _try(lambda i=item: i.errorOrWarningMessage, "")
            out.append({"name": _try(lambda i=item: i.name), "state": state, "message": said})
    return out


def _sketch(sketch) -> dict:
    kinds, curves = {}, {"count": 0, "fixed": 0, "projected": 0, "free": 0}
    for constraint in _all(sketch.geometricConstraints):
        kinds[_type(constraint)] = kinds.get(_type(constraint), 0) + 1
    for curve in _all(sketch.sketchCurves):
        curves["count"] += 1
        curves["fixed"] += bool(_try(lambda c=curve: c.isFixed))
        curves["projected"] += bool(_try(lambda c=curve: c.isReference))
        curves["free"] += not _try(lambda c=curve: c.isFullyConstrained, True)
    points = _all(sketch.sketchPoints)
    plane = _try(lambda: sketch.referencePlane)
    return {
        "name": sketch.name,
        "component": _try(lambda: sketch.parentComponent.name),
        "plane": _type(plane),
        "plane_name": _try(lambda: plane.name),
        "fully_constrained": _try(lambda: sketch.isFullyConstrained),
        "constraints": kinds,
        "curves": curves,
        "points": {
            "count": len(points),
            "fixed": sum(bool(_try(lambda p=p: p.isFixed)) for p in points),
            "free": sum(not _try(lambda p=p: p.isFullyConstrained, True) for p in points),
        },
        "dimensions": [
            {
                "kind": _type(d),
                "driving": _try(lambda d=d: d.isDriving),
                "parameter": _try(lambda d=d: d.parameter.name),
            }
            for d in _all(sketch.sketchDimensions)
        ],
    }


def _parameter(parameter) -> dict:
    unit = _try(lambda: parameter.unit) or ""
    raw = _try(lambda: parameter.value)
    scale = 1.0 if not unit else _DEGREES if unit in _ANGLES else _CM
    model = _type(parameter) == "ModelParameter"
    owner = _try(lambda: parameter.createdBy) if model else None
    role = _try(lambda: parameter.role) if model else None
    owner_name = _try(lambda: owner.name)
    if _type(owner) and "Dimension" in _type(owner):
        owner_name = _try(lambda: owner.parentSketch.name)
    value = None if raw is None else raw * scale
    return {
        "name": parameter.name,
        "kind": "model" if model else "user",
        "expression": _try(lambda: parameter.expression),
        "unit": unit,
        "value": value,
        "role": role,
        "owner": owner_name,
        "owner_type": _type(owner),
        "component": _try(lambda: parameter.component.name) if model else None,
        "count": not unit and value is not None and abs(value - round(value)) < 1e-9,
    }


def _asked(value: float, unit: str) -> str:
    """The expression that gives a parameter this value, whatever unit it is shown in."""
    return repr(value) if not unit else f"{value!r} deg" if unit in _ANGLES else f"{value!r} mm"


def _opened(app, path: str, read):
    """What `read` gives of the local file, imported into an untitled document closed without saving."""
    import adsk.core
    import adsk.fusion

    before = app.activeDocument
    options = app.importManager.createFusionArchiveImportOptions(path)
    document = app.importManager.importToNewDocument(options)
    try:
        design = adsk.fusion.Design.cast(document.products.itemByProductType("DesignProductType"))
        design.computeAll()  # marks what fails in the design as it is, which an import does not
        return read(design)
    finally:
        document.close(False)
        if before and before.isValid:
            before.activate()


def _start(app, design) -> dict:
    import adsk.fusion

    return {
        "format": FORMAT,
        "version": VERSION,
        "fusion": app.version,
        "parametric": design.designType == adsk.fusion.DesignTypes.ParametricDesignType,
        "bodies": _bodies(design),
        "unhealthy": _unhealthy(design),
        "parameters": [_parameter(p) for p in _all(design.allParameters)],
        "sketches": [_sketch(s) for c in _all(design.allComponents) for s in _all(c.sketches)],
        "changes": {},
    }


def _change(design, row: dict, wanted: float, usual: set) -> dict:
    """The design's bodies once one parameter has this value, or what Fusion says when it refuses it."""
    change = {"value": wanted}
    try:
        design.allParameters.itemByName(row["name"]).expression = _asked(wanted, row["unit"])
        change["unhealthy"] = [u for u in _unhealthy(design) if u["name"] not in usual]
        change["bodies"] = _bodies(design)
    except Exception as exc:  # noqa: BLE001  (a refusal is a result)
        change["refused"] = str(exc)[-400:]
    return change


def run(_context) -> None:
    """Fusion's entry point: does what the host wrote in `REQUEST` and prints one JSON line.

    Every change is read in an import of its own. A document does not always come back to where it was
    when a parameter is put back: bodies are left split or joined otherwise, at the same volume, and the
    next change then answers from there.
    """
    import adsk.core

    app = adsk.core.Application.get()
    open_now = [(d.name, d.isSaved) for d in _all(app.documents)]
    if any(saved for _, saved in open_now):
        print(json.dumps({"busy": [name for name, saved in open_now if saved]}))
        return
    started = time.monotonic()
    out = Path(REQUEST["out"])
    data = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    if data.get("version") != VERSION:
        data = _opened(app, REQUEST["path"], lambda design: _start(app, design))
    driven = {d["parameter"] for s in data["sketches"] for d in s["dimensions"] if d["driving"] is False}
    usual = {u["name"] for u in data["unhealthy"]}
    for row in data["parameters"]:
        if row["name"] in data["changes"]:
            continue
        if time.monotonic() - started > REQUEST["seconds"]:
            break
        if row["value"] is None or row["name"] in driven:
            data["changes"][row["name"]] = {"skipped": "driven" if row["name"] in driven else "no value"}
            continue
        clock = time.monotonic()
        for wanted in steps_of(row["value"], row["unit"], row["count"]):
            change = _opened(
                app,
                REQUEST["path"],
                lambda design, row=row, wanted=wanted: _change(design, row, wanted, usual),
            )
            # A size with no room above it often has some below: a parameter Fusion can change is
            # recorded where it can.
            if "refused" not in change and not change["unhealthy"]:
                break
        change["ms"] = round(1000 * (time.monotonic() - clock))
        data["changes"][row["name"]] = change
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"done": len(data["changes"]), "of": len(data["parameters"])}))


# --- on the host ----------------------------------------------------------------------------------


def source_for(request: dict) -> str:
    """This file's own source with the request written in it: what Fusion is sent to run."""
    source = Path(__file__).read_text(encoding="utf-8")
    return source.replace("REQUEST = {}", f"REQUEST = json.loads({json.dumps(json.dumps(request))})", 1)


def ask(request: dict, timeout: float) -> dict:
    """Send this file to Fusion under the lock, and give the line it prints."""
    from fusion_definitions import _post, answer_of

    while True:
        try:
            LOCK.mkdir()
            break
        except FileExistsError:
            time.sleep(5)
    try:
        hello = {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "f3d2solidcraft", "version": str(VERSION)},
        }
        first = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": hello}
        session, _ = _post(first, None, timeout)
        _post({"jsonrpc": "2.0", "method": "notifications/initialized"}, session, timeout)
        arguments = {"featureType": "script", "object": {"script": source_for(request)}}
        call = {"name": "fusion_mcp_execute", "arguments": arguments}
        _, reply = _post(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": call}, session, timeout
        )
        return answer_of(reply)
    finally:
        os.rmdir(LOCK)


def design_member(package: Path, folder: Path) -> Path:
    """The one design of a `.f3z`, unpacked: Fusion imports a package whole, drawing included."""
    with zipfile.ZipFile(package) as archive:
        designs = [n for n in archive.namelist() if n.endswith(".f3d")]
        if len(designs) != 1:
            raise ValueError(f"{package.name} holds {len(designs)} designs, not one")
        target = folder / f"{package.stem}.f3d"
        target.write_bytes(archive.read(designs[0]))
    return target


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("designs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True, help="folder of the .parameters.json files")
    ap.add_argument("--seconds", type=float, default=60.0, help="how long one script may take new parameters")
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--patience", type=float, default=1800.0, help="how long to wait for Fusion to be free")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    end = time.monotonic() + args.patience
    for design in args.designs:
        out = args.out.resolve() / f"{design.stem}.parameters.json"
        with tempfile.TemporaryDirectory() as folder:
            path = design_member(design, Path(folder)) if design.suffix == ".f3z" else design.resolve()
            request = {"path": str(path), "out": str(out), "seconds": args.seconds}
            while True:
                told = ask(request, args.timeout)
                if "busy" in told:
                    if time.monotonic() > end:
                        raise TimeoutError("a document of the user's is open in Fusion")
                    time.sleep(15)
                    continue
                if told["done"] >= told["of"]:
                    break
        print(json.dumps({"design": design.name, "parameters": told["of"], "written": str(out)}))
    return 0


if __name__ == "__main__" and not REQUEST:
    sys.exit(main())
