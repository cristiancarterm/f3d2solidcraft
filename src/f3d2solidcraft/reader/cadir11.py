"""Translate cadmpeg's CADIR 11 document into the reader's internal record shape.

The parser in `cadir.py` was written against CADIR 10, the IR cadmpeg 0.6 wrote, and its rules are
calibrated on measurements of that layout. CADIR 11 (cadmpeg 0.7) is a redesign rather than a rename:
features, sketches and parameters live in `design`, the B-rep arenas in `geometry`, each feature's
operation is a tagged `{kind, value}`, sizes are dimensions bound to parameters, and the kernel
history is a chain of evaluations instead of per-feature input topologies.

So this module turns a CADIR 11 document into the shape the parser reads, the reader's internal
record shape, inherited from CADIR 10: `model.features` with `ordinal`, `name`, `source_tag`,
`outputs` and a `definition` tagged by `definition`; `model.sketches` with `placement` and
`profiles`; `sketch_entities[].geometry`; `sketch_constraints[].definition`; `parameters` with
`owner`, `expression` and `value`; `feature_input_topologies` for what a feature's input state holds;
the B-rep arenas, product definitions, occurrences and appearances beside them. Nothing reads this
shape but the parser: it is an internal contract, not a cadmpeg wire.

The rule throughout is the one the parser follows. Where CADIR 11 states a fact CADIR 10 stated, it
is carried over; where it states more (a profile's regions picked with their boundaries, a fillet's
edges with a point on each), the more is kept; where it states no equivalent, or states something that
cannot be translated faithfully, the record is left in a shape the parser already treats as unmapped,
so the conversion reports it. No value is invented: a default is never written for a fact the file
does not hold.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from urllib.parse import unquote

from f3d2solidcraft.geometry import (
    UnsupportedGeometry,
    interior_point,
    nurbs_at,
    nurbs_curve,
    polygon_area,
    segment_distance,
)

# The IR this translation reads: the one cadmpeg 0.7 writes. A string in the dump, "ir_version": "11".
CADIR_VERSION = "11"

# The B-rep arenas of a state, and the record kind a `removed` reference names in each.
_ARENAS = {
    "body": "bodies",
    "region": "regions",
    "shell": "shells",
    "face": "faces",
    "loop": "loops",
    "coedge": "coedges",
    "edge": "edges",
    "vertex": "vertices",
    "point": "points",
    "surface": "surfaces",
    "curve": "curves",
    "subd": "subds",
    "pcurve": "pcurves",
    "procedural_surface": "procedural_surfaces",
    "procedural_curve": "procedural_curves",
}

# How near a spline the middle of its tangent handle is, in mm, and how far from the spline's own way the
# handle may run, as a sine. Fusion's solver leaves them a little apart: 1.05e-5 mm on the one read.
_ON_SPLINE = 1e-4
_ALONG_SPLINE = 1e-4
_SPLINE_STEPS = 400

# The Fusion timeline label of a feature, in its id: `f3d:model:feature#52:<stream><n>:<label><index>:<item>`,
# where `<n>` is the byte length of the escaped label. CADIR 11 drops IR 10's `source_tag`, and the
# label in the id is what that field held: compared feature by feature against cadmpeg 0.6.11's IR
# 10 of the same files, the two agree on every feature. The routing by label (`MAPPERS`) and the
# pairing with ezf3d's records (`_same_label`) read it.
_FEATURE_ID = re.compile(r"^f3d:model:feature#\d+:(?P<stream>.*?)(?P<n>\d+):(?P<rest>.*):(?P<item>\d+)$")

# The quantity a parameter's kind declares, as the parser's `ModelParameter.kind` names it.
_QUANTITIES = {
    (1, 0, 0, 0): "length",
    (0, 0, 1, 0): "angle",
    (0, 0, 0, 0): "real",
}


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _tagged(value: object) -> tuple[str | None, object]:
    """A wire enum's variant and its payload.

    The wire tags a variant under `kind` and puts a non-record payload under `value`; a struct
    variant's fields sit beside `kind` instead (spec section 2.5). Either way this returns the payload:
    the `value`, or the fields without `kind`, or None for a unit variant.
    """
    d = _dict(value)
    kind = d.get("kind")
    if set(d) <= {"kind", "value"}:
        payload = d.get("value")
    else:
        payload = {k: x for k, x in d.items() if k != "kind"}
    return (kind if isinstance(kind, str) else None), payload


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def feature_label(ident: object) -> tuple[str, str] | None:
    """The Fusion label and the index a feature's id carries ("Extrude", "3"), or None when it holds none."""
    m = _FEATURE_ID.match(ident) if isinstance(ident, str) else None
    if m is None:
        return None
    raw, n = m["rest"].encode(), int(m["n"])
    if n > len(raw):
        return None
    try:
        label, index = unquote(raw[:n].decode()), raw[n:].decode()
    except UnicodeDecodeError:
        return None
    return (label, index) if label and (index == "" or index.isdigit()) else None


class _Values:
    """The design's parameters, to resolve a `Dimension` to the number its parameter caches."""

    def __init__(self, parameters: list) -> None:
        self.by_id = {p["id"]: p for p in parameters if isinstance(p, dict) and isinstance(p.get("id"), str)}

    def number(self, dimension: object) -> float | None:
        """A literal, a parameter's cached number, or its negation; None for anything else."""
        kind, value = _tagged(dimension)
        if kind == "literal":
            return _number(value)
        if kind in ("parameter", "negated") and isinstance(value, str):
            _, cached = _tagged(_dict(self.by_id.get(value)).get("value"))
            number = _number(cached)
            if number is None:
                return None
            return -number if kind == "negated" else number
        return None

    def parameter(self, dimension: object) -> tuple[str | None, bool]:
        """The name of the parameter a dimension binds, and whether it binds its negation."""
        kind, value = _tagged(dimension)
        if kind in ("parameter", "negated") and isinstance(value, str):
            name = _dict(self.by_id.get(value)).get("name")
            return (name if isinstance(name, str) else None), kind == "negated"
        return None, False

    def flag(self, dimension: object) -> bool | None:
        kind, value = _tagged(dimension)
        if kind == "literal" and isinstance(value, bool):
            return value
        if kind in ("parameter", "negated") and isinstance(value, str):
            _, cached = _tagged(_dict(self.by_id.get(value)).get("value"))
            if isinstance(cached, bool):
                return (not cached) if kind == "negated" else cached
        return None


# --- states ---------------------------------------------------------------------------------------


class _States:
    """The B-rep at each position of the timeline the file stores, composed from its evaluations.

    CADIR 11 stores a state as a base and a delta (spec section 5.4): the base's records, minus
    `removed`, with `delta.records` inserted or replacing. A Fusion design chains back from the current
    model, so a state's base is a later state and, at the end of the chain, the current geometry.
    Composing them gives what CADIR 10 handed over per feature: the bodies a feature touched and the
    bodies and faces its input state held.
    """

    def __init__(self, design: dict, geometry: dict) -> None:
        self.current = {arena: self._index(geometry.get(arena)) for arena in _ARENAS.values()}
        self.evaluations = {
            e["id"]: e for e in _list(design.get("evaluations")) if isinstance(e, dict) and "id" in e
        }
        self.after: dict[str, str] = {}
        for e in self.evaluations.values():
            feature = self._after_feature(e.get("of"), state=True)
            if feature is not None and e.get("content") is not None:
                self.after[feature] = e["id"]
        self.current_at = {
            f
            for scope in _list(design.get("scopes"))
            for current in _list(_dict(scope).get("current"))
            if (f := self._position_feature(_dict(current).get("at"))) is not None
        }
        self._memo: dict[str, dict | None] = {}

    @staticmethod
    def _index(records: object) -> dict[str, dict]:
        return {r["id"]: r for r in _list(records) if isinstance(r, dict) and isinstance(r.get("id"), str)}

    @staticmethod
    def _position_feature(position: object) -> str | None:
        kind, value = _tagged(position)
        if kind != "after":
            return None
        member, feature = _tagged(value)
        return feature if member == "feature" and isinstance(feature, str) else None

    def _after_feature(self, of: object, state: bool) -> str | None:
        kind, value = _tagged(of)
        return self._position_feature(value) if kind == "state" and state else None

    def _compose(self, eid: str, seen: frozenset[str] = frozenset()) -> dict | None:
        if eid in self._memo:
            return self._memo[eid]
        evaluation = self.evaluations.get(eid)
        content = _dict(_dict(evaluation).get("content"))
        if not content or eid in seen:
            return None
        kind, value = _tagged(content.get("base"))
        if kind == "empty":
            base = {arena: {} for arena in _ARENAS.values()}
        elif kind == "current":
            # The scope's current state, which the geometry layer holds; only where it is the state
            # at that very position, since a base names it by position.
            base = self.current if self._position_feature(value) in self.current_at else None
        elif kind == "evaluation" and isinstance(value, str):
            base = self._compose(value, seen | {eid})
        else:
            base = None
        if base is None:
            self._memo[eid] = None
            return None
        delta = _dict(content.get("delta"))
        state = {arena: dict(records) for arena, records in base.items()}
        for ref in _list(delta.get("removed")):
            kind, ident = _tagged(ref)
            arena = _ARENAS.get(kind or "")
            if arena is not None and isinstance(ident, str):
                state[arena].pop(ident, None)
        records = _dict(delta.get("records"))
        for arena in _ARENAS.values():
            state[arena].update(self._index(records.get(arena)))
        self._memo[eid] = state
        return state

    def at(self, feature: str) -> dict | None:
        """The state after a feature, where the file stores it; None where it does not."""
        if feature in self.after:
            return self._compose(self.after[feature])
        return self.current if feature in self.current_at else None

    @staticmethod
    def signatures(state: dict) -> dict[str, str]:
        """Per body, a digest of its records, its faces and their surfaces, so a change shows."""
        regions, shells, surfaces = state["regions"], state["shells"], state["surfaces"]
        parts: dict[str, list[str]] = {b: [json.dumps(r, sort_keys=True)] for b, r in state["bodies"].items()}
        for face in state["faces"].values():
            shell = _dict(shells.get(face.get("shell")))
            body = _dict(regions.get(shell.get("region"))).get("body")
            if body in parts:
                surface = surfaces.get(face.get("surface"))
                parts[body].append(json.dumps([face, shell, surface], sort_keys=True))
        return {b: "\n".join(sorted(p)) for b, p in parts.items()}


# --- sketches -------------------------------------------------------------------------------------


def _uv(value: object) -> dict:
    return _dict(value)


def _curve(curve: object) -> dict:
    """A CADIR 11 planar curve as the parser's `geometry`: the IR 10 field names, same numbers."""
    kind, value = _tagged(curve)
    v = _dict(value)
    if kind == "point":
        return {"kind": "point", "position": _uv(value)}
    if kind == "line":
        return {"kind": "line", "start": _uv(v.get("start")), "end": _uv(v.get("end"))}
    if kind == "circle":
        return {"kind": "circle", "center": _uv(v.get("center")), "radius": v.get("radius")}
    if kind == "arc":
        return {
            "kind": "arc",
            "center": _uv(v.get("center")),
            "radius": v.get("radius"),
            "start_angle": v.get("start"),
            "end_angle": v.get("end"),
        }
    if kind == "nurbs":
        return {"kind": "nurbs", "curve": v}
    # Ellipse, parabola, hyperbola, infinite line, a spatial curve: kept under their own kind with
    # their own fields, which no mapper draws, so each is reported as an entity it cannot draw.
    return {"kind": kind or "unknown", **v}


def _text(value: object, options: dict, values: _Values) -> dict:
    """A sketch text's words and style. CADIR 11 states no place for it: Fusion keeps that in a frame."""
    text = _dict(_dict(value).get("text"))
    height = text.get("height") or _tagged(options.get("f3d:text_height"))[1]
    return {
        "kind": "text",
        "text": text.get("content"),
        "font": text.get("font"),
        "height": values.number(height),
        "height_param": values.parameter(height)[0],
        "angle": values.number(text.get("angle")),
    }


def _entity(e: dict, values: _Values) -> dict:
    kind, value = _tagged(e.get("definition"))
    if kind == "free":
        geometry = _curve(value)
    elif kind == "defined":
        solved = _dict(value).get("solved")
        geometry = _curve(solved) if solved is not None else {"kind": "unknown"}
    else:
        geometry = {"kind": "unknown"}
    form, stated = _tagged(_dict(value).get("form")) if kind == "defined" else (None, None)
    if form == "text":
        geometry = _text(stated, _dict(e.get("native_options")), values)
    return {
        "id": e.get("id"),
        "sketch": e.get("sketch"),
        "construction": e.get("construction") is True,
        "geometry": geometry,
        "derived": form == "derived",
    }


def _lay_handles_aside(entities: dict[str, dict], relations: list) -> None:
    """Make construction of each line that is only a spline's tangent handle.

    Fusion keeps the handle of a fit point as a line of the sketch, solid like any other, and leaves it
    out of the regions; drawn as an edge it cuts the region it crosses. The file has no word for it, but
    what it is shows: its midpoint is held on a point of a spline, and it runs along the spline there.
    Read on the only two of the 35 private designs' sketches that have one, and on no other line of them.
    """
    splines: dict[str, list[tuple]] = {}
    for e in entities.values():
        if e["geometry"].get("kind") == "nurbs":
            try:
                splines.setdefault(e["sketch"], []).append(nurbs_curve(e["geometry"]))
            except UnsupportedGeometry:
                continue
    for relation in relations:
        kind, v = _tagged(relation)
        line = entities.get(_entity_of(_dict(v).get("of"))) if kind == "midpoint" else None
        point = entities.get(_dict(v).get("point")) if line is not None else None
        if point is None or line["geometry"].get("kind") != "line" or line["derived"]:
            continue
        a, b, at = (_flat(p) for p in (*(line["geometry"].get(k) for k in ("start", "end")), _place(point)))
        if None not in (a, b, at) and any(
            _runs_along(s, at, (b[0] - a[0], b[1] - a[1])) for s in splines.get(line["sketch"], ())
        ):
            line["construction"] = True


def _place(point: dict) -> object:
    return point["geometry"].get("position")


def _flat(point: object) -> tuple[float, float] | None:
    p = _dict(point)
    return (float(p["u"]), float(p["v"])) if p.get("u") is not None and p.get("v") is not None else None


