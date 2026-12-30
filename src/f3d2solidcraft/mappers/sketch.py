"""Sketch: plane, curves, constraints and driving dimensions."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from itertools import pairwise

from f3d2solidcraft.engine import CommandRefused, rolled_back
from f3d2solidcraft.geometry import (
    UnsupportedGeometry,
    bezier_spans,
    ellipse_at,
    ellipse_range,
    nurbs_curve,
    plane_spec,
)
from f3d2solidcraft.mappers import Context, Unsupported, definition, fonts, register
from f3d2solidcraft.mappers.components import holder_of, placed_frame
from f3d2solidcraft.mappers.ellipse import ON_AXIS, axis_ends, hold_axes, joints, quarters
from f3d2solidcraft.mappers.following import followed, turned_plane
from f3d2solidcraft.mappers.params import embedded, named_length, negated
from f3d2solidcraft.mappers.projected import link_point, link_projected
from f3d2solidcraft.mappers.sketch_pattern import KINDS, copies, is_drawn, make_pattern
from f3d2solidcraft.model import Feature, Frame, Sketch, SketchEntity


def _uv(p: dict) -> list[float]:
    return [float(p["u"]), float(p["v"])]


def _draw(e: SketchEntity) -> list[dict]:
    """The SolidCraft commands that draw one cadmpeg sketch entity.

    A list, not one command, because a single entity is not always a single curve: a spline whose
    interior knots are unevenly spaced is drawn as the chain of Bézier segments it is made of
    (`_spline`). Every other kind is one command, and `build_sketch` keeps each entity's curves
    together whichever it is.
    """
    g = e.geometry
    if e.kind == "line":
        return [
            {
                "command": "sketch.line",
                "params": {"points": [_uv(g["start"]), _uv(g["end"])], "construction": e.construction},
            }
        ]
    if e.kind == "circle":
        return [
            {
                "command": "sketch.circle.center",
                "params": {
                    "center": _uv(g["center"]),
                    "radius": float(g["radius"]),
                    "construction": e.construction,
                },
            }
        ]
    if e.kind == "arc":
        cx, cy = _uv(g["center"])
        r = float(g["radius"])
        a0, a1 = float(g["start_angle"]), float(g["end_angle"])
        return [
            {
                "command": "sketch.arc.center_point",
                "params": {
                    "center": [cx, cy],
                    "start": [cx + r * math.cos(a0), cy + r * math.sin(a0)],
                    "end": [cx + r * math.cos(a1), cy + r * math.sin(a1)],
                    "construction": e.construction,
                },
            }
        ]
    if e.kind == "nurbs":
        return _spline(e)
    if e.kind == "ellipse":
        return _ellipse(e)
    raise Unsupported(f"sketch entity kind {e.kind}")


def _ellipse(e: SketchEntity) -> list[dict]:
    """A whole ellipse as `sketch.ellipse`; an arc of one as conics, exact.

    An elliptical arc is the affine image of a circular arc, which a rational quadratic draws
    exactly with its middle weight cos(d/2) over a span d; `sketch.conic` takes that weight as
    rho = w / (1 + w), its apex where the end tangents meet. Read on the engine: a quarter circle
    drawn so and extruded 1 mm is 78.53981633974486 mm3 against pi * 25.
    """
    g = e.geometry
    if ellipse_range(g)[2]:
        cx, cy = _uv(g["center"])
        mx, my = (float(c) for c in g["major"])
        a, b = (float(r) for r in g["radii"])
        params = {"center": [cx, cy], "major": [cx + a * mx, cy + a * my], "minor_radius": b}
        return [
            {"command": "sketch.ellipse", "params": {**params, "axes": False, "construction": e.construction}}
        ]
    out = []
    for start, end in pairwise(joints(e)):
        w = math.cos((end - start) / 2)
        middle = ellipse_at(g, (start + end) / 2)
        cx, cy = _uv(g["center"])
        apex = [cx + (middle[0] - cx) / w, cy + (middle[1] - cy) / w]
        params = {
            "start": list(ellipse_at(g, start)),
            "end": list(ellipse_at(g, end)),
            "apex": apex,
            "rho": w / (1 + w),
            "construction": e.construction,
        }
        out.append({"command": "sketch.conic", "params": params})
    return out


# The degrees SolidCraft has a control point spline for, and the command for each.
_SPLINES = {3: "sketch.spline.control_point", 5: "sketch.spline.control_point_5"}

# How far a weight may sit from 1, and a knot step from its neighbours, and still be the same curve.
SPLINE_TOLERANCE = 1e-9


def _conic(poles: list, weights: list[float]) -> dict:
    """A degree 2 nurbs curve as `sketch.conic`, exactly, or refused with what stops it.

    A quadratic is not a spline to draw with control points — it is a **conic arc**, and SolidCraft
    has a command for exactly that: `sketch.conic` takes the two ends, the apex where the end
    tangents meet, and `rho`. Those are the three poles of a rational quadratic Bézier and its
    middle weight, so this is a translation rather than a fit.

    Measured on a real design of the user's, `corpus-07.f3d`, whose sketch was
    lost whole to `a degree 2 spline (SolidCraft has control points for 3 and 5)`. Its four curves
    are rational quadratics of three poles each, with weights `(1.404…, 1.513…, 1.513…)` — not the
    `(1, w, 1)` form `rho` wants. They are **not** circular arcs: a centre fitted through their
    samples leaves the radius spread over 3.1e-02 mm, so drawing them as arcs would be a fit, not a
    translation.

    The normal form is reached exactly, not approximately: a rational Bézier is unchanged in shape
    by a Möbius reparameterization, and `w = w1 / sqrt(w0 · w2)` is the one that takes any weights
    to `(1, w, 1)`. Verified on those four curves against the parameter the reparameterization
    predicts, `t = s·a / (1 - s + s·a)` with `a = sqrt(w0 / w2)`: the two curves give the same point
    to **1e-14 mm**, machine precision. Then `rho = w / (1 + w)`, which puts a parabola at 0.5 where
    the command's own default does (spec section 86).

    Refused by name: a quadratic of more than three poles (several conics in one curve, which needs
    weight-aware knot insertion this does not do) and a non-positive weight (no conic).
    """
    if len(poles) != 3 or len(weights) != 3:
        raise Unsupported(
            f"a degree 2 curve of {len(poles)} poles is more than one conic arc, which is not split yet"
        )
    if any(w <= 0.0 for w in weights):
        raise Unsupported("a degree 2 curve with a non-positive weight is no conic")
    w = weights[1] / math.sqrt(weights[0] * weights[2])
    rho = w / (1.0 + w)
    return {
        "command": "sketch.conic",
        "params": {
            "start": [poles[0][0], poles[0][1]],
            "apex": [poles[1][0], poles[1][1]],
            "end": [poles[2][0], poles[2][1]],
            "rho": rho,
        },
    }


def _spline(e: SketchEntity) -> list[dict]:
    """A nurbs curve as control point splines, or refused with what about it cannot be rebuilt.

    SolidCraft's control point splines are clamped, uniform and non-rational, at degree 3 or 5. A
    cadmpeg nurbs curve carries its own degree, knot vector and per-pole weights, so each of those
    things is checked against the curve rather than assumed: the poles only reproduce it when they
    agree.

    An unevenly knotted curve used to be refused here too, and that cost the corpus two whole
    sketches — one of `corpus-11`'s and `mango para lima`'s `Sketch 5` — because the refusal
    takes the sketch with it. It no longer has to: `bezier_spans` rewrites such a curve as the chain
    of Bézier segments it is made of, exactly, and a Bézier has no interior knots at all, so every
    segment is clamped and uniform by construction. The curve comes out as several curves instead of
    one, which is why the caller is told how many (spec section 76).

    A rational curve and a degree SolidCraft has no command for are still refused by name, instead
    of being approximated into a shape that would be reported as if it were the original. The
    polygonizer in `geometry` reads all of them, so area and profile work is unaffected by this.
    """
    degree, knots, poles, weights = nurbs_curve(e.geometry)
    if degree == 2:
        return [_conic(poles, weights)]
    command = _SPLINES.get(degree)
    if command is None:
        raise Unsupported(f"a degree {degree} spline (SolidCraft has control points for 3 and 5)")
    if any(abs(w - 1.0) > SPLINE_TOLERANCE for w in weights):
        raise Unsupported("a rational spline: its poles carry weights other than 1")
    head, tail = knots[: degree + 1], knots[len(knots) - degree - 1 :]
    if any(abs(k - head[0]) > SPLINE_TOLERANCE for k in head) or any(
        abs(k - tail[0]) > SPLINE_TOLERANCE for k in tail
    ):
        raise Unsupported("a spline whose knots are not clamped at both ends")
    interior = knots[degree : len(knots) - degree]
    steps = [b - a for a, b in pairwise(interior)]
    if steps and any(abs(s - steps[0]) > SPLINE_TOLERANCE * max(1.0, abs(steps[0])) for s in steps):
        runs = bezier_spans(degree, knots, poles)
    else:
        runs = [list(poles)]
    return [{"command": command, "params": {"points": [[u, v] for u, v in run]}} for run in runs]


# The constraints Fusion records between two curves, and the command for each. Every one of them
# takes the same `a, b` pair of curve ids, and the record carries them as `first` and `second` — so
# this is a translation, not an inference. Measured over the corpus: perpendicular 44, parallel 24,
# tangent 21, collinear 19, concentric 9, equal 4, of 187 records that were reported unhandled.
#
# Not here: `midpoint`, `coincident` and `symmetric`, which can name a sketch *point* (`_midpoint`,
# `_coincident`, `_symmetric`), and `native`, which cadmpeg did not type and which says so.
_PAIRED = {
    "perpendicular": "sketch.constraint.perpendicular",
    "parallel": "sketch.constraint.parallel",
    "tangent": "sketch.constraint.tangent",
    "collinear": "sketch.constraint.collinear",
    "concentric": "sketch.constraint.concentric",
    "equal": "sketch.constraint.equal",
}


def _one_curve(ctx: Context, entity: str) -> tuple[str | None, str]:
    """The one SolidCraft curve this entity is, or `None` and why there is not exactly one.

    A constraint or a dimension names a curve, so it needs exactly one. An entity drawn as a chain
    of Bézier segments (`_spline`) is several, and there is no honest way to pick one of them: the
    constraint belongs to the whole curve, and applying it to the first segment alone would hold
    that segment and leave the rest free — which **moves geometry** on a guess, the one outcome
    worth less than a warning. So it is skipped, saying which case it was.
    """
    drawn = ctx.curve_ids.get(entity)
    if drawn is None:
        return None, "was not drawn"
    if len(drawn) != 1:
        return None, f"is drawn as {len(drawn)} Bézier segments, so there is no single curve to name"
    return drawn[0], ""


def _paired(ctx: Context, c) -> list[str]:
    """Apply a two-curve constraint, or say why it could not be.

    A constraint cannot move geometry that is already where it belongs, so a refusal here costs
    nothing but the constraint itself: it is reported and the sketch goes on. What it buys is a
    sketch that behaves like Fusion's when a parameter moves.
    """
    first, first_why = _one_curve(ctx, c.definition.get("first", ""))
    second, second_why = _one_curve(ctx, c.definition.get("second", ""))
    if first is None or second is None:
        missing = ", ".join(
            f"its {side} entity {why}"
            for side, cid, why in (("first", first, first_why), ("second", second, second_why))
            if cid is None
        )
        return [f"constraint {c.kind} skipped: {missing}"]
    return _constrain(ctx, c.kind, _PAIRED[c.kind], {"a": first, "b": second})


def _midpoint(ctx: Context, sketch: Sketch, points: list[_Point], c) -> list[str]:
    """Hold a sketch point at the middle of a line, or say why it could not be.

    The record names a `point` entity, which SolidCraft has no name for: its points are named for the
    curve they belong to (`c1.center`, `l2.end`). So the point is the drawn sketch's point at that
    place, found as a dimension's point is (`_resolve`); none there is a skip that says where it
    looked, never a guess.
    """
    line, why = _one_curve(ctx, c.definition.get("entity", ""))
    if line is None:
        return [f"constraint midpoint skipped: its line {why}"]
    by_id = {e.id: e for e in sketch.entities}
    try:
        point = _resolve(ctx, by_id, points, c.definition.get("point"))
    except _Skipped as skipped:
        return [f"constraint midpoint skipped: {skipped.detail}"]
    if point.id.startswith(f"{line}."):
        return [f"constraint midpoint skipped: the point is {point.id}, an end of the line itself"]
    return _constrain(ctx, "midpoint", "sketch.constraint.midpoint", {"point": point.id, "line": line})


def _send(ctx: Context, command: str, params: dict) -> object:
    """Run a sketch command; where the sketch is watched, take back one that moves it and say so."""
    out = ctx.engine.execute(command, params)
    if ctx.sketch_moved is not None and ctx.sketch_moved():
        ctx.engine.undo()
        raise CommandRefused(command, "it moves the sketch away from where the file has it")
    return out


def _constrain(ctx: Context, kind: str, command: str, params: dict) -> list[str]:
    try:
        _send(ctx, command, params)
    except CommandRefused as exc:
        named = "/".join(str(v) for v in params.values())
        return [f"constraint {kind} on {named} refused: {exc.message}"]
    return []


def _coincident(ctx: Context, sketch: Sketch, points: list[_Point], c) -> list[str]:
    """Hold a point on a curve, or two points together, as Fusion does.

    Two points at one place the engine joined as it drew them (`JOINED`), so that says nothing new. A
    point on a curve it does not know of: left out, a dimension between two corners of construction
    lines moves the corners and leaves the outline they lie on where it was. The point must lie on the
    curve as the file has them; one that does not was read wrong and would move the sketch.
    """
    by_id = {e.id: e for e in sketch.entities}
    named = c.definition.get("entities") or c.definition["loci"]
    tied = _on_axis_end(by_id, points, named)
    if tied is not None:
        return _constrain(ctx, "coincident", "sketch.constraint.coincident", dict(zip("ab", tied)))
    try:
        refs = [_resolve(ctx, by_id, points, x) for x in named]
    except _Skipped as skipped:
        return [f"constraint coincident skipped: {skipped.detail}"]
    refs.sort(key=lambda r: r.at is None)
    if len(refs) != 2 or refs[0].at is None:
        return ["constraint coincident skipped: it joins two curves"]
    point, other = refs
    if point.id == other.id or point.id.startswith(f"{other.id}."):
        return []
    apart = math.dist(point.at, other.at) if other.at is not None else _off_curve(other.entity, point.at)
    if other.at is not None and apart <= JOINED:
        return []
    if apart is None or apart > POINT_TOLERANCE:
        how = "is not measured" if apart is None else f"is {apart:.3g} mm away"
        return [f"constraint coincident of {point.id} on {other.id} skipped: it {how} in the file"]
    return _constrain(ctx, "coincident", "sketch.constraint.coincident", {"a": point.id, "b": other.id})


def _on_axis_end(by_id: dict[str, SketchEntity], points: list[_Point], named: list) -> list[str] | None:
    """A point the file has on an arc of an ellipse at the end of an axis, and the arc's own point there.

    The arc is several curves here, none of which is what the point is on; the place it is at is where two
    of them meet or one ends.
    """
    entities = [by_id.get(n) if isinstance(n, str) else by_id.get(n.get("entity")) for n in named]
    arc = next((e for e in entities if e is not None and quarters(e)), None)
    point = next((e for e in entities if e is not None and e.kind == "point"), None)
    at = _place_of(point) if arc is not None and point is not None else None
    if at is None:
        return None
    ends = [p for major in (True, False) for p in axis_ends(arc, major) if math.dist(p, at) <= ON_AXIS]
    found = [_point_at(points, p) for p in (at, *ends[:1])]
    return [f.id for f in found] if len(found) == 2 and None not in found and found[0] != found[1] else None


def _symmetric(ctx: Context, sketch: Sketch, points: list[_Point], c) -> list[str]:
    """Hold two points or two curves mirrored about a line."""
    by_id = {e.id: e for e in sketch.entities}
    axis, why = _one_curve(ctx, c.definition.get("axis", ""))
    if axis is None:
        return [f"constraint symmetric skipped: its axis {why}"]
    try:
        first, second = (_resolve(ctx, by_id, points, c.definition.get(k)) for k in ("first", "second"))
    except _Skipped as skipped:
        return [f"constraint symmetric skipped: {skipped.detail}"]
    if first.id == second.id:
        return []
    params = {"a": first.id, "b": second.id, "line": axis}
    return _constrain(ctx, "symmetric", "sketch.constraint.symmetry", params)


def _equal_many(ctx: Context, c) -> list[str]:
    drawn = [_one_curve(ctx, e) for e in c.definition.get("entities") or []]
    if len(drawn) < 2 or any(cid is None for cid, _ in drawn):
        why = next((why for cid, why in drawn if cid is None), "is alone")
        return [f"constraint equal skipped: a curve it names {why}"]
    return _constrain(ctx, "equal", "sketch.constraint.equal", {"curves": [cid for cid, _ in drawn]})


def _polygon(ctx: Context, sketch: Sketch, points: list[_Point], c) -> list[str]:
    """Keep a polygon regular: its corners on one circle about its centre, and its edges equal.

    The engine has a command that draws a polygon and none that makes one of lines already there, so the
    circle is added, as construction.
    """
    by_id = {e.id: e for e in sketch.entities}
    edges = [e for e in c.definition.get("edges") or [] if e in by_id]
    drawn = [_one_curve(ctx, e)[0] for e in edges]
    if len(edges) < 3 or None in drawn or any(by_id[e].kind != "line" for e in edges):
        return ["constraint polygon skipped: its edges are not all drawn as lines"]
    corners = [_uv(by_id[e].geometry[end]) for e in edges for end in ("start", "end")]
    at = [sum(p[i] for p in corners) / len(corners) for i in range(2)]
    radii = [math.dist(at, p) for p in corners]
    if max(radii) - min(radii) > POINT_TOLERANCE:
        return ["constraint polygon skipped: its corners are not on one circle"]
    circle = {"center": at, "radius": radii[0], "construction": True}
    made = ctx.engine.execute("sketch.circle.center", circle)["created"]["curves"][0]
    said = _constrain(ctx, "polygon", "sketch.constraint.equal", {"curves": drawn})
    for corner in dict.fromkeys(ref.id for p in corners if (ref := _point_at(points, tuple(p))) is not None):
        said += _constrain(ctx, "polygon", "sketch.constraint.coincident", {"a": corner, "b": made})
    middle = _point_at(points, tuple(at))
    if middle is not None:
        ends = {"a": middle.id, "b": f"{made}.center"}
        said += _constrain(ctx, "polygon", "sketch.constraint.coincident", ends)
    return [*said, f"a polygon kept regular by a construction circle, {made}, which Fusion does not show"]


def _fixed(ctx: Context, sketch: Sketch, points: list[_Point], c) -> list[str]:
    try:
        held = _resolve(ctx, {e.id: e for e in sketch.entities}, points, c.definition.get("entity"))
    except _Skipped as skipped:
        return [f"constraint fixed skipped: {skipped.detail}"]
    return _constrain(ctx, "fixed", "sketch.constraint.fix", {"entities": [held.id]})


def _aligned(ctx: Context, sketch: Sketch, points: list[_Point], c) -> list[str]:
    """Hold two points level, or one plumb above the other."""
    kind = c.kind.removesuffix("_points")
    by_id = {e.id: e for e in sketch.entities}
    try:
        ends = [_resolve(ctx, by_id, points, c.definition.get(k)) for k in ("first", "second")]
    except _Skipped as skipped:
        return [f"constraint {kind} skipped: {skipped.detail}"]
    if any(r.at is None for r in ends) or ends[0].id == ends[1].id:
        return [f"constraint {kind} skipped: it does not name two points of the drawn sketch"]
    return _constrain(ctx, kind, f"sketch.constraint.{kind}", {"points": [r.id for r in ends]})


# The constraints that can name a point of the sketch, and what applies each.
_ON_POINTS = {
    "midpoint": _midpoint,
    "coincident": _coincident,
    "coincident_loci": _coincident,
    "symmetric": _symmetric,
    "fixed": _fixed,
    "polygon": _polygon,
    "horizontal_points": _aligned,
    "vertical_points": _aligned,
}


def _fix_derived(ctx: Context, drawable: list[SketchEntity]) -> list[str]:
    """Fix the curves Fusion derives from geometry not found here (`link_projected`) where the file has them.

    A projected edge follows its source in Fusion and never the sketch's solver, so drawn free it is
    the one part of the sketch a parameter change moves that Fusion would not: measured on a public
    design, a sketch whose four projected curves were free solved with 22 degrees of freedom left
    and lost its regions at the first recompute. Fixed, they hold where Fusion has them; what they
    do not do is follow their source, which the warning says.
    """
    fixed = [cid for e in drawable if e.derived for cid in [_one_curve(ctx, e.id)[0]] if cid is not None]
    if not fixed:
        return []
    try:
        ctx.engine.execute("sketch.constraint.fix", {"entities": fixed})
    except CommandRefused as exc:
        return [f"projected curves {', '.join(fixed)} left free: {exc.message}"]
    said = (
        f"{len(fixed)} curve(s) Fusion projects from other geometry ({', '.join(fixed)}) fixed where "
        "Fusion has them: they do not follow their source here"
    )
    return [said]


def _size(e: SketchEntity) -> float | None:
    g = e.geometry
    if e.kind == "line":
        return math.dist(_uv(g["start"]), _uv(g["end"]))
    if e.kind in ("circle", "arc"):
        return float(g["radius"])
    return None


# --- dimensions ---------------------------------------------------------------------------------------
#
# A dimension is applied by what it measures, the way Fusion recorded it: cadmpeg types each one with
# its entities (`SketchDimension`), and `sketch.dimension` takes exactly those. Before 0.4.2 a
# dimension was only matched by value to one line or circle of the same size, and on the corpus's 13
# `.f3d` that brought 81 of 157 dimensions into the saved design; most of the rest are horizontal and
# vertical distances between two points, which no curve is as long as.
#
# A sketch must never move, and four rules keep it so. Every call passes `if_redundant: "driven"`, so
# a dimension the sketch already determines is placed as a reference instead of refused. A dimension
# drives only where the drawn sketch already measures the parameter's value: one this converter cannot
# check — its value is unknown, or `_measures` does not compute what it measures — is skipped, never
# sent unchecked. A point of the file is one of SolidCraft's only where the engine has a point at that
# place. And a dimension placed by matching its value rather than by the entities it measures, where
# more than one place could be it, is placed as a reference without its parameter (`_reference`): its
# value is right, but a parameter change would move whichever place was guessed.

# How far a constrained curve may be from where the file has it, in mm, before it has moved: a tenth of
# what two bodies may be apart and still be one (`fallback.same_body`), so that no sketch that passes can
# make a body fail by itself.
MOVED = 1e-3
# How near a point of the file must sit to one of SolidCraft's to be that point, in sketch millimetres.
POINT_TOLERANCE = 1e-6
# Points closer than this are one point to the engine: it joins every point it draws onto one already
# there with a coincident constraint (measured on 0.43.0: a line end on a circle's centre, a line end on
# the origin, an arc's centre on a line end, each answered with a `Coincident`).
JOINED = 1e-9
# How far the drawn sketch may measure from the parameter's value, in millimetres or degrees.
MEASURE_TOLERANCE = 1e-5
# How far from parallel two lines may be for a distance between them, as the sine of their angle.
PARALLEL_TOLERANCE = 1e-9

# cadmpeg's kind of dimension -> the `type` `sketch.dimension` takes for it.
_TYPES = {
    "horizontal_distance": "horizontal",
    "vertical_distance": "vertical",
    "distance_loci": "distance",
    "distance": "distance",
    "major_axis": "distance",
    "minor_axis": "distance",
    "diameter": "diameter",
    "radius": "radius",
    "angle": "angle",
    "repeated_length": "length",
    "repeated_diameter": "diameter",
}

_Point = tuple[str, tuple[float, float]]


class _Skipped(Exception):
    """A dimension that cannot be applied: `reason` is what the report counts, `detail` what it says."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail or reason


