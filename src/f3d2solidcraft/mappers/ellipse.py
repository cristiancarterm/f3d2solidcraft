"""An arc of an ellipse that keeps its shape in the sketch: SolidCraft has whole ellipses only."""

from __future__ import annotations

import math

from f3d2solidcraft.geometry import _uv, ellipse_at, ellipse_range
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.model import SketchEntity

_QUARTER = math.pi / 2
# How far an arc's end may be from an end of the ellipse's axes, in mm, and be that end: Fusion's solver
# leaves an end it holds there within its own 1e-5 mm, across the short axis or along the long one.
ON_AXIS = 1e-4

_Flat = tuple[float, float]


def joints(e: SketchEntity) -> list[float]:
    """Where an arc is cut for conics to draw it, ends included, as its ellipse's parameter.

    At the ends of the axes where the arc itself ends on them, else in equal pieces of a quarter turn at
    most, well inside the half turn where a conic's apex runs off to infinity.
    """
    first, last, _ = ellipse_range(e.geometry)
    count = quarters(e)
    if count:
        start = round(first / _QUARTER)
        return [first, *((start + i) * _QUARTER for i in range(1, count)), last]
    count = max(1, math.ceil((last - first) / _QUARTER - 1e-12))
    return [first + i * (last - first) / count for i in range(count + 1)]


def quarters(e: SketchEntity) -> int:
    """How many quarters of its ellipse this arc is, or 0 where it does not end on the ellipse's axes."""
    if e.kind != "ellipse":
        return 0
    first, last, whole = ellipse_range(e.geometry)
    count = round((last - first) / _QUARTER)
    if whole or count < 1:
        return 0
    off = max(
        math.dist(ellipse_at(e.geometry, t), ellipse_at(e.geometry, round(t / _QUARTER) * _QUARTER))
        for t in (first, last)
    )
    return count if off <= ON_AXIS else 0


def axis_ends(e: SketchEntity, major: bool) -> list[_Flat]:
    """The ends of one axis of the ellipse that the arc reaches, where the arc has them."""
    side = 0 if major else 1
    return [ellipse_at(e.geometry, t) for t in joints(e) if round(t / _QUARTER) % 2 == side]


def hold_axes(ctx: Context, name: str, e: SketchEntity, centre: str | None) -> list[tuple[str, _Flat]]:
    """Hold the conics an arc was drawn as to one ellipse, and give its centre if it had to be drawn.

    A quarter of an ellipse is the conic whose apex is the corner of the rectangle its two half axes
    make, at a rho that no length changes. So with the axes square to each other, the centre at their
    middle and each apex at that corner, the conics are an ellipse of the size and place its axes have,
    whatever moves them. An arc that ends elsewhere has no such rho: it stays as it was drawn.
    """
    count = quarters(e)
    curves = {c["id"]: c for c in ctx.engine.query("sketch.inspect", {"sketch": name})["curves"]}
    conics = [curves[c] for c in ctx.curve_ids.get(e.id, ())]
    if not count or len(conics) != count:
        return []
    ends = [conics[0]["start"], *(c["end"] for c in conics)]
    at = _uv(e.geometry["center"])
    made = []
    if centre is None:
        centre = ctx.engine.execute("sketch.point", {"point": list(at), "connect": False})["point"]
        made = [(centre, at)]

    def line(a: str, b: str) -> str:
        drawn = ctx.engine.execute("sketch.line", {"points": [a, b], "construction": True})
        return drawn["created"]["curves"][0]

    def held(kind: str, params: dict) -> None:
        ctx.engine.execute(f"sketch.constraint.{kind}", params)

    axes = []
    for i in (0, 1):
        if i + 2 <= count:
            axes.append(line(ends[i], ends[i + 2]))
            held("midpoint", {"point": centre, "line": axes[-1]})
        else:
            axes.append(line(centre, ends[i]))
    held("perpendicular", {"a": axes[0], "b": axes[1]})
    for i, conic in enumerate(conics):
        for end, axis in ((conic["start"], axes[(i + 1) % 2]), (conic["end"], axes[i % 2])):
            held("parallel", {"a": line(end, conic["apex"]), "b": axis})
    return made