def _runs_along(spline: tuple, at: tuple[float, float], way: tuple[float, float]) -> bool:
    """Whether a spline passes through a point (within `_ON_SPLINE`) and runs there as `way` does."""
    degree, knots, poles, weights = spline
    low, high = knots[degree], knots[-degree - 1]
    step = (high - low) / _SPLINE_STEPS

    def away(t: float) -> float:
        return math.dist(nurbs_at(degree, knots, poles, weights, [t])[0], at)

    try:
        near = min((low + i * step for i in range(_SPLINE_STEPS + 1)), key=away)
        a, b = max(low, near - step), min(high, near + step)
        while b - a > step * 1e-7:
            third = (b - a) / 3
            a, b = (a, b - third) if away(a + third) < away(b - third) else (a + third, b)
        t = (a + b) / 2
        if away(t) > _ON_SPLINE:
            return False
        p, q = nurbs_at(degree, knots, poles, weights, [max(low, t - step / 1e3), min(high, t + step / 1e3)])
    except UnsupportedGeometry:
        return False
    along = (q[0] - p[0], q[1] - p[1])
    size = math.hypot(*along) * math.hypot(*way)
    return size > 0.0 and abs(along[0] * way[1] - along[1] * way[0]) <= _ALONG_SPLINE * size


def _operand(value: object) -> dict:
    """An operand as IR 10 wrote a locus: an entity, or the sketch frame or model geometry by kind."""
    kind, payload = _tagged(value)
    if kind == "entity":
        return {"kind": "entity", "entity": payload}
    if kind == "frame":
        return {"kind": "frame", "frame": payload}
    return {"kind": kind or "unknown"}


def _entity_of(value: object) -> str:
    """The entity id of an operand, or "" where it is the frame or model geometry."""
    kind, payload = _tagged(value)
    return payload if kind == "entity" and isinstance(payload, str) else ""


def _dimension(value: object) -> object:
    """A dimension's binding as IR 10 named it: a parameter id, `{id, negated}`, or None for a literal."""
    kind, payload = _tagged(value)
    if kind == "parameter" and isinstance(payload, str):
        return payload
    if kind == "negated" and isinstance(payload, str):
        return {"id": payload, "negated": True}
    return None


def _with_parameter(defn: dict, value: object, values: _Values) -> dict:
    bound = _dimension(value)
    if bound is not None:
        defn["parameter"] = bound
    else:
        defn["value"] = values.number(value)
    return defn


def _relation(relation: object, values: _Values) -> dict:
    """A sketch relation as the IR 10 constraint record the sketch mapper reads (spec section 6.1)."""
    kind, value = _tagged(relation)
    v = _dict(value)
    a, b = v.get("a"), v.get("b")
    if kind in ("perpendicular", "parallel", "tangent", "collinear", "concentric", "curvature"):
        return {"kind": kind, "first": _entity_of(a), "second": _entity_of(b)}
    if kind == "coincident":
        if _tagged(a)[0] == "entity" and _tagged(b)[0] == "entity":
            return {"kind": "coincident", "entities": [_entity_of(a), _entity_of(b)]}
        # Against the sketch's own origin or axes: IR 10 named the origin as a point entity of the
        # sketch, which CADIR 11 does not keep (a `Frame` operand instead).
        return {"kind": "coincident_loci", "loci": [_operand(a), _operand(b)]}
    if kind in ("horizontal", "vertical"):
        if b is None:
            return {"kind": kind, "entity": _entity_of(a)}
        return {"kind": f"{kind}_points", "first": _operand(a), "second": _operand(b)}
    if kind == "midpoint":
        return {"kind": "midpoint", "point": v.get("point"), "entity": _entity_of(v.get("of"))}
    if kind == "symmetric":
        return {
            "kind": "symmetric",
            "first": _operand(a),
            "second": _operand(b),
            "axis": _entity_of(v.get("about")),
        }
    if kind == "equal":
        members = [_entity_of(m) for m in _list(v.get("members"))]
        if len(members) == 2:
            return {"kind": "equal", "first": members[0], "second": members[1]}
        return {"kind": "equal_many", "entities": members}
    if kind == "fixed":
        return {"kind": "fixed", "entity": _entity_of(v.get("of"))}
    if kind == "distance":
        return _with_parameter(_distance(v), v.get("value"), values)
    if kind == "radial":
        measure = v.get("measure") if isinstance(v.get("measure"), str) else "unknown"
        kind = measure if measure in ("radius", "diameter") else f"{measure}_radial"
        return _with_parameter({"kind": kind, "entity": v.get("of")}, v.get("value"), values)
    if kind == "angle":
        return _with_parameter(_angle(v), v.get("value"), values)
    if kind == "offset":
        pairs = [
            {"source": p[0], "result": p[1]}
            for p in _list(v.get("pairs"))
            if isinstance(p, list) and len(p) == 2
        ]
        defn = {"kind": "offset", "pairs": pairs, "distance": values.number(v.get("distance"))}
        bound = _dimension(v.get("distance"))
        if bound is not None:
            defn["parameter"] = bound
        return defn
    if kind == "pattern":
        return _pattern_relation(v, values)
    if kind == "native":
        operands = [_entity_of(o) for o in _list(v.get("operands"))]
        defn = {"kind": "native", "native_kind": v.get("kind"), "entities": [o for o in operands if o]}
        bound = [p for d in _list(v.get("values")) if (p := _dimension(d)) is not None]
        if len(bound) == 1:
            defn["parameter"] = bound[0]
        return defn
    # Length, polygon, slot, pierce, weight, fixed length and angle, equal distance: kept under their
    # own kind, which the sketch mapper reports as a constraint it does not rebuild.
    defn = {"kind": kind or "unknown", **{k: x for k, x in v.items() if k != "value"}}
    bound = _dimension(v.get("value"))
    if bound is not None:
        defn["parameter"] = bound
    return defn


def _distance(v: dict) -> dict:
    """A `Distance` relation: aligned (Euclidean), horizontal or vertical, or along another line."""
    a, b = v.get("a"), v.get("b")
    along, _ = _tagged(v.get("along"))
    if v.get("doubled") is True:
        return {"kind": "doubled_distance", "first": _operand(a), "second": _operand(b)}
    if along in ("horizontal", "vertical"):
        return {"kind": f"{along}_distance", "first": _operand(a), "second": _operand(b)}
    if along in (None, "aligned"):
        if _tagged(a)[0] == "entity" and _tagged(b)[0] == "entity":
            return {"kind": "distance", "entities": [_entity_of(a), _entity_of(b)]}
        return {"kind": "distance_loci", "first": _operand(a), "second": _operand(b)}
    return {"kind": "distance_along", "first": _operand(a), "second": _operand(b)}


def _angle(v: dict) -> dict:
    kind, value = _tagged(v.get("between"))
    if kind == "between" and isinstance(value, list) and len(value) == 2:
        return {
            "kind": "angle",
            "first": _operand(value[0]),
            "second": _operand(value[1]),
            "sector": v.get("sector"),
        }
    return {"kind": f"angle_{kind or 'unknown'}", "operands": value}


def _pattern_direction(spacing: object, direction: object, values: _Values, angular: bool) -> dict:
    """One way a sketch pattern runs: how many, how far, and the names of the parameters that say so.

    `spacing` is cadmpeg's word for what the amount is (`span`: from the first copy to the last). The
    amount is in millimetres, or in degrees for one that turns.
    """
    how, sizes = _tagged(spacing)
    sizes = _dict(sizes)
    across = next((key for key in sizes if key != "count"), None)
    amount, count = values.number(sizes.get(across)), values.number(sizes.get("count"))
    toward, at = _tagged(direction)
    turned = values.number(at) if toward == "angle" else None
    line = at if isinstance(at, str) else _tagged(at)[1]
    return {
        "spacing": how,
        "count": int(count) if count is not None else None,
        "count_parameter": values.parameter(sizes.get("count"))[0],
        "amount": math.degrees(amount) if angular and amount is not None else amount,
        "amount_parameter": values.parameter(sizes.get(across))[0],
        "angle": math.degrees(turned) if turned is not None else None,
        "line": line if toward not in (None, "angle") and isinstance(line, str) else None,
    }


def _pattern_relation(v: dict, values: _Values) -> dict:
    """A pattern drawn in a sketch: its seeds and copies, and what lays them out.

    The parameters of `directions` are given by name; the `..._parameter` keys beside it, by id.
    """
    layout, value = _tagged(v.get("layout"))
    spacing, amounts = _tagged(_dict(value).get("spacing"))
    pattern = {"seed": _list(v.get("seeds")), "instances": _list(v.get("instances")), "spacing": spacing}
    for key, dimension in _dict(amounts).items():
        bound = _dimension(dimension)
        if isinstance(bound, str):
            pattern[f"{key}_parameter"] = bound
    if layout == "circular":
        pattern["center"] = _operand(_dict(value).get("center"))
        pattern["directions"] = [_pattern_direction(_dict(value).get("spacing"), None, values, True)]
    else:
        pattern["directions"] = [
            _pattern_direction(_dict(d).get("spacing"), _dict(d).get("direction"), values, False)
            for d in _list(_dict(value).get("directions"))
        ]
    return {"kind": f"{layout or 'unknown'}_pattern", "pattern": pattern}


def _sketch(s: dict, loops: list[list[dict]], shown: dict[str, bool]) -> dict:
    """A sketch as IR 10 gave it. Its visibility is not a CADIR 11 field: the Fusion codec keeps it on
    the placement record the sketch's `native_ref` names, and a sketch with none is shown."""
    kind, _ = _tagged(s.get("plane"))
    resolved = _dict(_dict(s.get("plane")).get("resolved"))
    placement: dict = {"kind": kind or "unknown"}
    if kind == "placed" and resolved:
        placement = {
            "kind": "resolved",
            "frame": {
                "origin": resolved.get("origin"),
                "normal": resolved.get("z_axis"),
                "u_axis": resolved.get("x_axis"),
            },
        }
    return {
        "id": s.get("id"),
        "name": s.get("name"),
        "placement": placement,
        "profiles": loops,
        "visible": shown.get(s.get("native_ref"), True),
    }


def _sketch_visibility(placements: object) -> dict[str, bool]:
    shown = {}
    for p in _list(placements):
        visible = _dict(_dict(p).get("visibility")).get("visible")
        if isinstance(visible, bool) and isinstance(_dict(p).get("id"), str):
            shown[p["id"]] = visible
    return shown


# --- profiles -------------------------------------------------------------------------------------


def _use(u: dict) -> dict:
    fragment = _dict(u.get("fragment"))
    ends = _list(fragment.get("ends"))
    return {
        "entity": u.get("entity"),
        "reversed": u.get("reversed") if isinstance(u.get("reversed"), bool) else None,
        "fragment_index": fragment.get("index") if fragment else None,
        "fragment_count": fragment.get("count") if fragment else None,
        "ends": [[_dict(p).get("u"), _dict(p).get("v")] for p in ends] if len(ends) == 2 else None,
    }


def _parameter_of(geometry: dict, point: object) -> float | None:
    """Where a point lies on an entity, in the parameter the trimmed path reads (`geometry.segment_points`).

    A line runs 0 to 1 from its start to its end; a circle and an arc by the angle in radians from the
    +u axis. Any other kind is refused: its parameter is not established for this path.
    """
    if not isinstance(point, list) or len(point) != 2:
        return None
    u, v = _number(point[0]), _number(point[1])
    if u is None or v is None:
        return None
    kind = geometry.get("kind")
    if kind == "line":
        s, e = _dict(geometry.get("start")), _dict(geometry.get("end"))
        x0, y0, x1, y1 = (_number(s.get("u")), _number(s.get("v")), _number(e.get("u")), _number(e.get("v")))
        if None in (x0, y0, x1, y1):
            return None
        length2 = (x1 - x0) ** 2 + (y1 - y0) ** 2
        return ((u - x0) * (x1 - x0) + (v - y0) * (y1 - y0)) / length2 if length2 > 0 else None
    if kind in ("circle", "arc"):
        c = _dict(geometry.get("center"))
        cu, cv = _number(c.get("u")), _number(c.get("v"))
        if cu is None or cv is None:
            return None
        return math.atan2(v - cv, u - cu)
    return None


def _segment(use: dict, geometry: dict) -> dict | None:
    """One use of a ring as the IR 10 trimmed segment: the entity and the parameter range it covers."""
    kind = geometry.get("kind")
    if use["fragment_index"] is None:
        if kind == "line":
            start, end = 0.0, 1.0
        elif kind == "circle":
            start, end = 0.0, 2 * math.pi
        elif kind == "arc" and _number(geometry.get("start_angle")) is not None:
            start, end = float(geometry["start_angle"]), _number(geometry.get("end_angle"))
            if end is None:
                return None
        else:
            return None
    else:
        if use["ends"] is None:
            return None
        start, end = (_parameter_of(geometry, p) for p in use["ends"])
        if start is None or end is None:
            return None
        if kind == "arc":
            # The arc's own angles are absolute and its span runs counterclockwise from its start, so
            # both ends are put in the turn that begins at the arc's start.
            a0 = float(geometry["start_angle"])
            start = a0 + (start - a0) % (2 * math.pi)
            end = a0 + (end - a0) % (2 * math.pi)
        if kind in ("circle", "arc") and end <= start:
            end += 2 * math.pi
    return {
        "entity": use["entity"],
        "parameter_range": [start, end],
        "reversed": use["reversed"] is True,
    }


def _opaque_profile(picks: list, before: dict) -> dict | None:
    targets = [_tagged(_dict(p).get("target")) for p in picks]
    if not picks or any(kind != "native" for kind, _ in targets):
        return None
    within = [_tagged(_dict(v).get("within")) for _, v in targets]
    sketches = {s for kind, s in within if kind == "sketch" and isinstance(s, str)}
    if len(sketches) == 1 and all(kind == "sketch" for kind, _ in within):
        return {"kind": "sketch", "value": next(iter(sketches))}
    faces = []
    for p in picks:
        named = [_dict(r) for r in _list(_dict(p).get("resolved"))]
        if named:
            if len(named) != 1 or named[0].get("kind") != "face":
                return None
            faces.append(named[0].get("value"))
        else:
            # A face in another occurrence's context comes with no resolution, only the plane of its
            # witness: the one face of the input state in that plane is the face.
            faces.append(_witnessed_face(before, _dict(p).get("witness")))
    if not all(isinstance(f, str) for f in faces):
        return None
    held = [_face_profile(before, f) for f in faces]
    value: dict = {"faces": faces}
    if all(held):
        value["held"] = held
    return {"kind": "historical_faces", "value": value}