_PATTERN_ROLE = re.compile(r"[CR]-Pattern")


@dataclass
class DimensionTally:
    """What became of one sketch's Fusion dimensions, as the report counts them.

    `applied` drive the sketch with their parameter, placed by the entities they measure; `reference`
    were placed so but the sketch already determined them, so they measure without a parameter;
    `ambiguous` were placed by matching their value where more than one place could be theirs, as a
    reference without a parameter, so a guess never drives; `skipped` did not arrive, counted by
    reason. A sketch pattern's count and angle are parameters of the sketch and not dimensions, so
    they are counted apart and never as a lost dimension.
    """

    applied: int = 0
    reference: int = 0
    ambiguous: int = 0
    skipped: Counter = field(default_factory=Counter)
    pattern_parameters: int = 0
    # The engine's own dimensions that each of Fusion's parameters drives: one, or one per curve of an offset.
    placed: dict[str, list[str]] = field(default_factory=dict)

    @property
    def fusion(self) -> int:
        return self.applied + self.reference + self.ambiguous + sum(self.skipped.values())


@dataclass
class _Placed:
    """What this sketch's dimensions already hold: so no curve or pair of points gets two."""

    curves: set[str] = field(default_factory=set)
    pairs: set[tuple[str, frozenset[str]]] = field(default_factory=set)


