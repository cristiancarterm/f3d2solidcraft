"""Export what Fusion itself says of a design's features, as a sidecar JSON.

It covers extrudes, revolves, lofts, sweeps and patterns, and each sketch's texts, constraints,
dimensions and what it stands on.

cadmpeg leaves some definitions opaque (a profile pick, the face an extrude stops at, a sketch text).
The running Fusion app gives them all through its API, so this writes them beside the .f3d for
`f3d2solidcraft convert --definitions`.

    python3 scripts/fusion_definitions.py --file "My design.f3d" --out <folder>
    python3 scripts/fusion_definitions.py --design "My design" --out <folder>
    python3 scripts/fusion_definitions.py --list

It talks to Fusion's local MCP server (Fusion preferences, API: 127.0.0.1:27182). The same file runs
on both sides: on the host it sends its own source to Fusion, which calls `run`. In Fusion it imports
the file into a new document, which is the very design the converter reads, or opens the cloud document
of that name, rolls the timeline to each feature, reads, and closes without saving. A
script inside Fusion survives an interruption of this one and two at once collide, so it first waits
until none of the documents it was asked for is open.

Units: millimetres and degrees. A profile's curves are in its sketch's own coordinates. The geometry
of a target or an axis is in the coordinates of the component that holds it, or in the root's when
`in_root` is true (Fusion gave a proxy); a target or axis also carries it in the sketch's
coordinates.
"""

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

FORMAT = "f3d2solidcraft.fusion-definitions"
VERSION = 1
MCP_URL = "http://127.0.0.1:27182/mcp"
REQUEST = {}  # the host writes the request here before it sends this file to Fusion

# No `from __future__` import here: Fusion runs this file after lines of its own.

# FeatureOperations, and how far apart (cm) a curve and its polyline may be.
_OPERATIONS = {0: "join", 1: "cut", 2: "intersect", 3: "new_body", 4: "new_component"}
_STROKE = 0.0005
_CM = 10.0


# --- inside Fusion --------------------------------------------------------------------------------


def _try(read, otherwise=None):
    """A property of the API, or `otherwise`: several raise where they do not apply (a text's angle)."""
    try:
        return read()
    except Exception:  # noqa: BLE001  (Fusion raises RuntimeError and its own kinds alike)
        return otherwise


def _type(entity) -> str | None:
    return _try(lambda: entity.objectType.split("::")[-1])


def _mm(point) -> list[float]:
    return [point.x * _CM, point.y * _CM, point.z * _CM]


def _unit(vector) -> list[float]:
    return [vector.x, vector.y, vector.z]


def _amount(parameter, unit: float) -> dict | None:
    if parameter is None:
        return None
    return {
        "expression": _try(lambda: parameter.expression),
        "parameter": _try(lambda: parameter.name),
        "value": _try(lambda: parameter.value * unit),
    }


def _length(owner, name: str) -> dict | None:
    return _amount(_try(lambda: getattr(owner, name)), _CM)


def _angle(owner, name: str) -> dict | None:
    return _amount(_try(lambda: getattr(owner, name)), 180.0 / 3.141592653589793)


def _collection(value) -> list:
    if value is None:
        return []
    count = _try(lambda: value.count)
    return [value] if count is None else [value.item(i) for i in range(count)]


def _surface(geometry) -> dict:
    kind = (_type(geometry) or "unknown").lower()
    out = {"kind": kind}
    for key, read in (
        ("origin", lambda: _mm(geometry.origin)),
        ("normal", lambda: _unit(geometry.normal)),
        ("axis", lambda: _unit(geometry.axis)),
        ("radius", lambda: geometry.radius * _CM),
    ):
        value = _try(read)
        if value is not None:
            out[key] = value
    return out