def _profile(
    profile: object, entities: dict[str, dict], loops: dict[str, list[list[dict]]], before: dict
) -> dict:
    """An extrude's `ProfileRef` as the IR 10 profile the parser reads, with the picks kept beside it.

    Every pick a sketch region of one sketch:
    - whole entities only: `sketch_regions` with loop indexes, each ring registered as a loop of the
      sketch (CADIR 11 lists no loops of its own: `Sketch.loops` comes back empty);
    - some fragment: `sketch_regions` with each region a `trimmed` boundary, the parameter ranges
      read off the fragment ends, and each of its hole rings a boundary of its own.
    Picks the codec could not type are read as IR 10 read them: placed only within one sketch, the
    profile kind `sketch` (the whole sketch, what cadmpeg 0.6 wrote for them); resolved to B-rep
    faces, `historical_faces`. Any other mix: `native`, unmapped.
    """
    kind, value = _tagged(_dict(profile).get("picks"))
    picks = _list(value) if kind == "named" else []
    opaque = _opaque_profile(picks, before)
    if opaque is not None:
        return opaque
    regions = []
    for pick in picks:
        target, region = _tagged(_dict(pick).get("target"))
        if target != "sketch_region":
            return {"kind": "native", "value": {"picks": []}}
        region = _dict(region)
        ring = _dict(region.get("region"))
        regions.append(
            {
                "sketch": region.get("sketch"),
                "outer": [_use(u) for u in _list(ring.get("outer")) if isinstance(u, dict)],
                "holes": [
                    [_use(u) for u in _list(h) if isinstance(u, dict)] for h in _list(ring.get("holes"))
                ],
            }
        )
    sketches = {r["sketch"] for r in regions}
    if not regions or len(sketches) != 1 or not isinstance(next(iter(sketches)), str):
        return {"kind": "native", "value": {"picks": regions}}
    sketch = next(iter(sketches))
    rings = [ring for r in regions for ring in (r["outer"], *r["holes"])]
    if all(u["fragment_index"] is None for ring in rings for u in ring):
        own = loops.setdefault(sketch, [])
        keyed = [[(u["entity"], u["reversed"] is True) for u in loop] for loop in own]

        def index(ring: list[dict]) -> int:
            key = [(u["entity"], u["reversed"] is True) for u in ring]
            if key not in keyed:
                keyed.append(key)
                own.append([{"entity": e, "reversed": r} for e, r in key])
            return keyed.index(key)

        listed = [
            {"region": "loops", "outer": index(r["outer"]), "holes": [index(h) for h in r["holes"]]}
            for r in regions
        ]
        return {"kind": "sketch_regions", "value": {"sketch": sketch, "regions": listed, "picks": regions}}
    trimmed = []
    for r in regions:
        outer = _segments(r["outer"], entities)
        holes = [_segments(h, entities) for h in r["holes"]]
        # A ring with a use this cannot express empties the region: the parser reads it as a boundary
        # it could not read, and the mapper refuses it rather than building part of the region.
        readable = bool(outer) and all(holes)
        trimmed.append(
            {
                "region": "trimmed",
                "outer_boundary": outer if readable else [],
                "hole_boundaries": holes if readable else [],
            }
        )
    return {"kind": "sketch_regions", "value": {"sketch": sketch, "regions": trimmed, "picks": regions}}


def _segments(ring: list[dict], entities: dict) -> list[dict]:
    """A ring as trimmed segments, or empty when one of its uses cannot be expressed."""
    segments = [_segment(u, _dict(entities.get(u["entity"])).get("geometry") or {}) for u in ring]
    return [s for s in segments if s] if all(segments) else []


# --- features -------------------------------------------------------------------------------------


def _limit(limit: object, values: _Values, normal: tuple | None = None, before: dict | None = None) -> dict:
    """One side's limit. A point is where the plane through it parallel to the sketch (`normal`) is:
    a `to_face` at that plane, which is what an extrude to a point stops at."""
    kind, value = _tagged(limit)
    if kind == "amount":
        length = values.number(value)
        name, negated = values.parameter(value)
        return {
            "kind": "blind",
            "length": abs(length) if length is not None else None,
            "parameter": name,
            "negated": negated,
            # A negative amount, whatever the binding: the side runs against its own way.
            "backward": length is not None and length < 0,
        }
    if kind == "through_all":
        return {"kind": "through_all"}
    if kind == "to_geometry":
        # The target face is named by a selection whose pick carries a surface witness: its plane is
        # what the extrude stops at (the history-state edges IR 10 gave are not in CADIR 11).
        plane = _witness_plane(_dict(value).get("target"))
        if plane is not None:
            return {"kind": "to_face", "plane": plane}
        # A curved face: its surface as the witness gives it and the body it lies on in the input
        # state, so the mapper finds it on the rebuilt body and stops at it.
        curved = _witness_face(_dict(value).get("target"), before)
        extend = {"extend": values.flag(_dict(value).get("extend")) is True}
        return {"kind": "to_face", **curved, **extend} if curved is not None else {"kind": "to_face"}
    if kind == "to_point":
        point = _vec(_dict(value).get("resolved"))
        if point is None or normal is None:
            return {"kind": "to_point"}
        return {"kind": "to_face", "plane": {"origin": list(point), "normal": list(normal)}}
    return {"kind": kind or "unknown"}


def _witness_face(selection: object, before: dict | None) -> dict | None:
    """The one face a selection resolves in the input state, as `_surface_of` reads it, and the
    body it lies on; None when it resolves to anything else or its surface is not a cylinder or a
    sphere (the surfaces `found_faces` finds without a point)."""
    how, picks = _tagged(_dict(selection).get("picks"))
    if how != "named" or len(_list(picks)) != 1 or before is None:
        return None
    resolved = [_tagged(r) for r in _list(_dict(_list(picks)[0]).get("resolved"))]
    faces = [value for kind, value in resolved if kind == "face"]
    if len(faces) != 1 or faces[0] not in before["faces"]:
        return None
    surface = _surface_of(before, faces[0])
    if surface["kind"] not in ("cylinder", "sphere") or None in surface.values():
        return None
    return {
        "surface": {k: list(v) if isinstance(v, tuple) else v for k, v in surface.items()},
        "body": _body_of_face(before, faces[0]),
    }


def _witness_plane(selection: object) -> dict | None:
    """The plane the one pick of a selection is witnessed on, or None for anything else."""
    how, picks = _tagged(_dict(selection).get("picks"))
    if how != "named" or len(_list(picks)) != 1:
        return None
    surface = _dict(_dict(_dict(_list(picks)[0]).get("witness")).get("surface"))
    origin, normal = _vec(surface.get("origin")), _vec(surface.get("normal"))
    if surface.get("kind") != "plane" or origin is None or normal is None:
        return None
    return {"origin": list(origin), "normal": list(normal)}


# How far apart two heights of a wall's edges may be, in mm, and be one level.
_LEVEL = 1e-5


def _flat_end(before: dict, after: dict, origin: tuple, normal: tuple) -> float | None:
    """How far along a sketch's normal the walls an extrude left end, all on one plane, or None.

    The walls are the faces its state has and the one before has not that run along the normal. Every
    edge of theirs lies level, on the sketch's plane or on the end's, or runs from one to the other:
    a wall cut by anything else (a round, a slanted face) gives no single end.
    """
    levels: set[int] = set()
    for face in after["faces"]:
        if face in before["faces"]:
            continue
        surface = _surface_of(after, face)
        across = surface.get("normal") if surface["kind"] == "plane" else None
        along = surface.get("axis") if surface["kind"] == "cylinder" else None
        if across is None and along is None:
            continue
        leaning = abs(sum(a * b for a, b in zip(across or along, normal, strict=True)))
        if abs(leaning - (0.0 if across is not None else 1.0)) > _LEVEL:
            continue
        for edge in _face_edges(after, face):
            points = _edge_points(after, edge, [0.0, 0.25, 0.5, 0.75, 1.0])
            if points is None:
                return None
            heights = [sum((p - o) * n for p, o, n in zip(q, origin, normal, strict=True)) for q in points]
            level = max(heights) - min(heights) <= _LEVEL
            levels |= {round(h / _LEVEL) for h in (heights[:1] if level else (heights[0], heights[-1]))}
    ends = {h for h in levels if abs(h) > 1}
    return next(iter(ends)) * _LEVEL if len(ends) == 1 and len(levels) > 1 else None


def _end_by_state(definition: dict, before: dict, after: dict, planes: dict[str, tuple]) -> None:
    """Give a one-sided extrude to a face with no plane of its own the plane its walls end on.

    cadmpeg can leave the face unread or resolve another one: read on a private design, a cylinder
    narrower than the profile itself, for an extrude whose walls all end on one flat floor.
    """
    side = _dict(_dict(definition.get("extent")).get("side")).get("termination")
    profile = definition["profile"].get("value")
    sketch = profile if isinstance(profile, str) else _dict(profile).get("sketch")
    if _dict(side).get("kind") != "to_face" or "plane" in side or sketch not in planes:
        return
    origin, normal = planes[sketch]
    height = _flat_end(before, after, origin, normal)
    if height is None:
        return
    end = [o + height * n for o, n in zip(origin, normal, strict=True)]
    definition["extent"]["side"]["termination"] = {
        "kind": "to_face",
        "plane": {"origin": end, "normal": list(normal)},
    }


def _side_by_state(definition: dict, before: dict, after: dict, planes: dict[str, tuple]) -> None:
    """Turn a cut through everything to the side the file's state shows it took.

    The direction the file states is the one its cuts take, but for one read on a private design: a sketch
    on a face, a cut stated forward, out of the body, which Fusion made backward, through it. Every
    vertex the cut left is then on the sketch's plane or behind it. Only a cut whose every new vertex is
    on the side it is not stated to run on, and one at least off the plane, is turned.
    """
    extent, profile = definition["extent"], definition["profile"].get("value")
    sketch = profile if isinstance(profile, str) else _dict(profile).get("sketch")
    side = _dict(_dict(extent.get("side")).get("termination")).get("kind")
    if definition["op"] != "cut" or extent.get("kind") != "one_sided" or side != "through_all":
        return
    if definition["start"].get("kind") != "profile_plane" or sketch not in planes:
        return
    origin, normal = planes[sketch]
    turned = definition["direction"]["kind"] == "reversed_profile_normal"
    way = -1.0 if turned else 1.0
    heights = []
    for vertex, record in after["vertices"].items():
        at = _vec(_dict(after["points"].get(record.get("point"))).get("position"))
        if vertex not in before["vertices"] and at is not None:
            heights.append(way * sum((p - o) * n for p, o, n in zip(at, origin, normal, strict=True)))
    if heights and max(heights) <= _LEVEL and min(heights) < -_LEVEL:
        definition["direction"] = {"kind": "profile_normal" if turned else "reversed_profile_normal"}


def _extrude(
    v: dict, values: _Values, entities: dict, loops: dict, before: dict, normals: dict[str, tuple]
) -> dict:
    body = _tagged(_dict(v.get("output")).get("body"))[0]
    profile = (
        _sheet_profile(v.get("profile"), entities)
        if body == "sheet"
        else _profile(v.get("profile"), entities, loops, before)
    )
    normal = normals.get(_dict(profile.get("value")).get("sketch"))
    span, sv = _tagged(v.get("span"))
    sv = _dict(sv)
    if span == "between" and _tagged(sv.get("start"))[0] == "at_origin":
        extent = {"kind": "one_sided", "side": {"termination": _limit(sv.get("end"), values, normal, before)}}
    elif span == "between":
        extent = {
            "kind": "two_sided",
            "first": {"termination": _limit(sv.get("end"), values, normal, before)},
            "second": {"termination": _limit(sv.get("start"), values, normal, before)},
        }
    elif span == "symmetric" and sv.get("measure") in ("per_side", "total"):
        # The same amount on each side of the plane: two sides that follow one parameter. Measured in
        # total the amount is both sides together, and each is half of it.
        limit = _limit({"kind": "amount", "value": sv.get("amount")}, values)
        whole = sv["measure"] == "total"
        if whole and limit["length"] is not None:
            limit["length"] /= 2
        side = {"termination": limit}
        extent = {"kind": "two_sided", "first": side, "second": dict(side), "whole_length": whole}
    else:
        extent = {
            "kind": f"{span} measured {sv.get('measure')}" if span == "symmetric" else span or "unknown"
        }
    direction, dv = _tagged(v.get("direction"))
    reversed_ = direction == "profile_normal" and values.flag(_dict(dv).get("reversed")) is True
    op = _operation(v.get("output"))
    origin, ov = _tagged(v.get("origin"))
    start: dict = {"kind": origin or "unknown"}
    if origin == "offset":
        # How far from the sketch plane the extrude starts, the way it runs (spec section 5 of CADIR
        # 11 calls it the origin of the span): a dimension, so a parameter can drive it.
        name, negated = values.parameter(ov)
        start.update(length=values.number(ov), parameter=name, negated=negated)
    boolean, bv = _tagged(_dict(v.get("output")).get("boolean"))
    targets = (_resolved(_dict(bv).get("targets"), "body") or []) if boolean == "apply" else []
    return {
        "definition": "extrude",
        "body": body or "solid",
        "profile": profile,
        "direction": {"kind": "reversed_profile_normal" if reversed_ else (direction or "unknown")},
        "extent": extent,
        "start": start,
        "op": op,
        "targets": targets,
    }


def _sheet_profile(profile: object, entities: dict[str, dict]) -> dict:
    """A surface extrude's picks as groups of curves to sweep: `sketch_curves`, or `native`.

    It picks curves (`sketch_entity`) and may pick regions too, whose rings are curves of the same
    sketch. Fusion makes one body of the curves it picks and one of each region: read on a public
    design, an extrude of four lines and the region they close declares two sheet bodies, the same
    four walls each, and a later Delete Face cuts each of them.
    """
    kind, value = _tagged(_dict(profile).get("picks"))
    picked: list[str] = []
    groups: list[list[str]] = []
    for pick in _list(value) if kind == "named" else []:
        target, ident = _tagged(_dict(pick).get("target"))
        if target == "sketch_entity" and isinstance(ident, str):
            picked.append(ident)
        elif target == "sketch_region":
            ring = _dict(_dict(ident).get("region"))
            uses = [*_list(ring.get("outer")), *(u for h in _list(ring.get("holes")) for u in _list(h))]
            groups.append([e for u in uses if isinstance(e := _dict(u).get("entity"), str)])
        else:
            return {"kind": "native", "value": {"picks": []}}
    groups = [g for g in (picked, *groups) if g]
    sketches = {_dict(entities.get(c)).get("sketch") for g in groups for c in g}
    if not groups or len(sketches) != 1 or not isinstance(next(iter(sketches)), str):
        return {"kind": "native", "value": {"picks": []}}
    return {"kind": "sketch_curves", "value": {"sketch": next(iter(sketches)), "groups": groups}}


