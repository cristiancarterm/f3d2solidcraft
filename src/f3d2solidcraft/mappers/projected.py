"""Curves a sketch projects from the design, linked to their source as they are in Fusion."""

from __future__ import annotations

import math
from typing import NamedTuple

from f3d2solidcraft.engine import CommandRefused
from f3d2solidcraft.geometry import _cross, _uv, entity_points
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.sketch_pattern import is_drawn
from f3d2solidcraft.model import Frame, ProjectionSource, SketchEntity, Vec3

# How near a source's projection must come to the curve the file has solved, in mm. Measured on 0.77.0,
# the engine joins what is drawn onto a projected end up to 1e-7 mm away, and not at 1e-6: a source any
# farther would leave the rest of the sketch unattached.
SOURCE_TOLERANCE = 1e-7
# How far a rebuilt edge or face may lie from the point Fusion gives of it, in mm: a tenth of what two
# bodies may differ by and still be one (`fallback.same_body`), and far under what sets two edges apart.
STATED_TOLERANCE = 1e-3
# How far from the length of its circle a closed edge may be and still be one, as a share.
_ROUND = 1e-6
# How far from 1 the cosine between two normals may be and the planes still be parallel: rounding, as a
# point a metre along is then a thousandth of a millimetre off.
_PARALLEL = 1e-12

_Flat = tuple[float, float]


class _Marks(NamedTuple):
    """What tells a curve apart: a line's or an arc's ends and middle, or a circle's centre and radius."""

    ends: tuple[_Flat, _Flat] | None
    middle: _Flat
    radius: float = 0.0


class _Source(NamedTuple):
    height: float  # how far it lies from the sketch's plane
    marks: _Marks
    ref: dict  # as `sketch.project` names it
    at: tuple = ()  # an edge's ends, in the design's coordinates


class _Plane:
    """A sketch's plane, as the way into its coordinates and out of them."""

    def __init__(self, frame: Frame) -> None:
        self.origin, self.x, self.z = frame.origin, frame.u_axis, frame.normal
        self.y = _cross(frame.normal, frame.u_axis)

    def flat(self, p) -> _Flat:
        d = [a - b for a, b in zip(p, self.origin)]
        return sum(a * b for a, b in zip(d, self.x)), sum(a * b for a, b in zip(d, self.y))

    def level(self, p) -> float:
        return sum((a - b) * n for a, b, n in zip(p, self.origin, self.z))

    def height(self, p) -> float:
        return abs(self.level(p))

    def space(self, p: _Flat) -> Vec3:
        return tuple(o + p[0] * x + p[1] * y for o, x, y in zip(self.origin, self.x, self.y))


def link_projected(
    ctx: Context, sketch_id: str, frame: Frame, entities: list[SketchEntity]
) -> tuple[dict[str, tuple[str, ...]], list[str]]:
    """Project into the open sketch the sources of these curves; the file's id to the engine's curves.

    The source is an edge of a rebuilt body, or a curve of an earlier sketch, whose projection on the
    plane is that very curve. Linked, the curve follows its source when a parameter moves it. Of several
    one above the other it is the one Fusion states (`SketchEntity.source`), and only that one. The file
    alone says that a curve is projected and not from what: the nearest to the plane is then taken, and
    that is said. One with no source found is left to the caller, who draws it where the file has it.
    """
    wanted = [(e, marks) for e in entities if (marks := _marks(e)) is not None]
    if not wanted:
        return {}, []
    plane = _Plane(frame)
    sources = _edges(ctx, plane) + _curves(ctx, plane, sketch_id)
    linked = _whole_faces(ctx, plane, entities, sources)
    chosen: list[str] = []
    for e, marks in wanted:
        if e.id in linked:
            continue
        near = [s for s in sources if _same(marks, s.marks, stated=e.source is not None)]
        if e.source is not None:
            near = _stated(ctx, plane, e.source, near)
        if not near:
            continue
        ref = min(near, key=lambda s: s.height).ref
        try:
            made = ctx.engine.execute("sketch.project", {"refs": [ref], "construction": e.construction})
        except CommandRefused:
            continue
        curves = made["created"]["curves"]
        if len(curves) == 1 and (curves[0],) not in linked.values():
            linked[e.id] = (curves[0],)
            if (
                e.source is None
                and max(s.height for s in near) - min(s.height for s in near) > SOURCE_TOLERANCE
            ):
                chosen.append(curves[0])
        else:
            ctx.engine.undo()
    said = (
        f"{len(chosen)} projected curve(s) ({', '.join(chosen)}) have several sources one above the other, "
        "which the file does not tell apart: linked to the nearest to the plane"
    )
    return linked, [said] if chosen else []