def _turned(ctx: Context, name: str, entities: list[SketchEntity]) -> set[str]:
    """The curves the engine has running the other way round from the file's.

    What it draws starts where it is told to; what it projects or repeats starts where its source does.
    """
    curves = {c["id"]: c for c in ctx.engine.query("sketch.inspect", {"sketch": name})["curves"]}
    out = set()
    for e in entities:
        if e.kind not in ("line", "arc") or len(ctx.curve_ids[e.id]) != 1:
            continue
        g, there = e.geometry, curves[ctx.curve_ids[e.id][0]]
        if e.kind == "line":
            start = _uv(g["start"])
        else:
            (cx, cy), r, a = _uv(g["center"]), float(g["radius"]), float(g["start_angle"])
            start = [cx + r * math.cos(a), cy + r * math.sin(a)]
        if math.dist(there["start_at"], start) > math.dist(there["end_at"], start):
            out.add(e.id)
    return out


def _engine_points(ctx: Context, sketch: Sketch, turned: set[str]) -> list[_Point]:
    """Every point SolidCraft has in this sketch, with where it is: the origin first, then in drawing order.

    Named the way `sketch.dimension` takes them (`origin`, `l3.start`, `a1.center`). A curve drawn as
    several Bézier segments has no single point to name and is left out, as `_one_curve` leaves it. The
    ends of one of `turned` are named the other way round.
    """
    points: list[_Point] = [("origin", (0.0, 0.0))]
    for e in sketch.entities:
        cid, _why = _one_curve(ctx, e.id)
        if cid is None:
            continue
        g = e.geometry
        first, last = ("end", "start") if e.id in turned else ("start", "end")
        if e.kind == "line":
            points += [(f"{cid}.{first}", tuple(_uv(g["start"]))), (f"{cid}.{last}", tuple(_uv(g["end"])))]
        elif e.kind == "circle":
            points.append((f"{cid}.center", tuple(_uv(g["center"]))))
        elif e.kind == "arc":
            (cx, cy), r = _uv(g["center"]), float(g["radius"])
            a0, a1 = float(g["start_angle"]), float(g["end_angle"])
            points += [
                (f"{cid}.center", (cx, cy)),
                (f"{cid}.{first}", (cx + r * math.cos(a0), cy + r * math.sin(a0))),
                (f"{cid}.{last}", (cx + r * math.cos(a1), cy + r * math.sin(a1))),
            ]
    return points


def _join_free_ends(
    ctx: Context, name: str, drawable: list[SketchEntity], points: list[_Point]
) -> list[_Point]:
    """Join the ends of the conics and splines to the points they meet, and give those ends.

    The engine joins the lines and arcs it draws to what is already there, and not these: left apart, an
    outline that runs through one opens as soon as the rest of it moves.
    """
    own = {cid for e in drawable if e.kind not in ("line", "circle", "arc") for cid in ctx.curve_ids[e.id]}
    if not own:
        return []
    out: list[_Point] = []
    for curve in ctx.engine.query("sketch.inspect", {"sketch": name})["curves"]:
        if curve["id"] not in own:
            continue
        for end in ("start", "end"):
            point, at = curve.get(end), curve.get(f"{end}_at")
            if not point or not at:
                continue
            met = _point_at(points + out, tuple(at))
            if met is None:
                out.append((point, tuple(at)))
            elif met.id != point:
                _constrain(ctx, "coincident", "sketch.constraint.coincident", {"a": point, "b": met.id})
    return out


def _centre(sketch: Sketch, points: list[_Point], e: SketchEntity) -> str | None:
    """The point of the drawn sketch an ellipse's centre is, or None when nothing brings one there.

    The sketch's origin is one only where the file ties a point of that place to it: an ellipse that
    happens to be drawn about the origin is free to leave it.
    """
    at = tuple(_uv(e.geometry["center"]))
    here = {
        p.id
        for p in sketch.entities
        if p.kind == "point" and (place := _place_of(p)) and math.dist(place, at) <= POINT_TOLERANCE
    }
    for c in sketch.constraints:
        loci = c.definition.get("loci") if c.kind == "coincident_loci" else None
        named = [locus for locus in loci or [] if isinstance(locus, dict)]
        if any(n.get("frame") == "origin" for n in named) and any(n.get("entity") in here for n in named):
            return "origin"
    found = _point_at([p for p in points if p[0] != "origin"], at)
    return found.id if found is not None else None