def _seeds(selection: object) -> tuple[str, list[dict]]:
    """The picks of an edge selection and how they pick: `explicit` edges, a `rule`, or `named`."""
    kind, value = _tagged(_dict(selection).get("picks"))
    if kind == "named":
        return "explicit", _list(value)
    if kind == "rule":
        terms = _list(_dict(value).get("terms"))
        if len(terms) == 1 and _tagged(_dict(terms[0]).get("rule"))[0] == "explicit":
            return "explicit", _list(_dict(terms[0]).get("seeds"))
        rule, of = _tagged(_dict(terms[0]).get("rule")) if len(terms) == 1 else (None, None)
        if rule == "of" and _tagged(of)[0] == "edge" and not _list(_dict(value).get("excluded")):
            # every edge of the seeds, which are faces: Fusion's pick of a face for a fillet
            return "edges_of", _list(_dict(terms[0]).get("seeds"))
        return "rule", []
    return kind or "unknown", []


def _edges(fid: str, selection: object, topologies: dict[str, dict], before: dict) -> dict:
    """An edge set as the IR 10 historical group, with a point inside each edge the file gives one for.

    CADIR 11 names each edge of an explicit set with a witness that carries a point on it, beside the
    edge it resolved to in the input state. That point is what IR 10's `edge_geometry` gave and what
    `solid.fillet` takes. An edge the file could not resolve still counts, and has no point.
    """
    how, seeds = _seeds(selection)
    if how == "edges_of":
        return _edges_of_faces(fid, seeds, topologies, before)
    if how != "explicit" or not seeds:
        return {"kind": how}
    state = f"{fid}#input"
    entry = topologies.setdefault(state, {"id": state, "input_of": fid, "edge_geometry": []})
    entry.setdefault("edge_geometry", [])
    owners = _edge_owners(before)
    names = []
    for i, seed in enumerate(seeds):
        seed = _dict(seed)
        pieces = _pieces(seed, before)
        if pieces:
            # One edge of the pick, split in the input state: every piece is rounded (read on a
            # private design, the state after the chamfer has a face for each piece).
            for edge, point in pieces:
                names.append(edge)
                entry["edge_geometry"].append(
                    {"edge": edge, "interior": point, "faces": [], "body": owners.get(edge)}
                )
            continue
        resolved = [r for r in _list(seed.get("resolved")) if _tagged(r)[0] == "edge"]
        name = _tagged(resolved[0])[1] if len(resolved) == 1 else f"{fid}#edge{i}"
        names.append(name)
        point = _dict(seed.get("witness")).get("point")
        if len(resolved) == 1 and isinstance(point, dict):
            entry["edge_geometry"].append(
                {"edge": name, "interior": point, "faces": [], "body": owners.get(name)}
            )
    return {"kind": "historical", "value": {"state": state, "edges": names}}


def _pieces(seed: dict, before: dict) -> list[tuple[str, dict]]:
    """The pieces of an edge a seed names that the input state holds split, with a point in each.

    cadmpeg leaves such a seed unresolved for `multiple_candidates` and lists the candidates. Empty
    unless every candidate is an edge of the state with a point to read.
    """
    resolution = _dict(seed.get("resolution"))
    if resolution.get("reason") != "multiple_candidates":
        return []
    edges = [_tagged(c)[1] for c in _list(resolution.get("candidates")) if _tagged(c)[0] == "edge"]
    points = [_edge_interior(before, e) if e in (before.get("edges") or {}) else None for e in edges]
    if not edges or not all(points):
        return []
    return list(zip(edges, points))


def _edges_of_faces(fid: str, seeds: list, topologies: dict[str, dict], before: dict) -> dict:
    """Every edge that bounds the seed faces in the feature's input state, with a point inside each.

    The rule names faces, and their loops in the input state give the edges, as for a shell's removed
    face. A face the state does not hold, or an edge whose point cannot be read, leaves the set to
    the measured path: a partial set would round fewer edges than Fusion did.
    """
    held = before.get("faces") or {}
    faces = [
        _tagged(r)[1] for seed in seeds for r in _list(_dict(seed).get("resolved")) if _tagged(r)[0] == "face"
    ]
    if not faces or len(faces) != len(seeds) or any(f not in held for f in faces):
        return {"kind": "rule"}
    edges = list(dict.fromkeys(e for f in faces for e in _face_edges(before, f)))
    points = [_edge_interior(before, e) for e in edges]
    if not edges or not all(points):
        return {"kind": "rule"}
    state = f"{fid}#input"
    entry = topologies.setdefault(state, {"id": state, "input_of": fid, "edge_geometry": []})
    entry.setdefault("edge_geometry", [])
    owners = _edge_owners(before)
    for edge, point in zip(edges, points):
        entry["edge_geometry"].append(
            {"edge": edge, "interior": point, "faces": [], "body": owners.get(edge)}
        )
    return {"kind": "historical", "value": {"state": state, "edges": edges}}


def _fillet(fid: str, v: dict, values: _Values, topologies: dict, before: dict) -> dict:
    groups = []
    for s in _list(v.get("sets")):
        s = _dict(s)
        size, sizev = _tagged(_dict(s.get("section")).get("size"))
        # A round is sized by its radius or by its chord, the width across it.
        stated = values.number(sizev) if size in ("radius", "chord") else None
        kind = "constant" if size == "radius" else size
        group = {"edges": _edges(fid, s.get("edges"), topologies, before)}
        group["radius"] = {"kind": kind or "unknown", **({} if stated is None else {"radius": stated})}
        group["parameter"] = values.parameter(sizev)[0]
        groups.append(group)
    return {"definition": "fillet", "groups": groups}


def _chamfer(fid: str, v: dict, values: _Values, topologies: dict, before: dict) -> dict:
    groups = []
    for s in _list(v.get("sets")):
        s = _dict(s)
        size, sizev = _tagged(s.get("size"))
        if size == "distance":
            spec = {"kind": "distance", "distance": values.number(sizev)}
        elif size == "distance_angle":
            spec = {
                "kind": "distance_angle",
                "distance": values.number(_dict(sizev).get("distance")),
                "angle": values.number(_dict(sizev).get("angle")),
            }
        elif size == "distances":
            # Two distances, which IR 10's `two_distances` was not (its second was an angle): kept
            # under their own name, each with the parameter driving it, and `flip`, which says which
            # face takes the first.
            first, second = _dict(sizev).get("first"), _dict(sizev).get("second")
            spec = {
                "kind": "distances",
                "first": values.number(first),
                "second": values.number(second),
                "first_parameter": values.parameter(first)[0],
                "second_parameter": values.parameter(second)[0],
                "flip": values.flag(s.get("flip")) is True,
            }
        else:
            spec = {"kind": size or "unknown"}
        groups.append({"edges": _edges(fid, s.get("edges"), topologies, before), "spec": spec})
    return {"definition": "chamfer", "groups": groups}


def _datum(v: dict) -> dict:
    element, ev = _tagged(v.get("element"))
    resolved = _dict(_dict(ev).get("resolved"))
    if element == "plane":
        frame = {
            "origin": resolved.get("origin"),
            "normal": resolved.get("normal"),
            "u_axis": resolved.get("x_axis"),
        }
        return {"definition": "datum_plane", "frame": frame if resolved else None}
    if element == "axis":
        return {
            "definition": "datum_axis",
            "origin": resolved.get("origin"),
            "direction": resolved.get("direction"),
        }
    return {"definition": f"datum_{element or 'unknown'}"}


def _pattern(v: dict, values: _Values, before: dict) -> dict:
    seeds = _dict(v.get("seeds"))
    layout, lv = _tagged(v.get("layout"))
    # A body seed names its bodies by a selection of its own, `bodies`.
    bodies = _resolved(seeds.get("bodies"), "body") or []
    # The layout resolves its own geometry where its construction states the resolved value.
    resolved = any(isinstance(part, dict) and part.get("resolved") for part in _dict(lv).values())
    # A feature seed names the features it repeats by their results.
    how, picks = _tagged(_dict(seeds.get("features")).get("picks"))
    copied = [
        _tagged(_dict(p).get("target"))[1]
        for p in (_list(picks) if how == "named" else [])
        if _tagged(_dict(p).get("target"))[0] == "feature_result"
    ]
    seed = {
        "kind": seeds.get("kind") or "unknown",
        "value": {"value": {"bodies": bodies, "features": [f for f in copied if isinstance(f, str)]}},
    }
    return {
        "definition": "pattern",
        "seeds": [seed],
        "pattern": {
            "form": layout or "unknown",
            "kind": "resolved" if resolved else "unresolved",
            **_mirror_plane(layout, lv),
            **_circular(layout, lv, values),
            "join": seeds.get("join") is True,
        },
        "faces": _seed_faces(seeds, before) if seeds.get("kind") == "faces" else {},
    }


def _surface_key(state: dict, face: str) -> tuple | None:
    """A face's surface as a comparable key, the same across states: a plane by its normal and offset,
    a cylinder by its axis line and radius, a sphere by its centre and radius; None for any other."""
    surface = _surface_of(state, face)
    kind = surface["kind"]

    def r(x: float) -> float:
        return round(x, 4) + 0.0

    if kind == "plane" and surface.get("origin") and surface.get("normal"):
        n = surface["normal"]
        sign = -1.0 if next(c for c in n if abs(c) > 1e-9) < 0 else 1.0
        n = tuple(sign * c for c in n)
        return (
            kind,
            tuple(r(c) for c in n),
            r(sum(a * b for a, b in zip(n, surface["origin"], strict=True))),
        )
    if kind == "cylinder" and surface.get("origin") and surface.get("axis") and surface.get("radius"):
        a = surface["axis"]
        sign = -1.0 if next(c for c in a if abs(c) > 1e-9) < 0 else 1.0
        a = tuple(sign * c for c in a)
        o = surface["origin"]
        along = sum(x * y for x, y in zip(o, a, strict=True))
        foot = tuple(x - along * y for x, y in zip(o, a, strict=True))
        return (kind, tuple(r(c) for c in a), tuple(r(c) for c in foot), r(surface["radius"]))
    if kind == "sphere" and surface.get("center") and surface.get("radius"):
        return (kind, tuple(r(c) for c in surface["center"]), r(surface["radius"]))
    return None


def _added_surfaces(before: dict, after: dict) -> dict:
    """Each surface a state has that the one before it has not, once, and the body its face is on.

    Only the surfaces two states can be compared by (`_surface_key`): a cone or a freeform is left out.
    """
    held = {_surface_key(before, f) for f in before["faces"]}
    added: dict[tuple, str] = {}
    for face in after["faces"]:
        key = _surface_key(after, face)
        if key is not None and key not in held:
            added.setdefault(key, face)
    return {
        "surfaces": [_surface_of(after, f) for f in added.values()],
        "bodies": [_body_of_face(after, f) for f in added.values()],
    }


def _faces_of(state: dict) -> dict[str, set[str]]:
    """The ids of each body's faces."""
    faces: dict[str, set[str]] = {}
    for face in state["faces"]:
        faces.setdefault(_body_of_face(state, face), set()).add(face)
    return faces


def _held_surfaces(state: dict) -> dict:
    """Each surface of a state that can be compared (`_surface_key`), once per body, and that body."""
    held: dict[tuple, str] = {}
    for face in state["faces"]:
        key = _surface_key(state, face)
        if key is not None:
            held.setdefault((key, _body_of_face(state, face)), face)
    return {
        "surfaces": [_surface_of(state, f) for f in held.values()],
        "bodies": [body for _, body in held],
    }


def _face_maker(seed: dict, before: dict, history: list[tuple[str, dict, dict]]) -> str | None:
    """The earlier feature that made exactly the seed faces' surfaces and nothing else, or None.

    A pattern of faces the engine refuses (a hole through a curved wall) is the pattern of the feature
    that cut them, when that feature's only new surfaces are those faces': the surfaces its state after
    holds that its state before does not. Read on a private design: the cut that made a hole of r 1.75
    added that one cylinder, and the pattern copies that one face.
    """
    keys = [_surface_key(before, f) for f in seed.get("faces") or [] if f in before["faces"]]
    if not keys or None in keys:
        return None
    wanted = set(keys)
    for ident, ahead, after in reversed(history):
        new = {_surface_key(after, f) for f in after["faces"]} - {
            _surface_key(ahead, f) for f in ahead["faces"]
        }
        if wanted & new:
            return ident if new == wanted else None
    return None


def _seed_faces(seeds: dict, before: dict) -> dict:
    """A face seed, read as an offset's faces are: each face's surface in the input state and body."""
    faces = _resolved(seeds, "face") or []
    held = [f for f in faces if f in before["faces"]]
    every = len(held) == len(faces)
    return {
        "faces": faces,
        "surfaces": [_surface_of(before, f) for f in held] if every else [],
        "bodies": [_body_of_face(before, f) for f in held] if every else [],
    }


def _circular(layout: object, value: object, values: _Values) -> dict:
    """A circular layout's resolved axis, count and angle (radians), with the parameters they name."""
    if layout != "circular":
        return {}
    axis = _dict(_dict(_dict(value).get("axis")).get("resolved"))
    angular = _dict(_dict(value).get("angular"))
    spacing, sv = _tagged(angular.get("spacing"))
    sv = _dict(sv) if spacing == "span" else {}
    origin, direction = _vec(axis.get("origin")), _vec(axis.get("direction"))
    return {
        "axis": {"origin": list(origin), "direction": list(direction)} if origin and direction else None,
        "count": values.number(sv.get("count")),
        "count_param": values.parameter(sv.get("count"))[0],
        "angle": values.number(sv.get("span")),
        "angle_param": values.parameter(sv.get("span"))[0],
        # On which sides of the seed the copies stand; None where cadmpeg did not read it.
        "sides": _tagged(angular.get("sides"))[0],
    }


def _mirror_plane(layout: object, value: object) -> dict:
    """A mirror's resolved plane as a point and a normal, or nothing for any other layout."""
    plane = _dict(_dict(_dict(value).get("plane")).get("resolved"))
    origin, normal = _vec(plane.get("origin")), _vec(plane.get("normal"))
    if layout != "mirror" or origin is None or normal is None:
        return {}
    return {"origin": list(origin), "normal": list(normal)}