def _whole_faces(
    ctx: Context, plane: _Plane, entities: list[SketchEntity], sources: list[_Source]
) -> dict[str, tuple[str, ...]]:
    """Project each face Fusion states whole, as it does: the file's ids to the engine's curves.

    One link to a face outlives a change of its outline, where a link to each edge loses the ones that
    change. Taken only where the face gives the outline the file has from it (`_as_outline`); else each
    curve is linked by itself.
    """
    faces: dict[ProjectionSource, list[SketchEntity]] = {}
    for e in entities:
        if e.source is not None and e.source.kind == "face":
            faces.setdefault(e.source, []).append(e)
    linked: dict[str, tuple[str, ...]] = {}
    for face, members in faces.items():
        bodies = [
            {s.ref["body"] for s in _stated(ctx, plane, face, [s for s in sources if _same(marks, s.marks)])}
            for marks in map(_marks, members)
            if marks is not None
        ]
        found = [names for names in bodies if names]
        shared = set.intersection(*found) if found else set()
        flags = {e.construction for e in members}
        if len(shared) != 1 or len(flags) != 1:
            continue
        from f3d2solidcraft.mappers.components import placed_point

        ref = {"face": list(placed_point(ctx, face.point)), "body": shared.pop()}
        try:
            made = ctx.engine.execute("sketch.project", {"refs": [ref], "construction": flags.pop()})
        except CommandRefused:
            continue
        # Of a long outline `created` holds only the count; the link has every curve of it. The curves are
        # read off the sketch, not off the reply: a circle whose edge the outline cuts is named whole there
        # and is two arcs, under other ids, in the sketch.
        links = {link["link"] for link in made["links"]}
        drawn = [c for c in ctx.engine.query("sketch.inspect", {})["curves"] if c.get("link") in links]
        outline = _as_outline(members, drawn)
        if outline is None:
            ctx.engine.undo()
        else:
            linked |= outline
    return linked


def _as_outline(members: list[SketchEntity], drawn: list[dict]) -> dict[str, tuple[str, ...]] | None:
    """The engine's curves of one face for each of the file's, or None where they are not one outline.

    Curve for curve; and where the engine cuts a stretch of the outline into other curves, the stretch as
    a whole, known by its two ends: every curve of it then stands for all of it.
    """
    out: dict[str, tuple[str, ...]] = {}
    left = {c["id"]: c for c in drawn}
    other = []
    for e in members:
        same = [i for i, c in left.items() if is_drawn(e, c, SOURCE_TOLERANCE)]
        if len(same) == 1:
            out[e.id] = (same[0],)
            del left[same[0]]
        else:
            other.append(e)
    ends = [(c["id"], c.get("start_at"), c.get("end_at")) for c in left.values()]
    for i, (cid, start, _) in enumerate(ends):
        if start is None and left[cid].get("points_at"):  # a spline is held by its first and last poles
            ends[i] = (cid, left[cid]["points_at"][0], left[cid]["points_at"][-1])
    if any(start is None or end is None for _, start, end in ends):
        return None
    theirs = _stretches([(e.id, *(entity_points(e)[k] for k in (0, -1))) for e in other])
    ours = _stretches(ends)
    if theirs is None or ours is None or len(theirs) != len(ours):
        return None
    for (a, b), names in theirs:
        spans = [ids for (c, d), ids in ours if _met(a, c) and _met(b, d) or _met(a, d) and _met(b, c)]
        if len(spans) != 1:
            return None
        out |= dict.fromkeys(names, tuple(spans[0]))
    return out


def _met(p: _Flat, q: _Flat) -> bool:
    return math.dist(p, q) <= SOURCE_TOLERANCE