def _entity(entity, sketch=None) -> dict | None:
    """An entity an extent, a start or an axis names: its type and enough geometry to find it again."""
    if entity is None:
        return None
    out = {"type": _type(entity), "in_root": _try(lambda: entity.assemblyContext) is not None}
    point = None
    if out["type"] == "BRepFace":
        out["surface"] = _surface(entity.geometry)
        out["body"] = _try(lambda: entity.body.name)
        point = _try(lambda: entity.pointOnFace)
    elif out["type"] == "ConstructionPlane":
        out["name"] = _try(lambda: entity.name)
        out["surface"] = _surface(entity.geometry)
        point = _try(lambda: entity.geometry.origin)
    elif out["type"] in ("BRepVertex", "ConstructionPoint"):
        out["name"] = _try(lambda: entity.name)
        point = _try(lambda: entity.geometry)
    elif out["type"] == "SketchPoint":
        out["sketch"] = _sketch_ref(entity.parentSketch)
        point = _try(lambda: entity.worldGeometry)
    elif out["type"] == "SketchLine":
        out["sketch"] = _sketch_ref(entity.parentSketch)
        out["line"] = [_mm(entity.geometry.startPoint), _mm(entity.geometry.endPoint)]
    elif out["type"] in ("BRepEdge", "ConstructionAxis"):
        line = _try(lambda: entity.geometry)
        out["origin"] = _try(lambda: _mm(line.origin)) or _try(lambda: _mm(line.startPoint))
        out["direction"] = _try(lambda: _unit(line.direction)) or _try(
            lambda: _unit(line.startPoint.vectorTo(line.endPoint))
        )
    if point is not None:
        out["point"] = _mm(point)
        if sketch is not None:
            out["point_in_sketch"] = _try(lambda: _mm(sketch.modelToSketchSpace(point)))
            if out["type"] == "BRepFace":
                out["outward_in_sketch"] = _try(lambda: _outward(entity, point, sketch))
    return out


def _outward(face, point, sketch) -> list[float]:
    """The way out of the body at a point of its face, in the sketch's coordinates."""
    _found, normal = face.evaluator.getNormalAtPoint(point)
    tip = point.copy()
    tip.translateBy(normal)
    here, there = sketch.modelToSketchSpace(point), sketch.modelToSketchSpace(tip)
    return [there.x - here.x, there.y - here.y, there.z - here.z]


def _sketch_ref(sketch) -> dict:
    return {
        "name": _try(lambda: sketch.name),
        "index": _try(lambda: sketch.timelineObject.index),
        "component": _try(lambda: sketch.parentComponent.name),
    }


def _strokes(curve) -> list[list[float]] | None:
    """A curve of the sketch plane as points close enough to it, in the sketch's coordinates."""
    evaluator = _try(lambda: curve.evaluator)
    if evaluator is None:
        return None
    ok, low, high = evaluator.getParameterExtents()
    if not ok:
        return None
    ok, points = evaluator.getStrokes(low, high, _STROKE)
    return [[p.x * _CM, p.y * _CM] for p in points] if ok else None


def _profile(entity) -> dict:
    kind = _type(entity)
    if kind == "Profile":
        loops = []
        for loop in _collection(entity.profileLoops):
            curves = [
                {
                    "kind": _type(c.sketchEntity),
                    "points": _strokes(c.geometry),
                }
                for c in _collection(loop.profileCurves)
            ]
            loops.append({"outer": _try(lambda loop=loop: loop.isOuter), "curves": curves})
        return {
            "kind": "region",
            "sketch": _sketch_ref(entity.parentSketch),
            "area": _try(lambda: entity.areaProperties().area * _CM * _CM),
            "loops": loops,
        }
    if kind == "SketchText":
        sketch = entity.parentSketch
        texts = _collection(sketch.sketchTexts)
        index = next((i for i, t in enumerate(texts) if t == entity), None)
        return {"kind": "text", "sketch": _sketch_ref(sketch), "text": index}
    return {"kind": "face" if kind == "BRepFace" else kind, **(_entity(entity) or {})}