def _stored(v: dict, meshes: dict[str, dict]) -> dict:
    origin, _ = _tagged(v.get("origin"))
    bodies = [b for b in _list(v.get("bodies")) if isinstance(b, str)]
    if origin == "base" and bodies:
        return {"definition": "base_feature", "bodies": {"kind": "resolved", "value": {"bodies": bodies}}}
    # A mesh base feature contributes tessellations and no body: the mesh is what it holds.
    held = [meshes.get(t) for t in _list(v.get("tessellations"))]
    if origin == "base" and held and all(held):
        return {"definition": "mesh_base_feature", "meshes": held}
    return {"definition": "native", "kind": f"stored:{origin or 'unknown'}"}


def _only_sketches(scope: object) -> int | None:
    """How many sketches a base feature holds where Fusion's own record of it lists no body, else None.

    cadmpeg types a base feature with no body and no mesh the same whether it is empty of them or
    their data was not read. The scope record it is decoded from tells the two apart: it lists the
    feature's bodies and results, and the sketches drawn in it. All the body lists empty and a sketch
    there is a base feature that never held a body.
    """
    held = _dict(_dict(scope).get("base_feature_construction"))
    sketches = _list(_dict(scope).get("result_sketches"))
    lists = ("body_reference_records", "body_entity_suffixes", "result_records")
    if not sketches or any(held.get(name) != [] for name in lists):
        return None
    return len(sketches)


# The records a lump's topology leans on, wherever they sit: gathered by what refers to them.
_CARRIERS = ("edges", "vertices", "points", "surfaces", "curves", "pcurves")
_PROCEDURES = {"procedural_surfaces": "surface", "procedural_curves": "curve"}


def _strings(value: object) -> list[str]:
    """Every string a record holds, at any depth: among them, the ids it refers to."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [s for v in value for s in _strings(v)] if isinstance(value, list) else []


def _lump_document(doc: dict, state: dict, region: str) -> dict:
    """A CADIR 11 document holding one lump of a state and nothing else, for cadmpeg to write or measure."""
    kept: dict[str, dict[str, dict]] = {arena: {} for arena in _ARENAS.values()}
    kept["regions"][region] = state["regions"][region]
    body = state["regions"][region]["body"]
    kept["bodies"][body] = state["bodies"][body]
    for arena, parent, above in (
        ("shells", "region", "regions"),
        ("faces", "shell", "shells"),
        ("loops", "face", "faces"),
        ("coedges", "owner_loop", "loops"),
    ):
        kept[arena] = {i: r for i, r in state[arena].items() if r.get(parent) in kept[above]}
    procedures = {
        r[carrier]: (arena, i)
        for arena, carrier in _PROCEDURES.items()
        for i, r in state[arena].items()
        if isinstance(r.get(carrier), str)
    }
    pending = [r for arena in ("faces", "loops", "coedges") for r in kept[arena].values()]
    while pending:
        for ident in _strings(pending.pop()):
            found = [(arena, ident) for arena in _CARRIERS if ident in state[arena]]
            if found and ident in procedures:
                found.append(procedures[ident])
            for arena, i in found:
                if i not in kept[arena]:
                    kept[arena][i] = state[arena][i]
                    pending.append(state[arena][i])
    root = next((d for d in _list(_dict(doc.get("model")).get("product_definitions")) if _dict(d)), {})
    empty = {k: {a: [] for a in _dict(doc.get(k))} for k in ("geometry", "model", "design")}
    return {
        **doc,
        "geometry": {**empty["geometry"], **{a: list(r.values()) for a, r in kept.items()}},
        "model": {
            **empty["model"],
            "product_definitions": [{**root, "bodies": [body], "occurrences": [], "instance_bodies": []}],
        },
        "design": empty["design"],
        "native": {},
    }


def _frozen(doc: dict, bodies: list[str], state: dict, later: list[dict]) -> list[dict]:
    """The lumps of a base feature's bodies in the state right after it, each with its own document.

    A Fusion body can hold several separate lumps, and the first feature that changes it lets them go
    as bodies of their own. The kernel keeps a face's id for as long as the face lives, so the body a
    lump ends up as is the one its faces lie on in the first later state where they left.
    """
    faces: dict[str, list[str]] = {}
    for face, record in state["faces"].items():
        faces.setdefault(_dict(state["shells"].get(record.get("shell"))).get("region"), []).append(face)
    pieces = []
    for region, record in state["regions"].items():
        body = record.get("body")
        if body not in bodies or region not in faces:
            continue
        goes_by, standing = body, state["bodies"]
        for after in later:
            owners = {_body_of_face(after, f) for f in faces[region] if f in after["faces"]}
            if owners != {body}:
                # Only a body that starts there: one already standing took the lump in, as a join does.
                left = owners - {body, None} - set(standing)
                goes_by = left.pop() if len(owners) == len(left) == 1 else body
                break
            standing = after["bodies"]
        pieces.append(
            {
                "of": body,
                "body": goes_by,
                "faces": len(faces[region]),
                "document": _lump_document(doc, state, region),
            }
        )
    return pieces


def _root_meshes(model: dict, root: object) -> dict[str, dict]:
    """The tessellations the root definition holds, by id, as vertices and triangles in millimetres.

    Only the root's: a mesh of another definition sits wherever that component is placed, which this
    does not read. A mesh with a triangle naming a vertex it does not list is left out.
    """
    out = {}
    for t in _list(model.get("tessellations")):
        t = _dict(t)
        if _dict(t.get("of")).get("definition") != root or not isinstance(t.get("id"), str):
            continue
        mesh = _dict(t.get("mesh"))
        vertices = [_vec(p) for p in _list(mesh.get("vertices"))]
        # A plain list gives each triangle as its three corners; a shaded one, as a record holding them.
        triangles = [
            tri if isinstance(tri, list) else _list(_dict(tri).get("corners"))
            for tri in _list(mesh.get("triangles"))
        ]
        if not vertices or not triangles or not all(vertices):
            continue
        if any(
            len(c) != 3 or not all(isinstance(i, int) and 0 <= i < len(vertices) for i in c)
            for c in triangles
        ):
            continue
        out[t["id"]] = {"vertices": vertices, "triangles": triangles}
    return out


def _resolved(selection: object, kind: str) -> list[str] | None:
    """The ids of `kind` a selection resolved to, or None where a pick did not resolve to one.

    Named picks are the set. A rule selection lists the set it resolved to once its rules have
    propagated and its exclusions are taken out, which is what is read; one that lists none is None.
    """
    how, picks = _tagged(_dict(selection).get("picks"))
    if how == "rule" and isinstance(_dict(picks).get("resolved"), list):
        picks = _dict(picks)["resolved"]
    elif how != "named":
        return None
    out = []
    for pick in _list(picks):
        found = [r for r in _list(_dict(pick).get("resolved")) if _tagged(r)[0] == kind]
        if len(found) != 1 or not isinstance(_tagged(found[0])[1], str):
            return None
        out.append(_tagged(found[0])[1])
    return out


def _operation(output: object) -> str:
    """The boolean an output applies, in IR 10's words: `new_body` or the op (`join`, `cut`, ...)."""
    boolean, bv = _tagged(_dict(output).get("boolean"))
    if boolean == "new_body":
        return "new_body"
    op = _tagged(_dict(bv).get("op"))[0] if boolean == "apply" else None
    return op or "unknown"


def _loft(v: dict, values: _Values, entities: dict, loops: dict, before: dict) -> dict:
    """A loft as IR 10 gave it: each section the sketch its picked region lies in, the picks beside it.

    A section is a profile of sketch regions (CADIR 11 spec section 6.3); one whose picks are not the
    regions of a single sketch keeps the kind `_profile` gave it, which no mapper takes as a section.
    CADIR 11 has no ruled or linearize switch on a loft, so both read false.
    """
    sections = []
    for section in _list(v.get("sections")):
        form = _dict(_dict(section).get("form"))
        profile = (
            _profile(form, entities, loops, before)
            if form.get("kind") == "profile"
            else {"kind": form.get("kind")}
        )
        kind, pv = profile.get("kind") or "unknown", _dict(profile.get("value"))
        if kind == "sketch_regions":
            sections.append({"kind": "sketch", "value": pv.get("sketch"), "picks": pv.get("picks")})
        else:
            sections.append({"kind": kind, "value": ""})
    guides, cross = _list(v.get("guides")), _list(v.get("cross"))
    shape = _dict(v.get("shape"))
    body, _ = _tagged(_dict(v.get("output")).get("body"))
    return {
        "definition": "loft",
        "sections": sections,
        "guidance": {"kind": "guides", "path": guides}
        if guides
        else {"kind": "cross", "path": cross}
        if cross
        else {"kind": "none"},
        "op": _operation(v.get("output")),
        "closed": values.flag(shape.get("closed")) is True,
        "solid": body == "solid",
    }


def _revolve(v: dict, values: _Values, entities: dict, loops: dict, before: dict) -> dict:
    """A revolve in IR 10's `construction` form: profile, axis, extent and solid, the operation beside them."""
    span, sv = _tagged(v.get("span"))
    sv = _dict(sv)
    extent: dict = {"kind": span or "unknown"}
    if span == "between" and _tagged(sv.get("start"))[0] == "at_origin":
        end, ev = _tagged(sv.get("end"))
        # A through-all span of a revolve is a full turn (spec section 6.3, Spans and limits).
        angle = 2 * math.pi if end == "through_all" else values.number(ev) if end == "amount" else None
        termination = {"kind": "angle", "angle": angle} if angle is not None else {"kind": end or "unknown"}
        extent = {"kind": "one_sided", "termination": termination}
    resolved = _dict(_dict(v.get("axis")).get("resolved"))
    op = _operation(v.get("output"))
    body, _ = _tagged(_dict(v.get("output")).get("body"))
    profile = _profile(v.get("profile"), entities, loops, before)
    return {
        "definition": "revolve",
        "construction": {
            "state": "resolved" if resolved else "unresolved",
            "profile": profile,
            "axis": {"origin": resolved.get("origin"), "direction": resolved.get("direction")},
            "extent": extent,
            "solid": body == "solid",
        },
        "op": op,
    }


def _combine(v: dict) -> dict:
    targets = _resolved(v.get("target"), "body")
    # Each tool as the body it resolved to, or None where cadmpeg left the pick native.
    tools = [
        next((_tagged(r)[1] for r in _list(_dict(p).get("resolved")) if _tagged(r)[0] == "body"), None)
        for p in _list(_tagged(_dict(v.get("tools")).get("picks"))[1])
    ]
    target = (
        {"kind": "resolved_set", "value": {"members": [{"body": b} for b in targets]}}
        if targets
        else {"kind": "native", "value": {}}
    )
    return {
        "definition": "combine",
        "op": _tagged(v.get("op"))[0],
        "operands": {"target": target, "tools": {"value": tools}},
        "keep_tools": v.get("tools_after") == "kept",
    }


def _thickness(thickness: object, values: _Values) -> tuple[float | None, bool]:
    """A shell's wall and whether it lies outside the material, where the file states one side only."""
    kind, tv = _tagged(thickness)
    tv = _dict(tv)
    if kind == "one_side":
        side, _ = _tagged(tv.get("side"))
        return values.number(tv.get("value")), side == "outside"
    if kind == "offsets":
        outside, inside = values.number(tv.get("outside")) or 0.0, values.number(tv.get("inside")) or 0.0
        if (outside == 0.0) != (inside == 0.0):
            return (inside or outside), outside != 0.0
    return None, False


def _vec(value: object) -> tuple[float, float, float] | None:
    v = _dict(value)
    x, y, z = (_number(v.get(k)) for k in "xyz")
    return (x, y, z) if x is not None and y is not None and z is not None else None


def _edge_interior(state: dict, edge_id: object) -> dict | None:
    """A point inside a B-rep edge: its carrier curve at the middle of the edge's parameter range."""
    points = _edge_points(state, edge_id, [0.5])
    return dict(zip("xyz", points[0])) if points else None


def _edge_points(state: dict, edge_id: object, steps: list[float]) -> list[tuple] | None:
    """Points of a B-rep edge at these fractions of its parameter range, or None.

    A line at `origin + t * direction`, a circle at angle t from its reference direction about its
    axis (CADIR 11 spec section 4.2), an ellipse at `center + major cos t r + minor sin t s` with r
    its major direction and s = axis x r (the same section), a NURBS at its own parameter t
    (`nurbs_at`): a closed one
    cadmpeg flags `periodic` comes clamped all the same (read on a public design's shell edge: 155
    poles, the first and last equal, 161 knots), and one whose knots do not fit its poles gives none.
    Any other curve gives none: its parameter is not read here.
    """
    carrier = _dict(_dict(state["edges"].get(edge_id)).get("carrier"))
    bounds = _list(carrier.get("param_range"))
    kind, curve = _tagged(
        _dict(_dict(state["curves"].get(carrier.get("curve"))).get("geometry")).get("value")
    )
    if len(bounds) != 2 or any(_number(b) is None for b in bounds):
        return None
    ts = [bounds[0] + s * (bounds[1] - bounds[0]) for s in steps]
    curve = _dict(curve)
    if kind == "line":
        origin, direction = _vec(curve.get("origin")), _vec(curve.get("direction"))
        if origin is None or direction is None:
            return None
        return [tuple(o + t * d for o, d in zip(origin, direction)) for t in ts]
    elif kind == "circle":
        center, axis, ref = (
            _vec(curve.get("center")),
            _vec(curve.get("axis")),
            _vec(curve.get("ref_direction")),
        )
        radius = _number(curve.get("radius"))
        if center is None or axis is None or ref is None or radius is None:
            return None
        side = _cross3(axis, ref)
        return [
            tuple(c + radius * (math.cos(t) * r + math.sin(t) * s) for c, r, s in zip(center, ref, side))
            for t in ts
        ]
    elif kind == "ellipse":
        center, axis, ref = (
            _vec(curve.get("center")),
            _vec(curve.get("axis")),
            _vec(curve.get("major_direction")),
        )
        major, minor = _number(curve.get("major_radius")), _number(curve.get("minor_radius"))
        if center is None or axis is None or ref is None or major is None or minor is None:
            return None
        side = _cross3(axis, ref)
        return [
            tuple(c + major * math.cos(t) * r + minor * math.sin(t) * s for c, r, s in zip(center, ref, side))
            for t in ts
        ]
    elif kind == "nurbs":
        return _nurbs_points(curve, ts)
    return None