def _named_points(sketch: Sketch) -> list[SketchEntity]:
    """The point entities a constraint or a dimension of this sketch names, in the file's order."""
    named: set[str] = set()

    def read(value: object) -> None:
        if isinstance(value, str):
            named.add(value)
        elif isinstance(value, dict):
            for part in value.values():
                read(part)
        elif isinstance(value, list):
            for part in value:
                read(part)

    for record in (*sketch.constraints, *sketch.typed_dimensions):
        read(record.definition)
    return [e for e in sketch.entities if e.kind == "point" and e.id in named]


def _place_of(point: SketchEntity) -> tuple[float, float] | None:
    position = point.geometry.get("position") if isinstance(point.geometry, dict) else None
    if not isinstance(position, dict):
        return None
    u, v = _number(position.get("u")), _number(position.get("v"))
    return None if u is None or v is None else (u, v)


def _draw_points(ctx: Context, sketch: Sketch, frame: Frame, points: list[_Point]) -> list[_Point]:
    """Draw the points the sketch's constraints or dimensions name that no drawn curve brings.

    A point of its own (the middle of a rectangle, a corner a sketch fillet cut away) is nothing to
    draw until something is held to it, and then what hangs on it is lost without it. One Fusion projects
    stays where its source is, so it is linked to that vertex or fixed, even where a curve of the
    sketch has a point too: it is what holds the curve there.
    """
    out: list[_Point] = []
    for e in _named_points(sketch):
        at = _place_of(e)
        if at is None:
            continue
        met = _point_at(points + out, at)
        if not e.derived:
            if met is None:
                drawn = ctx.engine.execute("sketch.point", {"point": list(at), "connect": False})["point"]
                out.append((drawn, at))
            continue
        held = link_point(ctx, frame, at, e.source)
        if held is None:
            held = ctx.engine.execute("sketch.point", {"point": list(at), "connect": False})["point"]
            _constrain(ctx, "fixed", "sketch.constraint.fix", {"entities": [held]})
        if met is None:
            out.append((held, at))
        else:
            _constrain(ctx, "coincident", "sketch.constraint.coincident", {"a": met.id, "b": held})
    return out


@dataclass
class _Ref:
    """One entity a dimension measures, as SolidCraft names it: a point and where, or a curve."""

    id: str
    at: tuple[float, float] | None = None  # a point's position
    entity: SketchEntity | None = None  # a curve's record
    note: str = ""  # why the point chosen was a choice, when it was one


def _point_at(points: list[_Point], at: tuple[float, float]) -> _Ref | None:
    """The engine point at this place, chosen the same way every time, or None when there is none.

    Several of SolidCraft's points share a place wherever curves meet; the engine has joined them
    (`JOINED`), so any is the same point and the first is taken — the origin before any curve's, then
    in drawing order. Points that are near but not joined are a real choice, and `note` says so.
    """
    near = [(name, p) for name, p in points if math.dist(p, at) <= POINT_TOLERANCE]
    if not near:
        return None
    name, where = near[0]
    apart = [other for other, p in near[1:] if math.dist(p, where) > JOINED]
    note = (
        f"{len(apart) + 1} points of the drawn sketch near ({at[0]:.4g}, {at[1]:.4g}), took {name}"
        if apart
        else ""
    )
    return _Ref(name, where, note=note)


def _resolve(ctx: Context, by_id: dict[str, SketchEntity], points: list[_Point], ref: object) -> _Ref:
    """The SolidCraft point or curve a dimension's entity is, or `_Skipped` saying why there is none."""
    if isinstance(ref, dict):
        if ref.get("kind") == "frame" and ref.get("frame") == "origin":
            return _Ref("origin", (0.0, 0.0))
        if ref.get("kind") not in (None, "entity"):
            raise _Skipped("it measures a locus this converter does not read", f"a {ref.get('kind')} locus")
        ref = ref.get("entity")
    entity = by_id.get(ref) if isinstance(ref, str) else None
    if entity is None:
        raise _Skipped("an entity it measures is not in the sketch")
    if entity.kind == "point":
        at = _place_of(entity)
        found = _point_at(points, at) if at is not None else None
        if found is None:
            raise _Skipped(
                "a point it measures is not one SolidCraft drew",
                f"no point of the drawn sketch at {at}" if at is not None else "",
            )
        return found
    cid, why = _one_curve(ctx, entity.id)
    if cid is None:
        raise _Skipped("an entity it measures is not drawn as one curve", f"its {entity.kind} {why}")
    return _Ref(cid, entity=entity)


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _line_angle(e: SketchEntity) -> float:
    (x0, y0), (x1, y1) = _uv(e.geometry["start"]), _uv(e.geometry["end"])
    return math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180.0


def _parallel(a: SketchEntity, b: SketchEntity) -> bool | None:
    """Whether two drawn lines are parallel (`PARALLEL_TOLERANCE`), or None when one has no length."""
    (ax0, ay0), (ax1, ay1) = _uv(a.geometry["start"]), _uv(a.geometry["end"])
    (bx0, by0), (bx1, by1) = _uv(b.geometry["start"]), _uv(b.geometry["end"])
    la, lb = math.dist((ax0, ay0), (ax1, ay1)), math.dist((bx0, by0), (bx1, by1))
    if la == 0.0 or lb == 0.0:
        return None
    sine = abs((ax1 - ax0) * (by1 - by0) - (ay1 - ay0) * (bx1 - bx0)) / (la * lb)
    return sine <= PARALLEL_TOLERANCE


def _off_line(line: SketchEntity, at: tuple[float, float] | list[float]) -> float | None:
    """How far a point sits from the infinite line through this drawn line, or None if it has no length."""
    (x0, y0), (x1, y1) = _uv(line.geometry["start"]), _uv(line.geometry["end"])
    length = math.dist((x0, y0), (x1, y1))
    if length == 0.0:
        return None
    px, py = at
    return abs((x1 - x0) * (y0 - py) - (x0 - px) * (y1 - y0)) / length


def _off_curve(curve: SketchEntity, at: tuple[float, float]) -> float | None:
    """How far a point sits from a line carried on past its ends, or from a circle, or None."""
    if curve.kind == "line":
        return _off_line(curve, at)
    if curve.kind in ("circle", "arc"):
        return abs(math.dist(_uv(curve.geometry["center"]), at) - float(curve.geometry["radius"]))
    return None


def _measures(kind: str, refs: list[_Ref]) -> list[float] | None:
    """What the drawn sketch measures for this dimension, or None when this does not compute it.

    A list because an angle between two lines reads two ways, the acute and its supplement, and the
    engine takes whichever the value is nearer. A distance between two lines is the gap between them
    only when they are parallel; two lines that are not have no one distance, and this says None.
    """
    points = [r.at for r in refs if r.at is not None]
    curves = [r.entity for r in refs if r.entity is not None]
    if kind in ("horizontal", "vertical") and len(points) == 2:
        axis = 0 if kind == "horizontal" else 1
        return [abs(points[1][axis] - points[0][axis])]
    if kind == "distance" and len(points) == 2:
        return [math.dist(*points)]
    if kind == "distance" and len(points) == 1 and len(curves) == 1 and curves[0].kind == "line":
        off = _off_line(curves[0], points[0])
        return None if off is None else [off]
    if kind == "distance" and len(curves) == 2 and all(c.kind == "line" for c in curves):
        if not _parallel(*curves):
            return None
        off = _off_line(curves[0], _uv(curves[1].geometry["start"]))
        return None if off is None else [off]
    if kind == "distance" and len(curves) == 2 and all(c.kind in ("circle", "arc") for c in curves):
        # Between two circles the engine reads the gap from edge to edge; about one centre, that is the
        # difference of the radii, which is what Fusion's dimension between concentric circles is.
        if math.dist(*(_uv(c.geometry["center"]) for c in curves)) > POINT_TOLERANCE:
            return None
        return [abs(float(curves[0].geometry["radius"]) - float(curves[1].geometry["radius"]))]
    if kind in ("diameter", "radius") and len(curves) == 1 and curves[0].kind in ("circle", "arc"):
        radius = float(curves[0].geometry["radius"])
        return [2.0 * radius if kind == "diameter" else radius]
    if kind == "length" and len(curves) == 1 and curves[0].kind == "line":
        return [_size(curves[0])]
    if kind == "angle" and len(curves) == 2 and all(c.kind == "line" for c in curves):
        between = abs(_line_angle(curves[0]) - _line_angle(curves[1])) % 180.0
        return [between, 180.0 - between]
    return None