def _side(extent, sketch) -> dict | None:
    kind = _type(extent)
    if kind is None:
        return None
    names = {
        "DistanceExtentDefinition": "distance",
        "ToEntityExtentDefinition": "to_entity",
        "ThroughAllExtentDefinition": "through_all",
        "SymmetricExtentDefinition": "symmetric",
        "AngleExtentDefinition": "angle",
        "AllExtentDefinition": "through_all",
    }
    out = {"kind": names.get(kind, kind)}
    if out["kind"] in ("distance", "symmetric"):
        out["distance"] = _length(extent, "distance")
    if out["kind"] == "symmetric":
        out["full_length"] = _try(lambda: extent.isFullLength)
    if out["kind"] == "angle":
        out["angle"] = _angle(extent, "angle")
        out["symmetric"] = _try(lambda: extent.isSymmetric)
    if out["kind"] == "through_all":
        out["positive"] = _try(lambda: extent.isPositiveDirection)
    if out["kind"] == "to_entity":
        out["offset"] = _length(extent, "offset")
        out["entity"] = _entity(_try(lambda: extent.entity), sketch)
        out["chained"] = _try(lambda: extent.isChained)
        out["direction_hint"] = _try(lambda: _unit(extent.directionHint))
    return out


def _start(start, sketch) -> dict:
    kind = _type(start)
    if kind == "OffsetStartDefinition":
        return {"kind": "offset", "offset": _length(start, "offset")}
    if kind == "FromEntityStartDefinition":
        return {
            "kind": "from_entity",
            "offset": _length(start, "offset"),
            "entity": _entity(_try(lambda: start.entity), sketch),
        }
    return {"kind": "profile_plane" if kind == "ProfilePlaneStartDefinition" else kind}


def _made_by(face, extrudes: list) -> dict | None:
    """The extrude whose cap this face is, by its timeline index, and which cap: its end or its start."""
    for index, feature in reversed(extrudes):
        for cap in ("endFaces", "startFaces"):
            if any(face == f for f in _collection(_try(lambda f=feature, c=cap: getattr(f, c)))):
                return {"index": index, "cap": "end" if cap == "endFaces" else "start"}
    return None


def _reference(entity, extrudes: list) -> dict | None:
    """The plane or the planar face a sketch or an offset plane stands on, and what made it."""
    out = _entity(entity)
    if out is None:
        return None
    if out["type"] == "ConstructionPlane":
        # A component's own planes are no timeline item.
        out["index"] = _try(lambda: entity.timelineObject.index)
    elif out["type"] == "BRepFace":
        out["made_by"] = _made_by(entity, extrudes)
    elif out["type"] == "Profile":
        out["sketch"] = _sketch_ref(entity.parentSketch)
    return out


def _plane(plane, extrudes: list) -> dict:
    """A construction plane: where it is, and for one offset from another, that one and how far."""
    definition = _try(lambda: plane.definition)
    out = {"surface": _surface(plane.geometry), "kind": _type(definition)}
    if out["kind"] == "ConstructionPlaneOffsetDefinition":
        out["offset"] = _length(definition, "offset")
        out["base"] = _reference(_try(lambda: definition.planarEntity), extrudes)
    elif out["kind"] == "ConstructionPlaneAtAngleDefinition":
        out["angle"] = _angle(definition, "angle")
        out["linear"] = _entity(_try(lambda: definition.linearEntity))
    return out


def _spread(feature, which: str) -> dict:
    """One direction of a rectangular pattern: how many instances, over what, on which sides."""
    return {
        "quantity": _amount(_try(lambda: getattr(feature, f"quantity{which}")), 1.0),
        "distance": _length(feature, f"distance{which}"),
        "symmetric": _try(lambda: getattr(feature, f"isSymmetricInDirection{which}")),
        "direction": _try(lambda: _unit(getattr(feature, f"direction{which}"))),
        "entity": _entity(_try(lambda: getattr(feature, f"direction{which}Entity"))),
    }