def _nurbs_points(curve: dict, ts: list[float]) -> list[tuple] | None:
    """A B-rep NURBS curve at these parameters: polynomial poles are bare points, rational ones
    `{point, weight}`."""
    poles_kind, _ = _tagged(curve.get("poles"))
    points = _list(_dict(curve.get("poles")).get("points"))
    rational = poles_kind == "rational"
    poles = [_vec(_dict(p).get("point") if rational else p) for p in points]
    weights = [_number(_dict(p).get("weight")) if rational else 1.0 for p in points]
    knots = [_number(k) for k in _list(curve.get("knots"))]
    degree = curve.get("degree")
    if (
        not isinstance(degree, int)
        or any(p is None for p in poles)
        or any(v is None for v in (*weights, *knots))
    ):
        return None
    try:
        return nurbs_at(degree, knots, poles, weights, ts)
    except UnsupportedGeometry:
        return None


# How many points a curved edge is drawn with when a face's boundary is turned into a polygon.
_EDGE_SAMPLES = 8
# How far apart a witness plane and a face's plane may sit and still be the same plane, in mm.
_PLANE_DUST = 1e-6


def _plane_of(state: dict, face: str) -> tuple[tuple, tuple, tuple] | None:
    """A planar face's plane: a point on it, its outward normal and the surface's u axis, or None."""
    record = _dict(state["faces"].get(face))
    kind, plane = _tagged(
        _dict(_dict(state["surfaces"].get(record.get("surface"))).get("geometry")).get("value")
    )
    plane = _dict(plane)
    origin, normal, u_axis = _vec(plane.get("origin")), _vec(plane.get("normal")), _vec(plane.get("u_axis"))
    if kind != "plane" or origin is None or normal is None or u_axis is None:
        return None
    if record.get("sense") == "reversed":
        normal = tuple(-c for c in normal)
    return origin, normal, u_axis


def _face_profile(state: dict, face: str) -> dict | None:
    """A planar face as an extrude profile: a point inside it, its outward normal, its loops and its body.

    The point is found the way a sketch region's is: each loop of the face drawn as a polygon in the
    face's plane (its edges in the order its coedges run them), and `interior_point` asked for a point
    inside the largest and outside the others. None for a face this cannot draw.
    """
    plane = _plane_of(state, face) if face in state["faces"] else None
    if plane is None:
        return None
    origin, normal, u_axis = plane
    v_axis = _cross3(normal, u_axis)

    def flat(q) -> tuple[float, float]:
        return (
            sum((p - o) * u for p, o, u in zip(q, origin, u_axis)),
            sum((p - o) * v for p, o, v in zip(q, origin, v_axis)),
        )

    rings = []
    # How far the chords stray from the curves they stand for: each edge is also read halfway
    # between its samples, and the point is kept twice that far from every chord.
    stray = 0.0
    for loop in _list(_dict(_dict(state["faces"][face]).get("loops")).get("loops")):
        ring = []
        for c in _list(_dict(_dict(state["loops"].get(loop)).get("boundary")).get("coedges")):
            coedge = _dict(state["coedges"].get(c))
            steps = [i / (2 * _EDGE_SAMPLES) for i in range(2 * _EDGE_SAMPLES + 1)]
            if coedge.get("sense") == "reversed":
                steps = [1 - s for s in steps]
            points = _edge_points(state, coedge.get("edge"), steps)
            if points is None:
                return None
            drawn = [flat(q) for q in points]
            for a, mid, b in zip(drawn[0::2], drawn[1::2], drawn[2::2]):
                stray = max(stray, segment_distance(mid, a, b))
            ring += drawn[0:-1:2]
        if len(ring) < 3:
            return None
        rings.append(ring)
    if not rings:
        return None
    rings.sort(key=polygon_area, reverse=True)
    inside = interior_point(rings[0], [], excluded=rings[1:], clearance=2 * stray)
    if inside is None:
        return None

    def lifted(q) -> list[float]:
        return [o + q[0] * u + q[1] * v for o, u, v in zip(origin, u_axis, v_axis)]

    return {
        "face": face,
        "point": lifted(inside),
        "normal": list(normal),
        "body": _body_of_face(state, face),
        "rings": [[lifted(q) for q in ring] for ring in rings],
    }


def _witnessed_face(state: dict, witness: object) -> str | None:
    """The one face of the state lying in the plane a pick's witness gives, or None."""
    surface = _dict(_dict(witness).get("surface"))
    origin, normal = _vec(surface.get("origin")), _vec(surface.get("normal"))
    if surface.get("kind") != "plane" or origin is None or normal is None:
        return None
    found = []
    for face in state["faces"]:
        plane = _plane_of(state, face)
        if plane is None:
            continue
        o, n, _ = plane
        if abs(abs(sum(a * b for a, b in zip(n, normal))) - 1.0) > _PLANE_DUST:
            continue
        if abs(sum((a - b) * c for a, b, c in zip(origin, o, n))) <= _PLANE_DUST:
            found.append(face)
    return found[0] if len(found) == 1 else None


def _cross3(a, b) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _edge_owners(state: dict) -> dict[str, str]:
    """The body each edge of a state lies on, through the coedges that use it and their faces."""
    owners: dict[str, str] = {}
    for coedge in _dict(state.get("coedges")).values():
        edge, loop = _dict(coedge).get("edge"), _dict(coedge).get("owner_loop")
        face = _dict(_dict(state.get("loops")).get(loop)).get("face")
        body = _body_of_face(state, face) if isinstance(face, str) else None
        if isinstance(edge, str) and body is not None:
            owners.setdefault(edge, body)
    return owners


def _face_edges(state: dict, face: str) -> list[str]:
    loops = _dict(_dict(state["faces"].get(face)).get("loops")).get("loops")
    coedges = [
        c
        for loop in _list(loops)
        for c in _list(_dict(_dict(state["loops"].get(loop)).get("boundary")).get("coedges"))
    ]
    return [_dict(state["coedges"].get(c)).get("edge") for c in coedges]


def _shell(fid: str, v: dict, values: _Values, topologies: dict, before: dict) -> dict:
    """A shell with its removed faces named in its input state, and the edges that bound them there.

    The mapper finds the face by the plane its bounding edges share, which IR 10 gave as
    `edge_geometry`; CADIR 11 names the face, and its loops in the input state give the edges. A face
    with an edge whose point cannot be read gets none, as IR 10 gave none without geometry for all.
    """
    thickness, outward = _thickness(v.get("thickness"), values)
    faces = _resolved(v.get("removed"), "face")
    if faces is None:
        # A removed face the file does not resolve is not the same as no face removed at all.
        return {
            "definition": "shell",
            "thickness": thickness,
            "outward": outward,
            "removed_faces": {"kind": "native"},
        }
    state = f"{fid}#input"
    entry = topologies.setdefault(state, {"id": state, "input_of": fid, "edge_geometry": []})
    entry.setdefault("edge_geometry", [])
    for face in faces:
        edges = _face_edges(before, face) if face in before["faces"] else []
        points = [_edge_interior(before, e) for e in edges]
        if edges and all(points):
            for edge, point in zip(edges, points):
                entry["edge_geometry"].append({"edge": edge, "interior": point, "faces": [face]})
    # A point inside each removed face names it whatever plane it lies in and however many faces
    # share that plane, which the plane of its edges does not; only when every face has one.
    profiles = [_face_profile(before, face) for face in faces]
    inside = [p["point"] for p in profiles if p is not None]
    return {
        "definition": "shell",
        "thickness": thickness,
        "outward": outward,
        "removed_faces": {"kind": "historical", "value": {"state": state, "faces": faces}},
        "face_points": inside if faces and len(inside) == len(faces) else [],
    }


def _offset(v: dict, values: _Values, before: dict) -> dict:
    sets = _list(v.get("sets"))
    result, _ = _tagged(v.get("result"))
    if result != "move" or len(sets) != 1:
        return {"definition": "native", "kind": f"offset:{result or 'unknown'}"}
    faces = _dict(_dict(sets[0]).get("faces"))
    distance = _dict(sets[0]).get("distance")
    moved = _resolved(faces, "face") or []
    held = [f for f in moved if f in before["faces"]]
    return {
        "definition": "move_face",
        "motion": {
            "kind": "offset",
            "distance": values.number(distance),
            "parameter": values.parameter(distance)[0],
        },
        "faces": {
            "kind": _tagged(faces.get("picks"))[0] or "unknown",
            "faces": moved,
            # Each face as the surface it lies on in the input state, and its body: what the mapper
            # finds the face of the rebuilt body by. Empty unless the state holds every one.
            "surfaces": [_surface_of(before, f) for f in held] if len(held) == len(moved) else [],
            "bodies": [_body_of_face(before, f) for f in held] if len(held) == len(moved) else [],
        },
    }


def _delete_faces(v: dict, before: dict) -> dict:
    """A Delete Face as a motion of kind `delete`: its faces read as an offset's are, and `heal`."""
    deleted = _resolved(v.get("faces"), "face") or []
    held = [f for f in deleted if f in before["faces"]]
    return {
        "definition": "delete_faces",
        "motion": {"kind": "delete"},
        "faces": {
            "kind": _tagged(_dict(v.get("faces")).get("picks"))[0] or "unknown",
            "faces": deleted,
            "surfaces": [_surface_of(before, f) for f in held] if len(held) == len(deleted) else [],
            "bodies": [_body_of_face(before, f) for f in held] if len(held) == len(deleted) else [],
        },
        "heal": _tagged(v.get("heal"))[0] or "",
    }


def _surface_of(state: dict, face: str) -> dict:
    """The surface a face lies on, as the fields that identify it: a plane's point and normal, a
    cylinder's axis and radius, a sphere's centre and radius; only the kind for any other."""
    record = _dict(state["faces"].get(face))
    kind, surface = _tagged(
        _dict(_dict(state["surfaces"].get(record.get("surface"))).get("geometry")).get("value")
    )
    surface = _dict(surface)
    if kind == "plane":
        plane = {"kind": kind, "origin": _vec(surface.get("origin")), "normal": _vec(surface.get("normal"))}
        # A plane holds any number of faces: a point inside this one, from its own boundary.
        drawn = _face_profile(state, face)
        return {**plane, "inside": drawn["point"]} if drawn is not None else plane
    if kind == "cylinder":
        fields = {"origin": _vec(surface.get("origin")), "axis": _vec(surface.get("axis"))}
        found = {"kind": kind, **fields, "radius": _number(surface.get("radius"))}
        # Two faces can lie on one cylinder: how far along its axis this one runs tells them apart.
        span = _axial_span(state, face, *fields.values()) if None not in fields.values() else None
        return {**found, "span": span} if span is not None else found
    if kind == "sphere":
        return {"kind": kind, "center": _vec(surface.get("center")), "radius": _number(surface.get("radius"))}
    return {"kind": kind or "unknown"}


def _axial_span(state: dict, face: str, origin: tuple, axis: tuple) -> tuple[float, float] | None:
    """The least and greatest place of a face's edges along an axis, in mm from its origin."""
    edges = [_edge_points(state, e, [0.0, 0.25, 0.5, 0.75, 1.0]) for e in _face_edges(state, face)]
    if not edges or None in edges:
        return None
    length = math.sqrt(sum(a * a for a in axis))
    places = [
        sum((p - o) * a for p, o, a in zip(point, origin, axis, strict=True)) / length
        for points in edges
        for point in points
    ]
    return min(places), max(places)


def _body_of_face(state: dict, face: str) -> str | None:
    shell = _dict(state["shells"].get(_dict(state["faces"].get(face)).get("shell")))
    body = _dict(state["regions"].get(shell.get("region"))).get("body")
    return body if isinstance(body, str) else None


def _delete_bodies(v: dict) -> dict:
    bodies = _resolved(v.get("bodies"), "body")
    retain, _ = _tagged(v.get("retain"))
    operand = {"kind": "resolved", "value": {"bodies": bodies}} if bodies is not None else {"kind": "native"}
    return {"definition": "delete_body", "bodies": operand, "mode": retain or ""}


# The origin planes a construction can pick (`principal` targets), as the point and normal Fusion
# gives them: XY's normal is +z, XZ's +y, YZ's +x (the frames the file resolves for its own draft
# neutral planes on the origin planes say the same).
_PRINCIPAL_PLANES = {
    "xy_plane": ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    "xz_plane": ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    "yz_plane": ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),
}


def _coincident_target(construction: dict) -> tuple[str | None, object]:
    """What the one input of a construction lies on, as the wire tags it, or (None, None)."""
    inputs = _list(construction.get("inputs"))
    if len(inputs) != 1 or _tagged(_dict(_dict(inputs[0]).get("role")).get("relation"))[0] != "coincident":
        return None, None
    kind, reference = _tagged(_dict(inputs[0]).get("reference"))
    how, picks = _tagged(_dict(reference).get("picks"))
    if kind != "picks" or how != "named" or len(_list(picks)) != 1:
        return None, None
    return _tagged(_dict(_list(picks)[0]).get("target"))


def _construction_plane(construction: object, defined: dict[str, dict]) -> dict | None:
    """The plane a construction input stands for, as `{origin, normal}`, or None.

    Where the file resolves the construction it gives the plane itself; otherwise a single input
    coincident with a datum plane feature (its frame, as that feature was read) or an origin plane.
    A datum plane is named as well (`datum`, the feature's id), so what is built on it can follow it.
    """
    c = _dict(construction)
    target, tv = _coincident_target(c)
    datum = _dict(tv).get("feature") if target == "datum" else None
    named = {"datum": datum} if isinstance(datum, str) else {}
    resolved = _dict(c.get("resolved"))
    origin, normal = _vec(resolved.get("origin")), _vec(resolved.get("normal"))
    if origin is not None and normal is not None:
        return {"origin": list(origin), "normal": list(normal), **named}
    if named:
        frame = _dict(_dict(defined.get(datum)).get("frame"))
        origin, normal = _vec(frame.get("origin")), _vec(frame.get("normal"))
        return {"origin": list(origin), "normal": list(normal), **named} if origin and normal else None
    if target == "principal" and _dict(tv).get("entity") in _PRINCIPAL_PLANES:
        origin, normal = _PRINCIPAL_PLANES[_dict(tv)["entity"]]
        return {"origin": list(origin), "normal": list(normal)}
    return None