def _checked(ctx: Context, name: str, kind: str, refs: list[_Ref]) -> str:
    """The expression a dimension is given, once the drawn sketch is seen to measure its parameter's value.

    Nothing is sent without this: a driving dimension that disagrees with the drawing would move it,
    and a parameter of the file holds what Fusion solved, so a disagreement says the entities were read
    wrong. A dimension it cannot check is skipped, never sent on trust: its parameter has no computed
    value (as `params.follows` keeps the number then), or `_measures` does not compute what it measures
    — two lines that are not parallel among them, which have no one distance. A negative value is
    handed with its sign turned (`params.negated`), as a feature's distance is: what is measured is a
    size.
    """
    ids = [r.id for r in refs]
    if len(set(ids)) != len(ids):
        raise _Skipped("both ends are the same point of the drawn sketch", f"both ends are {ids[0]}")
    computed = ctx.param_values.get(name)
    unit = "deg" if kind == "angle" else "mm"
    if computed is None:
        raise _Skipped(
            "its parameter has no value to check the drawn sketch against",
            f"the engine computed no value for {name}, so {'/'.join(ids)} cannot be checked against it",
        )
    value, got = computed
    if got != unit:
        raise _Skipped(
            "its parameter is not the quantity it measures",
            f"the parameter is in {got or 'no unit'}, not {unit}",
        )
    expected = _measures(kind, refs)
    if expected is None:
        lines = [r.entity for r in refs if r.entity is not None and r.entity.kind == "line"]
        if kind == "distance" and len(lines) == 2 and len(refs) == 2 and _parallel(*lines) is False:
            raise _Skipped(
                "the two lines it measures between are not parallel",
                f"{'/'.join(ids)} are not parallel in the drawn sketch, so no one distance between them "
                "can be checked against the parameter",
            )
        kinds = "/".join(r.entity.kind if r.entity is not None else "point" for r in refs)
        raise _Skipped(
            "the converter cannot check what the drawn sketch measures for it",
            f"a {kind} between {kinds} is not measured here, so it is not sent unchecked",
        )
    if not any(abs(abs(value) - x) <= MEASURE_TOLERANCE * max(1.0, x) for x in expected):
        raise _Skipped(
            "the drawn sketch does not measure the parameter's value",
            f"{'/'.join(ids)} measure {expected[0]:.6g} {unit}, the parameter is {value:.6g} {unit}",
        )
    expression = ctx.param_names[name]
    return negated(expression) if value < 0 else expression


def _refused(kind: str, refs: list[_Ref], exc: CommandRefused) -> _Skipped:
    """Why the engine refused a dimension this converter checked, said plainly where it is known."""
    lines = [r.entity for r in refs if r.entity is not None and r.entity.kind == "line"]
    if kind == "distance" and len(lines) == 2 and "expected an angle" in exc.message:
        # Measured on `corpus-08.f3z`'s `d58`: two lines parallel in the file
        # (u = 27.5 and u = 10, both vertical), but the engine's own copy of one of them had an end
        # nudged 1.5e-7 mm by its solver, so to the engine they are not parallel and a distance
        # between them is an angle. Refused, so nothing moves; said so rather than as a bare refusal.
        return _Skipped(
            "SolidCraft does not read the two lines as parallel",
            f"{'/'.join(r.id for r in refs)} are parallel in the file, but SolidCraft's drawing of them "
            f"is not exactly, so it takes a distance between them for an angle: {exc.message}",
        )
    return _Skipped("refused by SolidCraft", exc.message)


def _place(placed: _Placed, kind: str, refs: list[_Ref]) -> None:
    """Record what a dimension now holds, so no curve or pair of points gets a second one."""
    ids = [r.id for r in refs]
    for r in refs:
        if r.entity is not None and len(refs) == 1:
            placed.curves.add(r.id)
    if len(refs) == 2:
        placed.pairs.add((kind, frozenset(ids)))


def _apply(
    ctx: Context,
    name: str,
    kind: str,
    refs: list[_Ref],
    placed: _Placed,
    tally: DimensionTally,
    driven: bool = False,
) -> list[str]:
    """Apply one dimension to these entities with its parameter, once `_checked` passes it.

    One Fusion only measures with (`driven`) is placed the same way here. Made to drive, it would take
    the place of the one that does, and the two would conflict at the first change.
    """
    ids = [r.id for r in refs]
    expression = _checked(ctx, name, kind, refs)
    params = {"entities": ids, "type": kind}
    params |= {"driven": True} if driven else {"value": expression, "if_redundant": "driven"}
    try:
        out = _send(ctx, "sketch.dimension", params)
    except CommandRefused as exc:
        raise _refused(kind, refs, exc) from None
    _place(placed, kind, refs)
    if driven:
        tally.reference += 1
        return []
    if isinstance(out, dict) and (out.get("redundant") or out.get("driven")):
        tally.reference += 1
        by = ", ".join(out.get("determined_by") or []) or "its constraints"
        return [
            f"dimension {name} placed as a reference on {'/'.join(ids)}: the sketch already determines it ({by})"
        ]
    tally.applied += 1
    if isinstance(out, dict) and out.get("param"):
        tally.placed.setdefault(name, []).append(out["param"])
    return []


def _reference(
    ctx: Context, name: str, kind: str, refs: list[_Ref], placed: _Placed, tally: DimensionTally, why: str
) -> list[str]:
    """Place a dimension whose place was guessed as a reference, without its parameter: `ambiguous`.

    A place found by its value, not by the entities the file says it measures, is a coincidence of
    value: right today, but a parameter change would move whichever place was guessed, not the one
    Fusion dimensioned. So it measures and never drives (`driven: true`, no `value`), and the report
    counts it apart from the dimensions that arrived by what they measure.
    """
    ids = [r.id for r in refs]
    if len(set(ids)) != len(ids):
        raise _Skipped("both ends are the same point of the drawn sketch", f"both ends are {ids[0]}")
    try:
        ctx.engine.execute("sketch.dimension", {"entities": ids, "type": kind, "driven": True})
    except CommandRefused as exc:
        raise _refused(kind, refs, exc) from None
    _place(placed, kind, refs)
    tally.ambiguous += 1
    said = (
        f"ambiguous dimension {name}: {why}; placed on {'/'.join(ids)} as a reference without its "
        "parameter, so it measures and does not drive"
    )
    return [said]


def _offset(
    ctx: Context, by_id: dict[str, SketchEntity], d, placed: _Placed, tally: DimensionTally
) -> list[str]:
    """An offset of a chain of curves: each curve beside its source, all at the one parameter's distance.

    The engine has no such relation between curves already drawn, and it is the sum of what it has: two
    lines parallel and that far apart, two arcs about one centre with that much between their radii.
    """
    curves = [
        tuple(_resolve(ctx, by_id, [], pair.get(side)) for side in ("source", "result"))
        for pair in d.definition.get("pairs") or []
    ]
    if not curves:
        raise _Skipped("the file does not say what it measures")
    for refs in curves:  # all checked before the first is sent: half an offset is not one
        _checked(ctx, d.parameter, "distance", list(refs))
    applied, measured, said, repeated = tally.applied, tally.reference, [], []
    for source, result in curves:
        kind = "parallel" if source.entity.kind == "line" else "concentric"
        said += _constrain(ctx, kind, _PAIRED[kind], {"a": source.id, "b": result.id})
        repeated += _apply(ctx, d.parameter, "distance", [source, result], placed, tally, d.driven)
    # One dimension of Fusion's, however many here: once one drives, the corners can settle the others.
    if tally.applied > applied:
        tally.applied, tally.reference = applied + 1, measured
        return said
    tally.reference = measured + 1
    return said + repeated


def _made_parallel(ctx: Context, points: list[_Point], refs: list[_Ref]) -> list[_Ref]:
    """What a distance between two lines measures, where they are parallel only to the file's rounding.

    A distance between two lines says they are parallel, and the engine takes one between lines that are
    not, to the last digit, for an angle. So they are held parallel and the distance is measured from an
    end of the second, where both its ends are that far from the first to what a dimension is checked to
    (`MEASURE_TOLERANCE`); lines farther out are left for `_checked` to refuse.
    """
    lines = [r.entity for r in refs if r.entity is not None and r.entity.kind == "line"]
    if len(lines) != 2 or _parallel(*lines) is not False:
        return refs
    off = [_off_line(lines[0], _uv(lines[1].geometry[end])) for end in ("start", "end")]
    if None in off or abs(off[0] - off[1]) > MEASURE_TOLERANCE * max(1.0, *off):
        return refs
    end = _point_at(points, tuple(_uv(lines[1].geometry["start"])))
    if end is None or _constrain(ctx, "parallel", _PAIRED["parallel"], {"a": refs[0].id, "b": refs[1].id}):
        return refs
    return [end, refs[0]]


def _typed(
    ctx: Context, sketch: Sketch, dims: list, points: list[_Point], placed: _Placed, tally
) -> list[str]:
    """Apply one parameter's typed dimension: its records in order, until one is applied.

    A parameter can have more than one record — an annotation and a pair for the same distance, an
    angle typed beside an untyped `native` — and is applied once. The supported records are tried
    first; what the warning says, when none applies, is why the first of them did not.

    A `repeated_*` record lists every entity of that size and does not say which one Fusion's
    dimension is on. With one of them left undimensioned that one is it, and it drives; with more,
    picking one is picking by drawing order, so it is placed as a reference on the first
    (`_reference`, counted `ambiguous`) — measured on `corpus-05`, whose `d3` and `d5` list
    four lines each and used to drive whichever came first.
    """
    name = dims[0].parameter
    by_id = {e.id: e for e in sketch.entities}
    # An offset with the whole chain first: a distance beside it is only one of its curves.
    ordered = sorted(
        dims, key=lambda d: (d.kind != "offset", -len(d.definition.get("pairs") or []), d.kind not in _TYPES)
    )
    reasons: list[_Skipped] = []
    for d in ordered:
        try:
            if d.kind == "offset":
                return _offset(ctx, by_id, d, placed, tally)
            kind = _TYPES.get(d.kind)
            if kind is None:
                raise _Skipped(f"{d.kind} dimension is not rebuilt yet")
            defn = d.definition
            note = ""
            if d.kind.startswith("repeated_"):
                listed = defn.get("entities") if isinstance(defn.get("entities"), list) else []
                refs = [_resolve(ctx, by_id, points, x) for x in listed]
                free = [r for r in refs if r.id not in placed.curves]
                if not free:
                    raise _Skipped("every entity it lists already carries a dimension")
                if len(free) > 1:
                    # Checked all the same: a reference that does not measure the value is no
                    # place of this dimension at all.
                    _checked(ctx, name, kind, free[:1])
                    why = (
                        f"the file lists {len(listed)} entities of that size for it ({d.kind}) and "
                        f"{len(free)} carry no dimension yet, so which one Fusion dimensioned is not known"
                    )
                    return _reference(ctx, name, kind, free[:1], placed, tally, why)
                refs = free
            elif d.kind in ("major_axis", "minor_axis"):
                refs = _axis(by_id, points, defn.get("entity"), d.kind == "major_axis")
            else:
                if d.kind in ("diameter", "radius"):
                    listed = [defn.get("entity")]
                elif d.kind == "distance":
                    listed = defn.get("entities") if isinstance(defn.get("entities"), list) else []
                else:
                    listed = [defn.get("first"), defn.get("second")]
                if len(listed) != (1 if d.kind in ("diameter", "radius") else 2):
                    raise _Skipped("the file does not say what it measures")
                refs = [_resolve(ctx, by_id, points, x) for x in listed]
                note = "; ".join(r.note for r in refs if r.note)
            if kind == "distance":
                refs = _made_parallel(ctx, points, refs)
            said = _apply(ctx, name, kind, refs, placed, tally, any(d.driven for d in dims))
        except _Skipped as why:
            reasons.append(why)
            continue
        if note:
            said = [*said, f"ambiguous dimension {name} ({d.kind}): {note}"]
        return said
    first = next((r for r, d in zip(reasons, ordered) if d.kind in _TYPES), reasons[0])
    tally.skipped[first.reason] += 1
    return [f"dimension {name} ({ordered[0].kind}) skipped: {first.detail}"]