def _pattern(feature, kind: str) -> dict:
    out = {
        "seeds": [
            {"type": _type(e), "name": _try(lambda e=e: e.name)}
            for e in _collection(_try(lambda: feature.inputEntities))
        ],
        "suppressed_elements": _try(lambda: list(feature.suppressedElementsIds), []),
    }
    if kind == "CircularPatternFeature":
        return {
            "kind": "circular_pattern",
            **out,
            "axis": _entity(_try(lambda: feature.axis)),
            "quantity": _amount(_try(lambda: feature.quantity), 1.0),
            "angle": _angle(feature, "totalAngle"),
            "symmetric": _try(lambda: feature.isSymmetric),
        }
    # PatternDistanceType: the distance is the whole extent, or from one instance to the next.
    measure = {0: "extent", 1: "spacing"}.get(_try(lambda: feature.patternDistanceType))
    if kind == "RectangularPatternFeature":
        return {
            "kind": "rectangular_pattern",
            **out,
            "measure": measure,
            "directions": [_spread(feature, "One"), _spread(feature, "Two")],
        }
    return {
        "kind": "path_pattern",
        **out,
        "measure": measure,
        "quantity": _amount(_try(lambda: feature.quantity), 1.0),
        "distance": _length(feature, "distance"),
        "symmetric": _try(lambda: feature.isSymmetric),
        "flipped": _try(lambda: feature.isFlipDirection),
    }


def _loft(feature) -> dict:
    return {
        "kind": "loft",
        "operation": _OPERATIONS.get(_try(lambda: feature.operation)),
        "sections": [
            [_profile(p) for p in _collection(_try(lambda s=s: s.entity))]
            for s in _collection(_try(lambda: feature.loftSections))
        ],
        "rails": _try(lambda: feature.centerLineOrRails.count),
        "closed": _try(lambda: feature.isClosed),
        "solid": _try(lambda: feature.isSolid),
    }


_PATTERNS = ("CircularPatternFeature", "RectangularPatternFeature", "PathPatternFeature")
_EXPORTED = ("ExtrudeFeature", "RevolveFeature", "LoftFeature", "SweepFeature", *_PATTERNS)


def _feature(feature) -> dict:
    kind = _type(feature)
    if kind in _PATTERNS:
        return _pattern(feature, kind)
    if kind == "LoftFeature":
        return _loft(feature)
    picked = _collection(_try(lambda: feature.profile))
    sketch = next(
        (_try(lambda p=p: p.parentSketch) for p in picked if _type(p) in ("Profile", "SketchText")), None
    )
    out = {
        "component": _try(lambda: feature.parentComponent.name),
        "operation": _OPERATIONS.get(_try(lambda: feature.operation)),
        "solid": _try(lambda: feature.isSolid),
        "profiles": [_profile(p) for p in picked],
        "bodies": [_try(lambda b=b: b.name) for b in _collection(_try(lambda: feature.bodies))],
        "participants": [_try(lambda b=b: b.name) for b in _try(lambda: list(feature.participantBodies), [])],
    }
    if kind == "SweepFeature":
        return {"kind": "sweep", **out}
    if kind == "RevolveFeature":
        out["kind"] = "revolve"
        out["axis"] = _entity(_try(lambda: feature.axis), sketch)
        out["extent"] = _side(_try(lambda: feature.extentDefinition), sketch)
        return out
    out["kind"] = "extrude"
    out["start"] = _start(_try(lambda: feature.startExtent), sketch)
    two = _try(lambda: feature.hasTwoExtents, False)
    out["sides"] = [_side(_try(lambda: feature.extentOne), sketch)]
    out["tapers"] = [_angle(feature, "taperAngleOne")]
    if two:
        out["sides"].append(_side(_try(lambda: feature.extentTwo), sketch))
        out["tapers"].append(_angle(feature, "taperAngleTwo"))
    return out


# The members of a constraint or a dimension that are entities of the sketch, by their API names.
_MEMBERS = (
    "point",
    "entity",
    "ellipse",
    "pointOne",
    "pointTwo",
    "pointThree",
    "entityOne",
    "entityTwo",
    "symmetryLine",
    "midPointCurve",
    "line",
    "lineOne",
    "lineTwo",
    "curve",
    "curveOne",
    "curveTwo",
    "circle",
    "arc",
)