def _split(v: dict, defined: dict[str, dict]) -> dict:
    """A Split Body: its target bodies and its tool, in the shape `_body_op` reads.

    A tool that is a plane is kept as the plane itself (`frame`), resolved from the construction it
    names; the pieces it leaves are added once the state after the split is known (`_split_pieces`).
    """
    mode, mv = _tagged(v.get("mode"))
    mv = _dict(mv)
    bodies = _resolved(mv.get("targets"), "body")
    tools = _dict(mv.get("tools"))
    tool_kind = tools.get("kind") if mode == "by_tools" else mode
    tool: dict = {"kind": tool_kind or "unknown", "value": {}}
    if tool_kind == "plane":
        tool["value"] = {"frame": _construction_plane(tools, defined)}
    extend = _dict(_dict(v.get("source_settings")).get("f3d:extend_splitting_tool")).get("value")
    return {
        "definition": "split_body",
        "targets": {"kind": "resolved", "value": {"bodies": bodies}} if bodies else {"kind": "native"},
        "tool": tool,
        "extend": _tagged(extend)[1] if _tagged(extend)[0] == "literal" else None,
        "kept": _tagged(mv.get("kept"))[0] or "",
    }


def _draft(v: dict, values: _Values, before: dict, defined: dict[str, dict]) -> dict:
    """A Draft: each set's faces in its input state with one angle, the pull direction, the neutral plane.

    The faces are read as an offset's are (`_surface_of`, `_body_of_face`), so the mapper finds them
    on the rebuilt body; a set with another angle form (two sides) keeps that form and no angle.
    """
    sets = []
    for s in _list(v.get("sets")):
        s = _dict(s)
        faces = _resolved(s.get("faces"), "face") or []
        held = [f for f in faces if f in before["faces"]]
        form, angle = _tagged(s.get("angle"))
        sets.append(
            {
                "faces": faces,
                "surfaces": [_surface_of(before, f) for f in held] if len(held) == len(faces) else [],
                "bodies": [_body_of_face(before, f) for f in held] if len(held) == len(faces) else [],
                "angle_form": form or "unknown",
                "angle": values.number(angle) if form == "one" else None,
                "angle_parameter": values.parameter(angle)[0] if form == "one" else None,
            }
        )
    pull = _vec(_dict(v.get("pull")).get("resolved"))
    return {
        "definition": "draft",
        "sets": sets,
        "pull": list(pull) if pull else None,
        "neutral": _construction_plane(v.get("neutral"), defined),
    }


def _thread(v: dict, values: _Values, before: dict) -> dict:
    """A Thread: the face it is cut on in its input state, and the thread the file states for it.

    The size and class are the standard's own words (`1/4-20 UNC`, `1A`), kept as written, with how
    far it runs and whether it is modelled.
    """
    faces = _resolved(v.get("face"), "face") or []
    held = [f for f in faces if f in before["faces"]]
    spec = _dict(v.get("spec"))
    standard = _dict(spec.get("standard"))
    size, sv = _tagged(standard.get("size"))
    length, lv = _tagged(spec.get("length"))
    return {
        "definition": "thread",
        "faces": faces,
        "surfaces": [_surface_of(before, f) for f in held] if len(held) == len(faces) else [],
        "bodies": [_body_of_face(before, f) for f in held] if len(held) == len(faces) else [],
        "size": sv if size == "literal" else None,
        "class": standard.get("class"),
        "hand": spec.get("hand"),
        "extent": length or "unknown",
        "length": values.number(lv) if length == "blind" else None,
        "starts_at_pick": bool(_dict(v.get("start"))),
        "modeled": values.flag(spec.get("modeled")),
        # The thread's form in numbers, for a size the engine's catalogue does not name.
        "major_diameter": values.number(spec.get("major_diameter")),
        "pitch": values.number(spec.get("pitch")),
        "flank_angle": values.number(
            _dict(_dict(v.get("native_options")).get("f3d:flank_angle")).get("value")
        ),
    }


def _sweep_path(selection: object, before: dict) -> dict:
    """A sweep's path: sketch curves by entity id, or a chain of body edges by a point on each.

    An edge is placed by its witness point (a point on it the file gives) and named with the body
    it lies on in the input state; any other pick keeps the path's kind as `native`.
    """
    how, picks = _tagged(_dict(selection).get("picks"))
    picks = [_dict(p) for p in _list(picks)] if how == "named" else []
    targets = [_tagged(p.get("target")) for p in picks]
    if picks and all(kind == "sketch_entity" and isinstance(ident, str) for kind, ident in targets):
        return {"kind": "sketch_curves", "entities": [ident for _, ident in targets]}
    edges = [
        next((_tagged(r)[1] for r in _list(p.get("resolved")) if _tagged(r)[0] == "edge"), None)
        for p in picks
    ]
    points = [_vec(_dict(p.get("witness")).get("point")) for p in picks]
    if picks and all(edges) and all(points):
        faces = {e: f for f in before["faces"] for e in _face_edges(before, f)}
        return {
            "kind": "edges",
            "points": [list(p) for p in points],
            "bodies": [_body_of_face(before, faces[e]) if e in faces else None for e in edges],
        }
    return {"kind": "native"}


def _sweep(v: dict, values: _Values, entities: dict, loops: dict, before: dict) -> dict:
    """A Sweep: its profile (sketch regions, read as an extrude's), its path, how far along the path
    it runs each way, its orientation and guides, and the boolean it applies."""
    extent = _dict(v.get("extent"))
    output = _dict(v.get("output"))
    boolean, bv = _tagged(output.get("boolean"))
    controls = _dict(v.get("controls"))
    return {
        "definition": "sweep",
        "profile": _profile(v.get("section"), entities, loops, before),
        "path": _sweep_path(v.get("path"), before),
        "along": values.number(extent.get("along")),
        "against": values.number(extent.get("against")),
        "orientation": _tagged(controls.get("orientation"))[0] or "unknown",
        "other_controls": sorted(k for k in controls if k != "orientation"),
        "guides": len(_list(v.get("guides"))),
        "op": _operation(output),
        "targets": (_resolved(_dict(bv).get("targets"), "body") or []) if boolean == "apply" else [],
        "solid": _tagged(output.get("body"))[0] == "solid",
    }


def _cage(subd: dict) -> dict:
    """A T-spline cage as its control points and the points around each face.

    `unread` says what it holds that a plain subdivision cage does not: a span of another length, a
    weight, a sharp edge, or a face with a point part way along a side. Its creases follow its open
    rims and the ring it closes on, which a cage without them has too, so only one elsewhere counts.
    """
    cage = _dict(subd.get("cage"))
    vertices, edges = _list(cage.get("vertices")), _list(cage.get("edges"))
    faces, uses, unread = [], {}, set()
    for face in _list(cage.get("faces")):
        ring = []
        for side in _list(_dict(face).get("sides")):
            along = _list(_dict(side).get("edges"))
            if len(along) != 1:
                unread.add("a point part way along the side of a face")
            for use in along:
                edge = _dict(use).get("edge")
                ends = _list(_dict(edges[edge]).get("vertices"))
                ring.append(ends[1] if _dict(use).get("reversed") else ends[0])
                uses[edge] = uses.get(edge, 0) + 1
        faces.append(ring)
        if len(ring) != 4:
            unread.add(f"a face with {len(ring)} sides")
    if len({_dict(e).get("knot_interval") for e in edges}) > 1:
        unread.add("spans of different lengths")
    if any(_dict(v).get("weight", 1.0) != 1.0 for v in vertices):
        unread.add("weighted points")
    if any(s != 0.0 for e in edges for s in _list(_dict(e).get("sharpness"))):
        unread.add("sharp edges")
    if any(_dict(e).get("tag") == "crease" and uses.get(i) != 1 for i, e in enumerate(edges)):
        unread.add("a crease inside the surface")
    points = [_vec(_dict(v).get("point")) for v in vertices]
    if not faces or None in points:
        unread.add("no readable points")
    return {"points": points, "faces": faces, "unread": ", ".join(sorted(unread))}


def _unnamed(f: dict) -> str | None:
    """What a timeline item cadmpeg gives no name is, for a row of its own in the report, or None.

    The document's own nodes, which a merged package lists among the features, are none.
    """
    kind, value = _tagged(_dict(f.get("definition")).get("operation"))
    if "name" in f or ":timeline-item#" not in str(f.get("id")) or kind not in ("unresolved", "native"):
        return None
    said = _dict(value).get("family") or _dict(value).get("kind") or "feature"
    return str(said).rsplit(":", 1)[-1].capitalize()


# Where along an edge of a patch's loop it is picked, as fractions of it. The rebuilt body can have
# several edges where the file has one (a Form's rim is one per face of its cage), and each needs a
# pick: these fall inside the pieces of an edge cut into up to 16 even ones, never where two meet.
_ALONG = [(2 * k + 1) / 32 for k in range(16)]


def _patch(v: dict, before: dict) -> dict:
    """A Surface Patch: the edges of its outer loop, each with points along it and the body it is on.

    An edge the file does not resolve in the input state keeps its place with neither, so the loop
    never reads shorter than it is.
    """
    bounds, bv = _tagged(v.get("bounds"))
    faces = {e: f for f in before["faces"] for e in _face_edges(before, f)}
    edges = []
    for segment in _list(_dict(bv).get("outer")):
        picked = _resolved(_dict(segment).get("curve"), "edge") or [None]
        for edge in picked:
            points = _edge_points(before, edge, _ALONG) if edge in faces else None
            edges.append(
                {
                    "points": [list(p) for p in points or []],
                    "body": _body_of_face(before, faces[edge]) if edge in faces else None,
                }
            )
    return {
        "definition": "patch",
        "bounds": bounds or "unknown",
        "edges": edges,
        "inner_loops": len(_list(_dict(bv).get("inner"))),
        "passing": v.get("passing") is not None,
    }


def _patch_surface(after: dict, outputs: list[str]) -> str | None:
    """The kind of surface a patch made, where it is the one face of the one body it made."""
    made = [_surface_of(after, f)["kind"] for f in after["faces"] if _body_of_face(after, f) in outputs]
    return made[0] if len(outputs) == len(made) == 1 else None


def _knit(v: dict, values: _Values) -> dict:
    """A Surface Stitch: the bodies it sews, in the file's order, and the gap it closes."""
    return {
        "definition": "knit",
        "bodies": _resolved(v.get("elements"), "body") or [],
        "tolerance": values.number(v.get("tolerance")),
        "tolerance_parameter": values.parameter(v.get("tolerance"))[0],
    }


# How far from a split's plane a point of a piece must lie to say which side the piece is on, in mm.
_SIDE_DUST = 1e-4


# The face kinds counted to recognise a body; freeform faces are left out, kernels split them apart.
SHAPE_KINDS = ("plane", "cone", "torus", "sphere")


def _body_shape(state: dict, body: str) -> dict:
    """A body of a state as its count of each analytic face kind and its cylinder radii."""
    surfaces = [_surface_of(state, f) for f in state["faces"] if _body_of_face(state, f) == body]
    return {
        "kinds": {k: sum(1 for s in surfaces if s["kind"] == k) for k in SHAPE_KINDS},
        "cylinders": [
            s["radius"] for s in surfaces if s["kind"] == "cylinder" and s.get("radius") is not None
        ],
    }


def _shell_counts(state: dict) -> dict[str, int]:
    """How many shells each body of a state is made of: one per separate piece and one per closed cavity.

    Counted from the faces that hang together by their edges: the file can put the faces of two pieces
    that touch nowhere in one region and one shell.
    """
    parent = {face: face for face in state["faces"]}

    def root(face: str) -> str:
        while parent[face] != face:
            parent[face] = parent[parent[face]]
            face = parent[face]
        return face

    first: dict[str, str] = {}
    for coedge in state["coedges"].values():
        edge, face = coedge.get("edge"), _dict(state["loops"].get(coedge.get("owner_loop"))).get("face")
        if edge is not None and face in parent:
            parent[root(face)] = root(first.setdefault(edge, face))
    return dict(Counter(_body_of_face(state, face) for face in parent if root(face) == face))


def _split_pieces(definition: dict, outputs: list[str], after: dict) -> list[dict]:
    """Each body a split by a plane leaves, with a point of it off the plane: what names its piece."""
    frame = _dict(_dict(_dict(definition.get("tool")).get("value")).get("frame"))
    origin, normal = frame.get("origin"), frame.get("normal")
    if not origin or not normal:
        return []
    pieces = []
    for body in outputs:
        point = None
        for face in after["faces"]:
            if _body_of_face(after, face) != body:
                continue
            for edge in _face_edges(after, face):
                q = _edge_interior(after, edge)
                q = (q["x"], q["y"], q["z"]) if q else None
                if q and abs(sum((a - o) * n for a, o, n in zip(q, origin, normal))) > _SIDE_DUST:
                    point = list(q)
                    break
            if point is not None:
                break
        pieces.append({"body": body, "point": point})
    return pieces


def _definition(
    fid: str,
    f: dict,
    values: _Values,
    entities: dict,
    loops: dict,
    topologies: dict,
    before: dict,
    meshes: dict,
    defined: dict[str, dict],
    normals: dict[str, tuple],
) -> dict:
    kind, value = _tagged(_dict(f.get("definition")).get("operation"))
    v = _dict(value)
    if kind == "sketch":
        return {"definition": "sketch", "sketch": {"space": "planar", "sketch": value}}
    if kind == "extrude":
        return _extrude(v, values, entities, loops, before, normals)
    if kind == "fillet":
        return _fillet(fid, v, values, topologies, before)
    if kind == "chamfer":
        return _chamfer(fid, v, values, topologies, before)
    if kind == "datum":
        return _datum(v)
    if kind == "pattern":
        return _pattern(v, values, before)
    if kind == "stored":
        return _stored(v, meshes)
    if kind == "loft":
        return _loft(v, values, entities, loops, before)
    if kind == "revolve":
        return _revolve(v, values, entities, loops, before)
    if kind == "combine":
        return _combine(v)
    if kind == "shell":
        return _shell(fid, v, values, topologies, before)
    if kind == "offset":
        return _offset(v, values, before)
    if kind == "delete_faces":
        return _delete_faces(v, before)
    if kind == "delete_bodies":
        return _delete_bodies(v)
    if kind == "primitive":
        return _primitive(v, values)
    if kind == "split":
        return _split(v, defined)
    if kind == "draft":
        return _draft(v, values, before, defined)
    if kind == "thread":
        return _thread(v, values, before)
    if kind == "sweep":
        return _sweep(v, values, entities, loops, before)
    if kind == "patch":
        return _patch(v, before)
    if kind == "knit":
        return _knit(v, values)
    # CADIR 11's own opaque records: cadmpeg typed nothing, so no mapper can rebuild them.
    if kind in (None, "native", "unresolved"):
        return {"definition": "native", "kind": kind or "unknown"}
    # An operation cadmpeg typed and this reader does not translate yet: kept under cadmpeg's kind,
    # so the report says the gap is a mapper to write, not a decoder to fix.
    return {"definition": kind, "untranslated": True}