def _axis(by_id: dict[str, SketchEntity], points: list[_Point], entity: str, major: bool) -> list[_Ref]:
    """The two points of the drawn sketch at the ends of one axis of an arc of an ellipse."""
    e = by_id.get(entity)
    found = [_point_at(points, at) for at in axis_ends(e, major)] if e is not None and quarters(e) else []
    if len(found) != 2 or None in found:
        raise _Skipped("the arc of the ellipse it measures does not reach both ends of that axis")
    return found


def _fallback_refs(
    ctx: Context, drawable: list[SketchEntity], points: list[_Point], placed: _Placed, kind: str, want: float
) -> tuple[list[list[_Ref]], str]:
    """Where a dimension only ezf3d sees could go: every place of the drawn sketch that measures `want`.

    The value is all ezf3d gives, so this is matching, not reading. A linear dimension is first a line
    of that length, as it always was; with no such line, the pairs of points that far apart
    horizontally or vertically — the dimensions Fusion draws most — the ones on one horizontal or
    vertical line first. The caller places a pair as a reference only (`_reference`), however many fit.
    """
    curves = [e for e in drawable if _one_curve(ctx, e.id)[0] is not None]
    if kind in ("diameter", "radius", "length"):
        kinds = ("line",) if kind == "length" else ("circle", "arc")
        size = want / 2.0 if kind == "diameter" else want
        found = [
            [_Ref(cid, entity=e)]
            for e in curves
            if e.kind in kinds
            and (cid := _one_curve(ctx, e.id)[0]) not in placed.curves
            and (got := _size(e)) is not None
            and abs(got - size) < POINT_TOLERANCE
        ]
        if found or kind != "length":
            return found, kind
        unique: list[_Point] = []
        for name, at in points:
            if all(math.dist(at, p) > JOINED for _, p in unique):
                unique.append((name, at))
        pairs: list[tuple[int, str, list[_Ref]]] = []
        for i, (a, pa) in enumerate(unique):
            for b, pb in unique[i + 1 :]:
                for axis, along in ((0, "horizontal"), (1, "vertical")):
                    if (
                        abs(abs(pb[axis] - pa[axis]) - want) <= POINT_TOLERANCE
                        and (along, frozenset((a, b))) not in placed.pairs
                    ):
                        level = 0 if abs(pb[1 - axis] - pa[1 - axis]) <= JOINED else 1
                        pairs.append((level, along, [_Ref(a, pa), _Ref(b, pb)]))
        pairs.sort(key=lambda x: x[0])  # stable: drawing order within a level
        if not pairs:
            return [], kind
        along = pairs[0][1]
        return [refs for _level, how, refs in pairs if how == along], along
    if kind == "angle":
        lines = [e for e in curves if e.kind == "line" and e.geometry.get("start") != e.geometry.get("end")]
        found = []
        for i, a in enumerate(lines):
            for b in lines[i + 1 :]:
                refs = [_Ref(_one_curve(ctx, a.id)[0], entity=a), _Ref(_one_curve(ctx, b.id)[0], entity=b)]
                if ("angle", frozenset(r.id for r in refs)) in placed.pairs:
                    continue
                if any(
                    abs(want - x) <= MEASURE_TOLERANCE * max(1.0, x) for x in _measures("angle", refs) or []
                ):
                    found.append(refs)
        return found, kind
    return [], kind


def _dimension(
    ctx: Context,
    drawable: list[SketchEntity],
    points: list[_Point],
    placed: _Placed,
    p,
    tally: DimensionTally,
) -> list[str]:
    """Apply a dimension only ezf3d sees, by its value: the fallback for what cadmpeg does not type.

    Their parameter is not in cadmpeg's list or has no typed record, so the value and the role are all
    there is to go on: `corpus-03`'s `docklength` and `dockphoneheight`, `corpus-04`'s `d5` and
    `d6`, among others. A line or circle of that size drives with the parameter, as in 0.4.1. A pair —
    two points that far apart, two lines at that angle — is a coincidence of value that names no
    entity: `dockphoneheight` fits three pairs of points, and the first in drawing order used to drive.
    So a pair is placed as a reference without the parameter, counted `ambiguous`, one fit or many.
    """
    role = p.role.lower()
    if p.name not in ctx.param_names:
        tally.skipped["its parameter is not in the design"] += 1
        return [f"dimension {p.name} ({p.role}) skipped: its parameter is not in the design"]
    if role.startswith("angular"):
        computed = ctx.param_values.get(p.name)
        if computed is None or computed[1] != "deg":
            tally.skipped["its parameter is not the quantity it measures"] += 1
            return [f"dimension {p.name} ({p.role}) skipped: no angle value"]
        kind, want = "angle", abs(computed[0])
    elif role.startswith(("diameter", "radius", "radial", "linear")):
        if p.value_mm is None:
            tally.skipped["its parameter is not the quantity it measures"] += 1
            return [f"dimension {p.name} ({p.role}) skipped: no length value"]
        kind = (
            "diameter"
            if role.startswith("diameter")
            else "radius"
            if role.startswith(("radius", "radial"))
            else "length"
        )
        want = abs(p.value_mm)
    else:
        tally.skipped["this kind of dimension is not rebuilt yet"] += 1
        return [f"dimension {p.name} ({p.role}) skipped: this kind of dimension is not supported yet"]
    candidates, kind = _fallback_refs(ctx, drawable, points, placed, kind, want)
    if not candidates:
        tally.skipped["unmatched: nothing in the drawn sketch measures its value"] += 1
        return [f"unmatched dimension {p.name} ({p.role} = {p.expression})"]
    refs = candidates[0]
    try:
        if len(refs) == 2:
            places = f"{len(candidates)} places" if len(candidates) > 1 else "one place"
            why = f"{p.role} = {p.expression} names no entity and matches {places} of that {kind} by value"
            return _reference(ctx, p.name, kind, refs, placed, tally, why)
        said = _apply(ctx, p.name, kind, refs, placed, tally)
    except _Skipped as why:
        tally.skipped[why.reason] += 1
        return [f"dimension {p.name} ({p.role}) skipped: {why.detail}"]
    if len(candidates) > 1:
        # Twins of the same size: the value is right, but it may drive a different place than in Fusion.
        note = f"{len(candidates)} places of that {kind}, applied to {'/'.join(r.id for r in refs)}"
        said = [*said, f"ambiguous dimension {p.name} ({p.role} = {p.expression}): {note}"]
    return said


def _dimensions(
    ctx: Context, sketch: Sketch, drawable: list[SketchEntity], points: list[_Point]
) -> tuple[list[str], DimensionTally]:
    """Apply this sketch's Fusion dimensions: the typed ones by entity, then the ones only ezf3d sees.

    No parameter is applied twice: one cadmpeg types anywhere in the design is never matched by value,
    whether its typed record applied or not.
    """
    tally = DimensionTally()
    warnings: list[str] = []
    placed = _Placed()
    groups: dict[str, list] = {}
    for d in sketch.typed_dimensions:
        if not d.parameter:
            tally.skipped["it names a parameter the file does not list"] += 1
            warnings.append(f"dimension ({d.kind}) skipped: it names a parameter the file does not list")
            continue
        if d.foreign:
            # The member's own table is not read, and the root's parameter of the same name is another one.
            tally.skipped[
                "its parameter belongs to a referenced document, whose parameters are not read"
            ] += 1
            warnings.append(
                f"dimension {d.parameter} ({d.kind}) skipped: its parameter belongs to a referenced "
                "document, whose parameters are not read"
            )
            continue
        groups.setdefault(d.parameter, []).append(d)
    for name, dims in groups.items():
        if name not in ctx.param_names:
            tally.skipped["its parameter is not in the design"] += 1
            warnings.append(f"dimension {name} ({dims[0].kind}) skipped: its parameter is not in the design")
            continue
        warnings += _typed(ctx, sketch, dims, points, placed, tally)
    typed = {d.parameter for s in ctx.design.sketches.values() for d in s.typed_dimensions if not d.foreign}
    heights = {e.geometry.get("height_param") for e in sketch.entities if e.kind == "text"}
    for p in sketch.dimensions:
        if p.name in typed:
            continue
        if _PATTERN_ROLE.match(p.role):
            # A sketch pattern's count or extent: a parameter of the sketch, not a dimension of it.
            tally.pattern_parameters += 1
            continue
        if p.name in heights:
            continue  # the text follows it already
        warnings += _dimension(ctx, drawable, points, placed, p, tally)
    return warnings, tally