def _drawn(entity, sketch) -> dict | None:
    """A sketch entity as its shape in the sketch's own coordinates, by which it is found in the file."""
    kind = _type(entity)
    if kind is None or not kind.startswith("Sketch"):
        return None
    out = {"type": kind}
    if entity == _try(lambda: sketch.originPoint):
        return {"type": "origin"}
    for key, read in (
        ("at", lambda: _mm(entity.geometry)[:2]),
        ("start", lambda: _mm(entity.startSketchPoint.geometry)[:2]),
        ("end", lambda: _mm(entity.endSketchPoint.geometry)[:2]),
        ("centre", lambda: _mm(entity.centerSketchPoint.geometry)[:2]),
        ("radius", lambda: entity.radius * _CM),
    ):
        value = _try(read)
        if value is not None:
            out[key] = value
    if kind == "SketchPoint":
        # Several points can lie on one place: the curves this one ends or centres tell it apart.
        curves = _collection(_try(lambda: entity.connectedEntities))
        out["of"] = [_drawn(c, sketch) for c in curves if _type(c) != "SketchPoint"]
    return out


def _members(record, sketch) -> dict:
    found = {m: _drawn(_try(lambda m=m: getattr(record, m)), sketch) for m in _MEMBERS}
    return {k: v for k, v in found.items() if v is not None}


def _constraints(sketch) -> list[dict]:
    return [
        {"type": _type(c), **_members(c, sketch)}
        for c in _collection(_try(lambda: sketch.geometricConstraints))
    ]


def _dimensions(sketch) -> list[dict]:
    return [
        {
            "type": _type(d),
            "driving": _try(lambda d=d: d.isDriving),
            "parameter": _try(lambda d=d: d.parameter.name),
            "expression": _try(lambda d=d: d.parameter.expression),
            "orientation": _try(lambda d=d: d.orientation),
            **_members(d, sketch),
        }
        for d in _collection(_try(lambda: sketch.sketchDimensions))
    ]


def _fixed(sketch) -> list[dict]:
    """The curves and points fixed by hand: a projected one is held by what it is projected from."""
    drawn = (*_collection(sketch.sketchCurves), *_collection(sketch.sketchPoints))
    held = [e for e in drawn if _try(lambda e=e: e.isFixed) and not _try(lambda e=e: e.isReference)]
    return [shape for e in held if (shape := _drawn(e, sketch)) and shape["type"] != "origin"]


def _projected(sketch) -> list[dict]:
    """The curves and points projected from the design, each with the entity it comes from.

    Read with the timeline just after the sketch: later on, a source that a feature has consumed is gone.
    """
    out = []
    for e in (*_collection(sketch.sketchCurves), *_collection(sketch.sketchPoints)):
        source = _try(lambda e=e: e.referencedEntity) if _try(lambda e=e: e.isReference) else None
        shape = _drawn(e, sketch) if source is not None else None
        if shape is None:
            continue
        told = {"type": _type(source), "in_root": _try(lambda s=source: s.assemblyContext) is not None}
        if told["type"] == "BRepEdge":
            told["point"] = _try(lambda s=source: _mm(s.pointOnEdge))
        elif told["type"] == "BRepFace":
            told["point"] = _try(lambda s=source: _mm(s.pointOnFace))
            told["surface"] = _surface(source.geometry)
        elif told["type"] == "BRepVertex":
            told["point"] = _try(lambda s=source: _mm(s.geometry))
        elif told["type"].startswith("Sketch"):
            told["sketch"] = _sketch_ref(source.parentSketch)
            told["shape"] = _drawn(source, source.parentSketch)
        out.append({**shape, "source": told})
    return out


def _box(box) -> list[float] | None:
    return _try(lambda: [v * _CM for v in (box.minPoint.x, box.minPoint.y, box.maxPoint.x, box.maxPoint.y)])