def _stretches(curves: list[tuple[str, _Flat, _Flat]]) -> list[tuple[tuple[_Flat, _Flat], list[str]]] | None:
    """Curves joined end to end, as open stretches: their two ends and their names. None if one closes."""
    out = []
    waiting = list(curves)
    while waiting:
        name, a, b = waiting.pop()
        names = [name]
        while step := next(
            (c for c in waiting if any(_met(p, q) for p in (a, b) for q in c[1:])),
            None,
        ):
            waiting.remove(step)
            names.append(step[0])
            _, c, d = step
            if _met(b, c):
                b = d
            elif _met(b, d):
                b = c
            elif _met(a, c):
                a = d
            else:
                a = c
        if _met(a, b):
            return None
        out.append(((a, b), names))
    return out


def _stated(ctx: Context, plane: _Plane, source: ProjectionSource, near: list[_Source]) -> list[_Source]:
    """Of the sources seen as one curve, those that are the one Fusion states.

    They differ by where they lie along the plane's normal, so that is what tells them apart: an edge by
    a point of it, the edge of a planar face by lying in that face.
    """
    if source.kind == "curve":
        drawn = ctx.curve_ids.get(source.entity, ())
        ref = {"sketch": ctx.sketch_names.get(source.sketch), "curve": drawn[0] if len(drawn) == 1 else None}
        return [s for s in near if s.ref == ref]
    from f3d2solidcraft.mappers.components import placed_point

    point = placed_point(ctx, source.point)
    on_bodies = [s for s in near if s.at]
    if source.kind == "face":
        tip = placed_point(ctx, tuple(p + n for p, n in zip(source.point, source.normal)))
        normal = [t - p for t, p in zip(tip, point)]

        def off(s: _Source) -> float:
            spots = (*s.at, s.ref["edge"])
            return max(abs(sum((a - b) * n for a, b, n in zip(p, point, normal))) for p in spots)

    else:

        def off(s: _Source) -> float:
            return _apart(plane, point, s)

    return [s for s in on_bodies if off(s) <= STATED_TOLERANCE]


def _apart(plane: _Plane, point: Vec3, s: _Source) -> float:
    """How far along the normal a point is from an edge that is seen under it."""
    (start, end), middle = s.at, s.ref["edge"]
    ends, at = [plane.flat(p) for p in (start, end)], plane.flat(point)
    run = math.dist(*ends)
    straight = (
        run > SOURCE_TOLERANCE
        and math.dist(plane.flat(middle), [(a + b) / 2 for a, b in zip(*ends)]) <= SOURCE_TOLERANCE
    )
    if not straight:  # an arc or a circle seen as one is level with the plane
        return abs(plane.level(point) - plane.level(middle))
    share = math.dist(ends[0], at) / run
    return abs(plane.level(point) - (1 - share) * plane.level(start) - share * plane.level(end))


def link_point(ctx: Context, frame: Frame, at: _Flat, source: ProjectionSource | None = None) -> str | None:
    """Project into the open sketch the vertex of a rebuilt body that is this point, or None.

    The vertex Fusion states where it does, and else the nearest to the plane.
    """
    plane = _Plane(frame)
    seen = [
        (plane.height(p), p, s.ref["body"])
        for s in _edges(ctx, plane)
        for p in s.at
        if math.dist(plane.flat(p), at) <= SOURCE_TOLERANCE
    ]
    if source is not None and source.kind == "vertex":
        from f3d2solidcraft.mappers.components import placed_point

        there = placed_point(ctx, source.point)
        seen = [v for v in seen if math.dist(v[1], there) <= STATED_TOLERANCE]
    if not seen:
        return None
    _, vertex, body = min(seen, key=lambda v: v[0])
    try:
        made = ctx.engine.execute("sketch.project", {"refs": [{"vertex": vertex, "body": body}]})
    except CommandRefused:
        return None
    points = made["created"]["points"]
    if len(points) == 1:
        return points[0]
    ctx.engine.undo()
    return None


def _edges(ctx: Context, plane: _Plane) -> list[_Source]:
    """The edges of the bodies rebuilt so far, seen on the plane."""
    live = set(ctx.engine.body_names())
    rebuilt = dict.fromkeys(n for n in (*ctx.body_names.values(), *ctx.orphan_bodies) if n in live)
    out = []
    for body in rebuilt:
        for edge in ctx.engine.query("model.edges", {"body": body}).get("edges") or []:
            start, end, middle = edge["start"], edge["end"], edge["mid"]
            flat = [plane.flat(p) for p in (start, end, middle)]
            if math.dist(start, end) > SOURCE_TOLERANCE:
                marks = _Marks((flat[0], flat[1]), flat[2])
            else:
                # Closed: a circle square to the plane's normal, or an outline not looked for. Its middle
                # is across from its start.
                radius = math.dist(start, middle) / 2
                level = abs(plane.height(start) - plane.height(middle)) <= SOURCE_TOLERANCE
                if not level or abs(edge["length"] - 2 * math.pi * radius) > _ROUND * edge["length"]:
                    continue
                marks = _Marks(None, tuple((a + b) / 2 for a, b in zip(flat[0], flat[2])), radius)
            out.append(_Source(plane.height(middle), marks, {"edge": middle, "body": body}, (start, end)))
    return out