def _draw_text(ctx: Context, e: SketchEntity) -> tuple[dict, list[str]]:
    """The live text (`sketch.text`) that covers the outline Fusion gives a text, and what to say of it.

    Fusion's height is that of a capital as drawn, SolidCraft's the font's nominal one, and each places
    a text by its own frame. So the text is drawn once apart, at the origin, at its own height and
    angle, and measured: the height is scaled and the text moved for its outline to be Fusion's. The
    height stays an expression over the parameter that drives it. An outline whose two sides do not
    scale alike is another font's, which is said and drawn all the same.
    """
    g = e.geometry
    if g.get("box") is None:
        raise Unsupported("the file gives this text no place (see convert --definitions)")
    # A text made before Fusion had layouts gives none: it stands by itself, as a framed one does.
    if g.get("layout") not in (None, "MultiLineTextDefinition") or g.get("flipped"):
        raise Unsupported(f"a text laid out as {g.get('layout')}, flipped: {bool(g.get('flipped'))}")
    if not g.get("text") or not g.get("height"):
        raise Unsupported("the file gives this text no words or no height")
    params = {
        "text": g["text"],
        "font": g.get("font") or "",
        "angle": f"{math.degrees(g.get('angle') or 0.0):.10g} deg",
        **{k: g[k] for k in ("bold", "italic", "align", "vertical_align") if g.get(k)},
    }
    height = named_length(ctx, g.get("height_param"), g["height"]) or f"{g['height']:.10g} mm"
    u0, v0, u1, v1 = g["box"]
    side = (u1 - u0, v1 - v0)

    def measured(font: str) -> fonts.Box:
        box = _text_box(ctx, {**params, "font": font, "height": height, "angle": "0 deg"})
        return _fusion_box(box, g.get("angle") or 0.0, from_baseline=any(map(str.isspace, g["text"])))

    params["font"], (low, high), warnings = fonts.drawn(params["font"], measured, side)
    wide, tall = high[0] - low[0], high[1] - low[1]
    scale, off = fonts.scaled((low, high), side)
    if off > fonts.OUTLINE_TOLERANCE:
        warnings.append(
            f"text {g['text']!r}: {params['font']} gives another outline here than in Fusion, "
            f"{wide * scale:.4g} x {tall * scale:.4g} mm against {u1 - u0:.4g} x {v1 - v0:.4g}"
        )
    centre = [(u0 + u1) / 2 - scale * (low[0] + high[0]) / 2, (v0 + v1) / 2 - scale * (low[1] + high[1]) / 2]
    return {**params, "height": f"{embedded(height)} * {scale:.9g}", "at": centre}, warnings


def _fusion_box(box: fonts.Box, angle: float, from_baseline: bool) -> fonts.Box:
    """The box Fusion gives a text whose outline has this one when it is level, about the same anchor.

    Fusion turns the box with the text and gives what holds it, which is more than the turned letters
    fill. A space has no outline but a place on the baseline, which the box then reaches.
    """
    (x0, y0), (x1, y1) = box
    y0 = min(y0, 0.0) if from_baseline else y0
    c, s = math.cos(angle), math.sin(angle)
    corners = [(c * x - s * y, s * x + c * y) for x in (x0, x1) for y in (y0, y1)]
    return [min(p[i] for p in corners) for i in range(2)], [max(p[i] for p in corners) for i in range(2)]


def _text_box(ctx: Context, params: dict) -> tuple[list[float], list[float]]:
    """The corners of a text's outline drawn with its anchor at the origin, measured and undone."""
    with rolled_back(ctx.engine, ctx.engine.undo_depth()):
        name = "f3d2solidcraft trial"
        ctx.engine.execute("sketch.create", {"plane": "XY", "name": name})
        ctx.engine.execute("sketch.text", {**params, "at": [0, 0]})
        ctx.engine.execute("sketch.finish", {})
        out = ctx.engine.execute(
            "solid.extrude", {"sketch": name, "distance": "1 mm", "operation": "new", "name": name}
        )
        boxes = [b["bbox"] for b in ctx.engine.body_readings(out["created_bodies"])]
    return (
        [min(b["min"][i] for b in boxes) for i in range(2)],
        [max(b["max"][i] for b in boxes) for i in range(2)],
    )


def _name(feature: Feature, ctx: Context) -> str:
    """The name to create this sketch under: the one Fusion shows, made unique.

    What the designer sees in Fusion's browser is the **feature's** label (`Boceto 1`, `Sketch 3`),
    not the sketch record's `name`, which is an internal id (`0_230861`) — spec section 72 measured
    that and ruled it out. Without a name the engine numbers its own `Sketch1`, `Sketch2`, so the
    file's own names were simply lost.

    Unique because the engine does not insist: asked for `Sketch 1` twice it answers `Sketch 1`
    twice, and `engine_profiles` finds a sketch **by name**, so a repeat would have a later feature
    read the wrong sketch's regions. Fusion does repeat them — `Caja parametrica v2` has `Sketch 1`
    and `Sketch 3` twice over, one per configuration — so the second gets ` (2)`, which is how
    cadmpeg numbers a repeated body name too.
    """
    taken = set(ctx.sketch_names.values())
    if feature.name not in taken:
        return feature.name
    return next(
        f"{feature.name} ({n})" for n in range(2, len(taken) + 3) if f"{feature.name} ({n})" not in taken
    )


def _constraints(ctx: Context, sketch: Sketch, points: list[_Point]) -> list[str]:
    warnings: list[str] = []
    for c in sketch.constraints:
        if c.kind in ("horizontal", "vertical"):
            cid, why = _one_curve(ctx, c.definition.get("entity", ""))
            if cid is None:
                warnings.append(f"constraint {c.kind} skipped: entity {why}")
                continue
            command = "sketch.constraint.horizontal_vertical"
            warnings += _constrain(ctx, c.kind, command, {"line": cid, "mode": c.kind})
        elif c.kind in _PAIRED:
            warnings += _paired(ctx, c)
        elif c.kind in _ON_POINTS:
            warnings += _ON_POINTS[c.kind](ctx, sketch, points, c)
        elif c.kind == "equal_many":
            warnings += _equal_many(ctx, c)
        elif c.kind not in KINDS:  # a pattern was made with the curves it repeats
            warnings.append(f"constraint {c.kind} not supported yet")
    return warnings


def _hold(
    ctx: Context, sketch: Sketch, name: str, drawable: list[SketchEntity], points: list[_Point]
) -> tuple[list[str], DimensionTally]:
    """Apply the sketch's constraints and dimensions, and leave its curves where the file has them.

    They describe a sketch already solved, so none of them can move it: one that does was read wrong or
    finds the engine's solver another solution. All are sent, then the sketch is looked at once. If it
    has moved they are taken back and sent again one by one, and the ones that move it are left out.
    """

    def drawn() -> dict:
        return ctx.engine.query("sketch.inspect", {"sketch": name})

    def moved() -> bool:
        there = {c["id"]: c for c in drawn()["curves"]}
        single = [(e, ctx.curve_ids[e.id]) for e in drawable if e.kind in ("line", "arc", "circle")]
        return any(len(ids) == 1 and not is_drawn(e, there[ids[0]], MOVED) for e, ids in single)

    def apply() -> tuple[list[str], DimensionTally]:
        said = _constraints(ctx, sketch, points)
        dimensions, tally = _dimensions(ctx, sketch, drawable, points)
        return said + dimensions, tally

    before = len(drawn()["constraints"])
    said, tally = apply()
    if not moved():
        return said, tally
    while len(drawn()["constraints"]) > before:
        ctx.engine.undo()
    ctx.sketch_moved = moved
    try:
        return apply()
    finally:
        ctx.sketch_moved = None