def _text(text) -> dict:
    definition = _try(lambda: text.definition)
    layout = {"kind": _type(definition)}
    for key, read in (
        ("corner", lambda: _mm(definition.cornerPoint)[:2]),
        ("diagonal", lambda: _mm(definition.diagonalPoint)[:2]),
        ("horizontal", lambda: definition.horizontalAlignment),
        ("vertical", lambda: definition.verticalAlignment),
        ("character_spacing", lambda: definition.characterSpacing),
        ("above_path", lambda: definition.isAbovePath),
        ("path", lambda: _entity(definition.path)),
    ):
        value = _try(read)
        if value is not None:
            layout[key] = value
    return {
        "text": _try(lambda: text.text),
        "font": _try(lambda: text.fontName),
        "height": _try(lambda: text.height * _CM),
        "height_expression": _try(lambda: text.heightParameter.expression),
        "position": _try(lambda: _mm(text.position)[:2]),
        "angle": _try(lambda: text.angle * 180.0 / 3.141592653589793),
        "style": _try(lambda: text.textStyle),
        "flipped": [_try(lambda: text.isHorizontalFlip), _try(lambda: text.isVerticalFlip)],
        "layout": layout,
        # The letters' own outline, not the frame: read on a private engraving, its edges in the body.
        "box": _box(_try(lambda: text.boundingBox)),
    }


def _items(timeline) -> list:
    """Every feature item of the timeline once, those inside a group included, in timeline order."""
    found = {}

    def add(item) -> None:
        if _try(lambda: item.isGroup, False):
            for child in _collection(item):
                add(child)
        elif (index := _try(lambda: item.index)) is not None:
            # An item Fusion gives no place is in no order with the others: nothing can stand on it.
            found[index] = item

    for item in _collection(timeline):
        add(item)
    return [found[i] for i in sorted(found)]


def _bodies(design) -> list[dict]:
    """Every body of the finished design as Fusion measures it, at the precision the converter compares."""
    out = []
    for component in _collection(design.allComponents):
        for body in _collection(component.bRepBodies):
            box = _try(lambda b=body: b.preciseBoundingBox) or _try(lambda b=body: b.boundingBox)
            measured = _try(lambda b=body: b.getPhysicalProperties(3))  # VeryHighCalculationAccuracy
            out.append(
                {
                    "name": _try(lambda b=body: b.name),
                    "component": _try(lambda c=component: c.name),
                    "solid": _try(lambda b=body: b.isSolid),
                    "faces": _try(lambda b=body: b.faces.count),
                    "volume": _try(lambda m=measured: m.volume * _CM**3),
                    "area": _try(lambda m=measured: m.area * _CM**2),
                    "centre": _try(lambda m=measured: _mm(m.centerOfMass)),
                    "box": _try(lambda b=box: [_mm(b.minPoint), _mm(b.maxPoint)]),
                }
            )
    return out