def _primitive(v: dict, values: _Values) -> dict:
    """A primitive solid: its size and the placement CADIR 11 resolves for it (a cylinder only).

    The size binds parameters (a cylinder's radius may be given as its diameter), and the placement
    is the frame the solid stands in: a cylinder's base circle centred on its origin, its height
    along its z axis. IR 10 gave the size and no placement at all.
    """
    shape, sv = _tagged(_dict(v.get("shape")))
    sv = _dict(sv)
    solid: dict = {"kind": shape or "unknown", "op": _operation(v.get("output"))}
    if shape == "cylinder":
        how, size = _tagged(sv.get("radius"))
        across = values.number(size)
        height = values.number(sv.get("height"))
        solid.update(
            radius=(across / 2 if how == "diameter" else across) if across is not None else None,
            height=height,
            radius_parameter=values.parameter(size)[0],
            diameter=how == "diameter",
            height_parameter=values.parameter(sv.get("height"))[0],
        )
    frame = _dict(_dict(v.get("placement")).get("resolved"))
    origin, axis = _vec(frame.get("origin")), _vec(frame.get("z_axis"))
    if origin is not None and axis is not None:
        solid.update(base=[float(c) for c in origin], axis=[float(c) for c in axis])
    return {"definition": "primitive", "solid": solid}


def _timeline(design: dict) -> list[str]:
    """Feature ids in history order: each scope's root containers, members in order, nested ones inside."""
    containers = {}
    for c in _list(design.get("containers")):
        _, value = _tagged(c)
        value = _dict(value) or _dict(c)
        if isinstance(value.get("id"), str):
            containers[value["id"]] = value
    out: list[str] = []
    seen: set[str] = set()

    def walk(cid: str) -> None:
        if cid in seen or cid not in containers:
            return
        seen.add(cid)
        for member in _list(containers[cid].get("members")):
            kind, ident = _tagged(member)
            if kind == "feature" and isinstance(ident, str):
                out.append(ident)
            elif kind == "container" and isinstance(ident, str):
                walk(ident)

    for scope in _list(design.get("scopes")):
        for root in _list(_dict(scope).get("roots")):
            walk(root)
    for cid in containers:
        walk(cid)
    return out


def _parameter(p: dict) -> dict:
    kind, kv = _tagged(p.get("kind"))
    if kind == "quantity":
        q = _dict(kv)
        quantity = _QUANTITIES.get(
            tuple(q.get(k, 0) for k in ("length", "mass", "angle", "time")), "quantity"
        )
    else:
        quantity = kind or ""
    definition, dv = _tagged(p.get("definition"))
    expression = _dict(_tagged(dv)[1]).get("text") if definition == "expression" else None
    _, cached = _tagged(p.get("value"))
    owner_kind, owner = _tagged(p.get("owner"))
    _, role = _tagged(_tagged(_dict(p.get("source_settings")).get("f3d:role"))[1])
    units = [_dict(u) for u in _list(p.get("unit"))]
    return {
        "id": p.get("id"),
        "name": p.get("name"),
        "owner": owner if owner_kind == "feature" else None,
        "expression": expression if isinstance(expression, str) else "",
        "refs": [_tagged(_dict(r).get("target"))[1] for r in _list(_dict(_tagged(dv)[1]).get("refs"))],
        "role": role if isinstance(role, str) else "",
        "driven": definition == "driven",
        "unit": units[0].get("symbol") if len(units) == 1 and units[0].get("power") == 1 else "",
        "value": {"kind": quantity, "value": cached},
    }


def _binding(b: dict) -> dict:
    kind, ident = _tagged(_dict(b.get("target")).get("entity"))
    return {"appearance": b.get("appearance"), "target": {"kind": kind, "id": ident}}


def _occurrences(model: dict, root: object) -> list[dict]:
    """Occurrences with the parent IR 10 named: the occurrence of the definition that lists them.

    CADIR 11 gives the root definition no occurrence; IR 10 gave it one, first, and the mappers walk
    a component's Fusion path up to it. So where there is a tree, the root gets an identity
    occurrence of its own, and what the root lists is placed in it.
    """
    definitions = [d for d in _list(model.get("product_definitions")) if isinstance(d, dict)]
    owner = {o: d.get("id") for d in definitions for o in _list(d.get("occurrences"))}
    position = {o: i for d in definitions for i, o in enumerate(_list(d.get("occurrences")))}
    records = [o for o in _list(model.get("occurrences")) if isinstance(o, dict)]
    if records and isinstance(root, str):
        identity = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]
        records = [{"id": f"{root}#occurrence", "prototype": root, "transform": identity}, *records]
    instancing: dict[str, list[str]] = {}
    for o in records:
        instancing.setdefault(o.get("prototype"), []).append(o.get("id"))
    out = []
    for o in records:
        parents = instancing.get(owner.get(o.get("id")), [])
        out.append(
            {
                "id": o.get("id"),
                "prototype": {"definition": o.get("prototype")},
                "parent": {"kind": "occurrence", "occurrence": parents[0]}
                if len(parents) == 1
                else {"kind": "design"},
                "ordinal": position.get(o.get("id"), 0),
                "transform": o.get("transform"),
                # CADIR 11 folds the scale into the 3x4 transform, which is the whole placement.
                "scale": [1.0, 1.0, 1.0],
            }
        )
    return out


def _held_bodies(geometry: dict) -> list[dict]:
    """The current bodies a design shows: not the wires Fusion keeps aside, nor a T-spline's cage.

    Neither is a body of the design. The STEP cadmpeg writes holds none of them, and counted as
    bodies nothing had built they had the whole original imported beside a finished conversion. Solids
    come before open bodies, the order that STEP names them in (`pairing.declared_name`).
    """
    regions = {r.get("id"): r.get("body") for r in _list(geometry.get("regions")) if isinstance(r, dict)}
    cages = {
        regions.get(s.get("region"))
        for s in _list(geometry.get("shells"))
        if any(_dict(m).get("kind") == "subd" for m in _list(_dict(s).get("members")))
    }
    held = [
        b
        for b in _list(geometry.get("bodies"))
        if isinstance(b, dict) and b.get("kind") != "wire" and b.get("id") not in cages
    ]
    return sorted(held, key=lambda b: b.get("kind") == "sheet")


def translate(doc: dict) -> dict:
    """The reader's internal record shape for a CADIR 11 document (see the module docstring)."""
    design, geometry, model = _dict(doc.get("design")), _dict(doc.get("geometry")), _dict(doc.get("model"))
    values = _Values(_list(design.get("parameters")))
    entities = {
        e.get("id"): _entity(e, values) for e in _list(design.get("sketch_entities")) if isinstance(e, dict)
    }
    _lay_handles_aside(entities, [_dict(c).get("relation") for c in _list(design.get("sketch_constraints"))])
    loops: dict[str, list[list[dict]]] = {}
    topologies: dict[str, dict] = {}
    states = _States(design, geometry)
    root = next((_dict(s).get("definition") for s in _list(design.get("scopes"))), None)
    meshes = _root_meshes(model, root)
    fusion = _dict(_dict(doc.get("native")).get("f3d"))
    shown = _sketch_visibility(fusion.get("design_sketch_placements"))
    scopes = {s.get("id"): s for s in _list(fusion.get("design_parameter_scopes")) if isinstance(s, dict)}
    raw = {
        f["id"]: f
        for f in _list(design.get("features"))
        if isinstance(f, dict) and isinstance(f.get("id"), str)
    }
    order = [i for i in _timeline(design) if i in raw]
    order += [i for i in raw if i not in order]
    forms = sum(_unnamed(f) == "Form" for f in raw.values())
    features = []
    history: list[tuple[str, dict, dict]] = []  # (feature id, state before, state after), in order
    defined: dict[str, dict] = {}
    # Each sketch's normal, as its plane resolves it: what an extrude to a point stops parallel to.
    normals = {
        s.get("id"): normal
        for s in _list(design.get("sketches"))
        if (normal := _vec(_dict(_dict(_dict(s).get("plane")).get("resolved")).get("z_axis"))) is not None
    }
    planes = {
        s.get("id"): (origin, normals[s.get("id")])
        for s in _list(design.get("sketches"))
        if _dict(s).get("id") in normals
        and (origin := _vec(_dict(_dict(s.get("plane")).get("resolved")).get("origin"))) is not None
    }
    before = {arena: {} for arena in _ARENAS.values()}
    for ordinal, ident in enumerate(order):
        f = raw[ident]
        record = {
            "id": ident,
            "ordinal": ordinal,
            "suppressed": values.flag(f.get("suppressed")) is True,
            "definition": _definition(
                ident, f, values, entities, loops, topologies, before, meshes, defined, normals
            ),
        }
        if record["definition"] == {"definition": "native", "kind": "stored:base"}:
            drawn = _only_sketches(scopes.get(f.get("native_ref")))
            if drawn is not None:
                empty = {"kind": "resolved", "value": {"bodies": []}}
                record["definition"] = {"definition": "base_feature", "bodies": empty, "sketches": drawn}
        defined[ident] = record["definition"]
        label = feature_label(ident)
        if isinstance(f.get("name"), str):
            record["name"] = f["name"]
        if label is not None:
            record["source_tag"] = label[0]
        unnamed = _unnamed(f)
        if unnamed is not None:
            record["name"], record["source_tag"] = f"{unnamed} (unnamed in the file)", unnamed
        if unnamed == "Form" and forms == 1 and len(_list(geometry.get("subds"))) == 1:
            record["definition"] = {"definition": "form", **_cage(_dict(geometry["subds"][0]))}
        if isinstance(f.get("component"), str):
            record["product_definition"] = f["component"]
        after = states.at(ident)
        if after is not None:
            old, new = states.signatures(before), states.signatures(after)
            # A wire body holds only edges Fusion keeps aside: never a body a later feature builds on,
            # and listed among the outputs it took the name of the solid built beside it.
            record["outputs_known"] = True
            record["outputs"] = [
                b
                for b in after["bodies"]
                if old.get(b) != new[b] and _dict(after["bodies"][b]).get("kind") != "wire"
            ]
            if record["definition"].get("definition") == "base_feature":
                # A body with no face (a T-spline cage, which the file holds from the start whichever
                # feature makes it) is none of this feature's, unless its own list names it.
                named = record["definition"]["bodies"]["value"]["bodies"]
                faced = {_body_of_face(after, face) for face in after["faces"]}
                record["outputs"] = [b for b in record["outputs"] if b in named or b in faced]
                later = [s for i in order[ordinal + 1 :] if (s := states.at(i)) is not None]
                record["definition"]["frozen"] = _frozen(doc, record["outputs"], after, later)
            if record["definition"].get("definition") != "base_feature":
                # A base feature's lumps are bodies of their own here, each checked against the file's.
                counts = _shell_counts(after)
                record["output_shells"] = [counts.get(b) for b in record["outputs"]]
                held, now = _faces_of(before), _faces_of(after)
                record["outputs_changed"] = [held.get(b) != now.get(b) for b in record["outputs"]]
            if record["definition"].get("definition") == "form":
                record["definition"]["frozen"] = _frozen(doc, record["outputs"], after, [])
            if record["definition"].get("definition") == "patch":
                record["definition"]["surface"] = _patch_surface(after, record["outputs"])
            if record["definition"].get("definition") == "knit" and len(record["outputs"]) == 1:
                left = _dict(after["bodies"][record["outputs"][0]]).get("kind")
                record["definition"]["solid"] = left == "solid"
            if record["definition"].get("definition") == "revolve" and len(record["outputs"]) == 1:
                record["definition"]["output_shape"] = _body_shape(after, record["outputs"][0])
            if record["definition"].get("definition") == "extrude":
                _end_by_state(record["definition"], before, after, planes)
                _side_by_state(record["definition"], before, after, planes)
            if record["definition"].get("definition") == "pattern":
                record["definition"]["added"] = _added_surfaces(before, after)
                record["definition"]["held"] = _held_surfaces(before)
            if record["definition"].get("definition") == "pattern" and _dict(
                record["definition"].get("faces")
            ):
                record["definition"]["faces"]["maker"] = _face_maker(
                    _dict(record["definition"]["faces"]), before, history
                )
            history.append((ident, before, after))
            if record["definition"].get("definition") == "split_body":
                record["definition"]["pieces"] = _split_pieces(record["definition"], record["outputs"], after)
            entry = topologies.setdefault(f"{ident}#input", {"id": f"{ident}#input", "input_of": ident})
            entry["bodies"] = list(before["bodies"])
            entry["faces"] = list(before["faces"])
            before = after
        features.append(record)
    owners = {f["id"]: f.get("product_definition") for f in features}
    definitions = []
    # CADIR 11 always lists the root definition, where IR 10 listed none for a design kept in its root
    # component; the component tree is only one where some definition is placed by an occurrence.
    placed = bool(_list(model.get("occurrences")))
    for d in _list(model.get("product_definitions")) if placed else []:
        if not isinstance(d, dict):
            continue
        sketches = [
            s.get("id")
            for s in _list(design.get("sketches"))
            if isinstance(s, dict) and (owners.get(s.get("owner")) or root) == d.get("id")
        ]
        definitions.append({**d, "sketches": sketches})
    sketches = [
        _sketch(s, loops.get(s.get("id"), []), shown)
        for s in _list(design.get("sketches"))
        if isinstance(s, dict)
    ]
    return {
        "model": {
            **{arena: list(_list(geometry.get(arena))) for arena in _ARENAS.values()},
            "bodies": _held_bodies(geometry),
            "features": features,
            "feature_input_topologies": list(topologies.values()),
            "parameters": [_parameter(p) for p in _list(design.get("parameters")) if isinstance(p, dict)],
            "sketches": sketches,
            "sketch_entities": list(entities.values()),
            "sketch_constraints": [
                {
                    "id": c.get("id"),
                    "sketch": c.get("sketch"),
                    "definition": _relation(c.get("relation"), values),
                }
                for c in _list(design.get("sketch_constraints"))
                if isinstance(c, dict)
            ],
            "product_definitions": definitions,
            "occurrences": _occurrences(model, root),
            "appearances": _list(model.get("appearances")),
            "appearance_bindings": [
                _binding(b) for b in _list(model.get("appearance_bindings")) if isinstance(b, dict)
            ],
        },
        "native": {},
    }