def _curves(ctx: Context, plane: _Plane, sketch_id: str) -> list[_Source]:
    """The curves of the sketches drawn so far, seen on the plane: a line from any plane, a circle or an
    arc from a parallel one, which it is seen as a circle or an arc from."""
    from f3d2solidcraft.mappers.components import holder_of, placed_frame

    out = []
    for sid, name in ctx.sketch_names.items():
        sketch = ctx.design.sketches.get(sid)
        if sid == sketch_id or sketch is None or sketch.frame is None:
            continue
        holder = holder_of(ctx, sid)
        other = _Plane(placed_frame(ctx, holder, sketch.frame) if holder is not None else sketch.frame)
        parallel = 1 - abs(sum(a * b for a, b in zip(plane.z, other.z))) <= _PARALLEL
        for e in sketch.entities:
            drawn, marks = ctx.curve_ids.get(e.id, ()), _marks(e)
            if marks is None or len(drawn) != 1 or not (parallel or e.kind == "line"):
                continue
            spots = [other.space(p) for p in (*(marks.ends or ()), marks.middle)]
            *ends, middle = (plane.flat(p) for p in spots)
            there = _Marks(tuple(ends) or None, middle, marks.radius)
            out.append(_Source(plane.height(spots[-1]), there, {"sketch": name, "curve": drawn[0]}))
    return out


def _marks(e: SketchEntity) -> _Marks | None:
    """What tells this curve apart, or None for a kind that is not looked for."""
    g = e.geometry
    if e.kind == "line":
        a, b = _uv(g["start"]), _uv(g["end"])
        return _Marks((a, b), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
    if e.kind == "circle":
        return _Marks(None, _uv(g["center"]), float(g["radius"]))
    if e.kind == "arc":
        (cx, cy), r = _uv(g["center"]), float(g["radius"])
        first, last = float(g["start_angle"]), float(g["end_angle"])
        last += 2 * math.pi if last < first else 0.0
        a, b, m = ((cx + r * math.cos(t), cy + r * math.sin(t)) for t in (first, last, (first + last) / 2))
        return _Marks((a, b), m)
    return None


def _same(wanted: _Marks, seen: _Marks, stated: bool = False) -> bool:
    """Whether a source is seen as the wanted curve.

    An arc seen edge on is a line, and its middle is then on that line and not halfway along it. A circle
    has no end for anything to be drawn onto, which is what `SOURCE_TOLERANCE` is for: where Fusion states
    the source, its radius may be off by what a rebuilt edge may.
    """

    def near(p: _Flat, q: _Flat) -> bool:
        return math.dist(p, q) <= SOURCE_TOLERANCE

    if wanted.ends is None or seen.ends is None:
        round_ = wanted.ends is None and seen.ends is None and near(wanted.middle, seen.middle)
        slack = STATED_TOLERANCE if stated else SOURCE_TOLERANCE
        return round_ and abs(wanted.radius - seen.radius) <= slack
    (a0, a1), (b0, b1) = wanted.ends, seen.ends
    if not ((near(a0, b0) and near(a1, b1)) or (near(a0, b1) and near(a1, b0))):
        return False
    if not near(wanted.middle, ((a0[0] + a1[0]) / 2, (a0[1] + a1[1]) / 2)):
        return near(wanted.middle, seen.middle)
    run = math.dist(a0, a1)
    if run <= SOURCE_TOLERANCE:
        return False
    along = [(b - a) / run for a, b in zip(a0, a1)]
    out = [b - a for a, b in zip(a0, seen.middle)]
    off = abs(out[0] * along[1] - out[1] * along[0])
    return off <= SOURCE_TOLERANCE and 0.0 < out[0] * along[0] + out[1] * along[1] < run