def _definitions(design) -> dict:
    features, sketches, planes, items = [], [], [], []
    extrudes = []  # the extrudes the walk has passed, with their timeline indexes
    bodies = _bodies(design)  # read before the timeline is rolled back
    for item in _items(design.timeline):
        record = {"index": item.index, "name": _try(lambda item=item: item.name)}
        try:
            record["suppressed"] = _try(lambda item=item: item.isSuppressed)
            entity = _try(lambda item=item: item.entity)
            record["type"] = _type(entity)
            items.append(dict(record))
            if record["suppressed"]:
                continue
            if record["type"] == "ExtrudeFeature":
                extrudes.append((item.index, entity))
            on = None
            if record["type"] == "Sketch":
                # The face a sketch stands on is told only from before the sketch.
                item.rollTo(True)
                on = _reference(_try(lambda e=entity: e.referencePlane), extrudes)
            if record["type"] in ("Sketch", "ConstructionPlane"):
                item.rollTo(False)
            if record["type"] == "ConstructionPlane":
                planes.append({**record, **_plane(entity, extrudes)})
            elif record["type"] == "Sketch":
                texts = [_text(t) for t in _collection(_try(lambda e=entity: e.sketchTexts))]
                sketches.append(
                    {
                        **record,
                        "component": _try(lambda e=entity: e.parentComponent.name),
                        "origin": _try(lambda e=entity: _mm(e.origin)),
                        "x": _try(lambda e=entity: _unit(e.xDirection)),
                        "y": _try(lambda e=entity: _unit(e.yDirection)),
                        "curves": _try(lambda e=entity: e.sketchCurves.count),
                        "on": on,
                        "texts": texts,
                        "constraints": _constraints(entity),
                        "dimensions": _dimensions(entity),
                        "fixed": _try(lambda e=entity: _fixed(e)),
                        "projected": _try(lambda e=entity: _projected(e)),
                    }
                )
            elif record["type"] in _EXPORTED:
                # A profile, a target face and an axis exist only with the timeline at the feature.
                item.rollTo(True)
                features.append({**record, **_feature(item.entity)})
        except Exception as exc:  # noqa: BLE001  (one unreadable feature does not cost the others)
            features.append({**record, "error": str(exc)})
    return {
        "bodies": bodies,
        "timeline": items,
        "planes": planes,
        "sketches": sketches,
        "features": features,
    }


def _files(folder):
    # `item(i)` asks the cloud for the whole listing again at every call: each folder is read once.
    yield from folder.dataFiles.asArray()
    for inner in folder.dataFolders.asArray():
        yield from _files(inner)


def run(_context) -> None:
    """Fusion's entry point: does what the host wrote in `REQUEST` and prints one JSON line."""
    import adsk.core

    app = adsk.core.Application.get()
    if REQUEST["do"] == "documents":
        documents = [_try(lambda d=d: d.name) for d in _collection(app.documents)]
        print(json.dumps({"documents": documents}))
        return
    before = app.activeDocument
    if REQUEST.get("file"):
        options = app.importManager.createFusionArchiveImportOptions(REQUEST["file"])
        _export(app, app.importManager.importToNewDocument(options), before, REQUEST["design"], None)
        return
    projects = app.data.activeHub.dataProjects
    files = (f for i in range(projects.count) for f in _files(projects.item(i).rootFolder))
    if REQUEST["do"] == "list":
        print(json.dumps({"designs": sorted(f.name for f in files if f.fileExtension == "f3d")}))
        return
    named = [f for f in files if f.fileExtension == "f3d" and f.name == REQUEST["design"]]
    if len(named) > 1 and REQUEST.get("which") is None:
        # The hub allows it, and only one of them is the file on disk: never picked in silence.
        said = f"{len(named)} designs are named {REQUEST['design']!r}: add #1 to #{len(named)} to the name"
        print(json.dumps({"error": said}))
        return
    place = (REQUEST.get("which") or 1) - 1
    if not 0 <= place < len(named):
        print(json.dumps({"error": f"no design {place + 1} named {REQUEST['design']!r} in the active hub"}))
        return
    wanted = named[place]
    _export(app, app.documents.open(wanted, True), before, wanted.name, wanted.id)


def _export(app, document, before, name: str, ident: str | None) -> None:
    """Write the definitions of an open document, and close it without saving whatever happens."""
    import adsk.fusion

    try:
        design = adsk.fusion.Design.cast(document.products.itemByProductType("DesignProductType"))
        out = {
            "format": FORMAT,
            "version": VERSION,
            "design": name,
            "id": ident,
            "fusion": app.version,
            **_definitions(design),
        }
        Path(REQUEST["out"]).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        summary = {"features": len(out["features"]), "sketches": len(out["sketches"])}
    finally:
        document.close(False)
        if before and before.isValid:
            before.activate()
    print(json.dumps({"written": REQUEST["out"], **summary}))


# --- on the host ----------------------------------------------------------------------------------