def build_sketch(sketch: Sketch, name: str | None, ctx: Context) -> list[str]:
    """Draw one sketch record under `name`, register it, and return its warnings.

    Split out of `map_sketch` because a sketch does not need a feature to be buildable: the record
    carries the plane, the curves and the constraints, and the feature only ever supplied the
    *name*. The 22 sketches of the corpus that no feature names (`replay._unnamed_sketches`) are
    built through here with `name=None`.

    `name=None` leaves the key out of `sketch.create` rather than sending a null, so the engine
    applies its own numbering — `Sketch1`, no space. That is the honest outcome where the file
    offers no name at all: spec section 72 measured that the sketch record's own `name` is an
    internal id (`0_1139`), and section 74 made the space the mark of a name the file really gave.
    """
    if sketch.frame is None:
        raise Unsupported("sketch has no resolved placement")
    warnings: list[str] = []
    wanted = [e for e in sketch.entities if e.kind != "point"]
    # An entity whose kind this converter cannot draw used to take the whole sketch with it, and on
    # the corpus's 101 sketches exactly one is lost that way: a `text` entity costs the other ten of
    # its sketch. So each entity is asked on its own and the ones that answer are drawn. What is left
    # out is named, one warning each, and the sketch goes into `ctx.partial_sketches` so no feature
    # builds a body from a profile with a piece missing (spec section 87).
    drawable, per_entity = [], []
    texts: list[tuple[SketchEntity, dict]] = []
    for entity in wanted:
        if entity.kind == "text":
            try:
                text, said = _draw_text(ctx, entity)
            except (Unsupported, CommandRefused) as exc:
                refused = "refused by SolidCraft: " if isinstance(exc, CommandRefused) else ""
                words = entity.geometry.get("text")
                warnings.append(f"the text {words!r} is not in this sketch: {refused}{exc}")
                continue
            warnings += said
            texts.append((entity, text))
            continue
        try:
            per_entity.append(_draw(entity))
        except (Unsupported, UnsupportedGeometry) as exc:
            # Geometry this reader cannot turn into commands is a gap in the converter, not a bug in
            # it: reported as an internal mapper error it read as if the mapper had crashed.
            warnings.append(f"{entity.kind} {entity.id.rsplit('/', 1)[-1]} is not in this sketch: {exc}")
            continue
        drawable.append(entity)
    if wanted and not drawable and not texts:
        # Every entity refused, so there is no sketch to draw — as against a sketch that simply has
        # no curves, which several of the corpus's do (points only) and which builds empty and
        # `exact` as it always did. Guarding on `not drawable` alone took three of those down.
        raise Unsupported(f"none of the {len(wanted)} entities of this sketch can be drawn: {warnings[0]}")
    # The plane where the design really has it: the file states it in the holding component's
    # coordinates and an explicit plane reaches the engine in the world's (spec section 102).
    holder = holder_of(ctx, sketch.id)
    frame = placed_frame(ctx, holder, sketch.frame) if holder is not None else sketch.frame
    plane = turned_plane(ctx, sketch, frame, warnings)
    if plane is None:
        plane = followed(ctx, sketch, plane_spec(frame), frame.normal, warnings)
    params = {"plane": plane}
    if name is not None:
        params["name"] = name
    created = ctx.engine.execute("sketch.create", params)
    linked, said = link_projected(ctx, sketch.id, frame, [e for e in drawable if e.derived])
    warnings += said
    ctx.curve_ids.update(linked)
    # What a pattern makes is not drawn: its copies come from its seeds, once those are there.
    by_id = {e.id: e for e in sketch.entities}
    patterns = [c for c in sketch.constraints if c.kind in KINDS]
    copied = set().union(*(copies(c) for c in patterns)) - linked.keys()
    waiting = [(e, cmds) for e, cmds in zip(drawable, per_entity) if e.id not in linked]
    drawn = [(e, cmds) for e, cmds in waiting if e.id not in copied]
    # One round trip for every curve that is drawn; a refusal is the caller's, who rolls the sketch back.
    commands = [cmd for _, cmds in drawn for cmd in cmds]
    commands += [{"command": "sketch.text", "params": text} for _, text in texts]
    results = ctx.engine.batch(commands) if commands else []
    for e, cmds in drawn:
        outs, results = results[: len(cmds)], results[len(cmds) :]
        ctx.curve_ids[e.id] = tuple(out["created"]["curves"][0] for out in outs)
    for c in patterns:
        why = make_pattern(ctx, created["name"], c, by_id)
        if why is None:
            continue
        warnings.append(f"constraint {c.kind} not applied, its copies are drawn as they are: {why}")
        for e, cmds in waiting:
            if e.id in copies(c) and e.id not in ctx.curve_ids:
                outs = ctx.engine.batch(cmds)
                ctx.curve_ids[e.id] = tuple(out["created"]["curves"][0] for out in outs)
    for e, cmds in waiting:
        if len(cmds) > 1:
            warnings.append(
                f"{e.kind} {e.id.rsplit('/', 1)[-1]} drawn as {len(cmds)} Bézier segments "
                f"({', '.join(ctx.curve_ids[e.id])}): its interior knots are not evenly spaced, "
                f"which is the same curve but not one curve"
            )
        # A construction curve the command can carry the flag for is drawn as one; the warning is
        # for the kinds whose command takes no `construction`, which is the splines and the conic.
        # Measured over the corpus and the files sent so far: **63 construction lines** and **2
        # construction circles** — one in `corpus-03` and one in `corpus-13.f3d` — and no
        # construction arc. A construction curve drawn as normal geometry is not cosmetic: it takes
        # part in the regions the engine finds, which is what an extrude's profile is matched against
        # (spec section 94).
        if e.construction and e.kind not in ("line", "circle", "arc"):
            drawn = ", ".join(ctx.curve_ids[e.id])
            warnings.append(f"construction {e.kind} {drawn} drawn as normal geometry")
    for (e, text), out in zip(texts, results):
        ctx.curve_ids[e.id] = tuple(out["created"]["curves"])
        warnings.append(f"text {text['text']!r} drawn live in {text['font']}, {text['height']}")
    warnings += _fix_derived(ctx, [e for e in drawable if e.id not in linked])
    placed_by_engine = [e for e in drawable if e.id in linked or e.id in copied]
    turned = _turned(ctx, created["name"], placed_by_engine) if placed_by_engine else set()
    points = _engine_points(ctx, sketch, turned)
    points += _join_free_ends(ctx, created["name"], drawable, points)
    for e in drawable:
        if quarters(e) and not e.derived and e.id not in copied:
            points += hold_axes(ctx, created["name"], e, _centre(sketch, points, e))
    points += _draw_points(ctx, sketch, frame, points)
    said, tally = _hold(ctx, sketch, created["name"], drawable, points)
    warnings += said
    finished = ctx.engine.execute("sketch.finish", {})
    found = finished["profiles"]
    # SolidCraft counts closed regions, Fusion lists loops; crossing curves give more regions, fewer means a loop broke.
    if found < len(sketch.profiles):
        warnings.append(
            f"sketch {created['name']}: SolidCraft found {found} closed regions, "
            f"Fusion {len(sketch.profiles)} profiles; some loops may not have closed"
        )
    ctx.sketch_names[sketch.id] = created["name"]
    ctx.dimensions[sketch.id] = {"sketch": created["name"], "tally": tally}
    if len(drawable) + len(texts) != len(wanted):
        # Registered all the same: the sketch is in the design, `_hide_sketches` can reach it and the
        # report can name it. What this records is that a feature must not build on it.
        ctx.partial_sketches.add(sketch.id)
    return warnings


@register("スケッチ")  # cadmpeg carries no Japanese spelling: `cadir` works the link out (§49)
@register("Sketch")
@definition("sketch")
def map_sketch(feature: Feature, ctx: Context) -> list[str] | tuple[str, list[str]]:
    sketch = ctx.design.sketches.get(feature.sketch or "")
    if sketch is None:
        if feature.definition_kind == "spatial_sketch":
            # Not a missing record: a 3D sketch, whose curves do not lie in one plane. cadmpeg 0.6.8
            # types it apart from a planar sketch and so records no planar sketch for it, and the
            # two extrudes that use it arrive as `spatial_sketch_profiles`. Measured on `corpus-02`'s `Boceto 12`, where 0.6.7 typed all eight of its sketch features `native` and
            # the derived link paired eight features onto seven records (spec section 95).
            raise Unsupported(
                "a spatial (3D) sketch: its curves are not in one plane and this converter draws "
                "planar sketches only, so the file records no planar sketch for it"
            )
        raise Unsupported("sketch record not found")
    warnings = build_sketch(sketch, _name(feature, ctx), ctx)
    if sketch.id in ctx.partial_sketches:
        # Not `exact`, because the sketch is not what the file holds — an entity of a kind this
        # converter cannot draw was left out, and the warnings name it. `inferred` is the only status
        # that says "rebuilt, but not verbatim" without claiming the feature failed; nothing was
        # measured here, and spec section 87 says so plainly rather than stretching the word quietly.
        return "inferred", warnings
    if feature.sketch_derived:
        # The curves and constraints are the file's own; which sketch record this feature holds is
        # not — cadmpeg left the feature untyped and named none, so `cadir` worked it out. Rebuilt
        # natively all the same, but on a link that was derived rather than read: `inferred`.
        derived = (
            "cadmpeg left this feature untyped, so its sketch record was worked out from the "
            "file's record order rather than read"
        )
        return "inferred", [derived, *warnings]
    return warnings


# Why a dimension of a sketch that is not in the saved design did not arrive.
NOT_BUILT = "sketch not built"


def _unbuilt(ctx: Context, sketch: Sketch) -> DimensionTally:
    """A sketch that failed or was rolled back: its dimensions, counted as `_dimensions` counts them.

    It leaves no entry in `ctx.dimensions`, so without this its dimensions vanished from the count
    instead of being reported as lost.
    """
    tally = DimensionTally()
    lost = 0
    names: set[str] = set()
    for d in sketch.typed_dimensions:
        if not d.parameter or d.foreign:
            lost += 1
        else:
            names.add(d.parameter)
    lost += len(names)
    typed = {d.parameter for s in ctx.design.sketches.values() for d in s.typed_dimensions if not d.foreign}
    for p in sketch.dimensions:
        if p.name in typed:
            continue
        if _PATTERN_ROLE.match(p.role):
            tally.pattern_parameters += 1
        else:
            lost += 1
    if lost:
        tally.skipped[NOT_BUILT] = lost
    return tally


def dimension_report(ctx: Context) -> dict:
    """The report's account of the sketches' Fusion dimensions: how many arrived and why the rest did not.

    `fusion` is every dimension the file gives its sketches; `applied` drive their sketch with a
    parameter, placed by the entities they measure; `reference` were placed so but the sketch already
    determined them; `ambiguous` were placed by matching their value where the place is a guess, as a
    reference without a parameter; `skipped` did not arrive, and `reasons` counts them by why — a
    sketch that was not built counts every one of its dimensions as `sketch not built`. A sketch
    pattern's count and angle are counted apart as `pattern_parameters`, since they are not
    dimensions. One row per sketch that has any, by the name the engine gave it (None for a sketch not
    built) and the file's id for it.
    """
    totals = DimensionTally()
    rows = []
    done = [(sid, d["sketch"], d["tally"]) for sid, d in ctx.dimensions.items()]
    done += [
        (sid, None, _unbuilt(ctx, sketch))
        for sid, sketch in ctx.design.sketches.items()
        if sid not in ctx.dimensions
    ]
    for sid, name, tally in done:
        totals.applied += tally.applied
        totals.reference += tally.reference
        totals.ambiguous += tally.ambiguous
        totals.skipped.update(tally.skipped)
        totals.pattern_parameters += tally.pattern_parameters
        if tally.fusion or tally.pattern_parameters:
            rows.append(
                {
                    "sketch": name,
                    "id": sid,
                    "fusion": tally.fusion,
                    "applied": tally.applied,
                    "reference": tally.reference,
                    "ambiguous": tally.ambiguous,
                    "skipped": dict(tally.skipped),
                    "placed": tally.placed,
                }
            )
    return {
        "fusion": totals.fusion,
        "applied": totals.applied,
        "reference": totals.reference,
        "ambiguous": totals.ambiguous,
        "skipped": sum(totals.skipped.values()),
        "reasons": dict(totals.skipped.most_common()),
        "pattern_parameters": totals.pattern_parameters,
        "sketches": rows,
    }