def _post(body: dict, session: str | None, timeout: float) -> tuple[str | None, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json,text/event-stream"}
    if session:
        headers["mcp-session-id"] = session
    request = urllib.request.Request(MCP_URL, json.dumps(body).encode(), headers)
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return reply.headers.get("mcp-session-id") or session, reply.read().decode()


def source_for(request: dict) -> str:
    """This file's own source with the request written in it: what Fusion is sent to run."""
    source = Path(__file__).read_text(encoding="utf-8")
    return source.replace("REQUEST = {}", f"REQUEST = json.loads({json.dumps(json.dumps(request))})", 1)


def answer_of(reply: str) -> dict:
    """The JSON line `run` printed, out of the MCP reply that wraps what the script wrote."""
    text = json.loads(reply)["result"]["content"][0]["text"]
    told = json.loads(text, strict=False)
    if not told.get("success"):
        raise RuntimeError(str(told.get("error") or told.get("message"))[-2000:])
    return json.loads(told["message"].strip().splitlines()[-1])


def split_name(design: str) -> tuple[str, int | None]:
    """A design's name and which of its namesakes is meant (`name#2`), or None for the only one."""
    name, mark, number = design.rpartition("#")
    return (name, int(number)) if mark and number.isdigit() and name else (design, None)


def ask(request: dict, timeout: float) -> dict:
    hello = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "f3d2solidcraft", "version": str(VERSION)},
    }
    session, _ = _post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": hello}, None, timeout)
    _post({"jsonrpc": "2.0", "method": "notifications/initialized"}, session, timeout)
    arguments = {"featureType": "script", "object": {"script": source_for(request)}}
    call = {"name": "fusion_mcp_execute", "arguments": arguments}
    _, reply = _post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": call}, session, timeout)
    return answer_of(reply)


def wait_until_closed(names: list[str], timeout: float, patience: float) -> None:
    """Return once Fusion answers and none of these designs is open in it, else raise TimeoutError."""
    end = time.monotonic() + patience
    while True:
        # Fusion shows an open cloud document as "name vN".
        opened = [d or "" for d in ask({"do": "documents"}, timeout)["documents"]]
        busy = [d for d in opened if any(d == n or d.startswith(f"{n} v") for n in names)]
        if not busy:
            return
        if time.monotonic() > end:
            raise TimeoutError(f"still open in Fusion: {', '.join(busy)}")
        time.sleep(15)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument(
        "--design",
        action="append",
        help="a design's name in the active hub, name#2 for the second of that name; repeatable",
    )
    what.add_argument("--file", action="append", type=Path, help="a .f3d on disk; repeatable")
    what.add_argument("--list", action="store_true", help="print the names of the active hub's designs")
    parser.add_argument("--out", type=Path, help="folder the <design>.definitions.json files go to")
    parser.add_argument("--timeout", type=float, default=1800.0, help="seconds to wait for one script")
    parser.add_argument("--patience", type=float, default=900.0, help="seconds to wait for Fusion to be free")
    args = parser.parse_args()
    if args.list:
        print(json.dumps(ask({"do": "list"}, args.timeout), ensure_ascii=False))
        return 0
    if args.out is None:
        parser.error("--design and --file need --out")
    args.out.mkdir(parents=True, exist_ok=True)
    failed = False
    asked = [(*split_name(d), None) for d in args.design or []]
    asked += [(f.stem, None, str(f.resolve(strict=True))) for f in args.file or []]
    for name, which, file in asked:
        if file is None:
            wait_until_closed([n for n, _, _ in asked], args.timeout, args.patience)
        target = args.out.resolve() / f"{name}.definitions.json"
        try:
            told = ask(
                {"do": "export", "design": name, "which": which, "file": file, "out": str(target)},
                args.timeout,
            )
        except RuntimeError as exc:
            told = {"error": str(exc)}
        failed = failed or "error" in told
        print(json.dumps({"design": name, **told}, ensure_ascii=False), flush=True)
    return 1 if failed else 0


if __name__ == "__main__" and not REQUEST:
    sys.exit(main())
