"""What a sketch's plane follows: the parameters and the body it stands on (`definitions.overlay`)."""

from __future__ import annotations

import math
import re

from f3d2solidcraft.engine import CommandRefused, roll_back
from f3d2solidcraft.geometry import _cross, plane_spec
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.params import embedded, named_length, negated
from f3d2solidcraft.model import Frame, Sketch, StandsOn, Vec3

# How small a share of a unit normal along an axis is none.
PLANE_DUST = 1e-12
# How near a vertex of the rebuilt body is the file's point, or lies in the file's plane, in mm.
VERTEX_DUST = 1e-5
# How far behind the body a level is measured from, in sizes of the body: a dimension has no sign, so
# what it stands for must not cross the place it is taken from, however a parameter moves it.
LEVEL_SIZES = 100.0
# The features named in what the engine calls an edge, as `F5` in `F5:side:l7|F5:top`.
_MADE_BY = re.compile(r"\bF\d+\b")


def followed(ctx: Context, sketch: Sketch, plane: dict, normal: Vec3, warnings: list[str]) -> dict:
    """The sketch's plane with an origin that follows the parameters and the body its plane does.

    `sketch.create` keeps an origin written over parameters and moves the sketch with them. Fixed in
    space instead, a sketch drawn on a body's face is left behind when the body grows, and what it cuts
    then opens on nothing. The parameters are the ones Fusion states down to a plane that is fixed or a
    body's; the body's place is a driven dimension of a sketch of ours, whose name is a parameter
    (`_level`). A parameter the design has not, or has at another value, stays the number it is now.
    """
    moved = []  # expressions that come to zero now
    said = []
    for signed, now, share in sketch.lifted_by:
        name = signed.removeprefix("-")
        expression = named_length(ctx, name, now / share)
        if expression is None or signed != name:
            expression = named_length(ctx, name, -now / share)
            expression = negated(expression) if expression is not None else None
        if expression is not None:
            if share != 1.0:
                expression = f"{embedded(expression)} * {share:g}"
            moved.append(f"{embedded(expression)} - {now:.12g} mm")
            said.append(name)
    if sketch.stands_on is not None:
        level = _level(ctx, sketch.stands_on)
        if level is not None:
            moved.append("{} - {:.12g} mm".format(*level))
            said.append("the body it stands on")
    if not moved:
        return plane
    raised = " + ".join(f"({m})" for m in moved)
    origin = [
        o if abs(n) <= PLANE_DUST else f"{o:.12g} mm + {n:.12g} * ({raised})"
        for o, n in zip(plane["origin"], normal)
    ]
    warnings.append(f"its plane follows {', '.join(said)}")
    return {**plane, "origin": origin}


def turned_plane(ctx: Context, sketch: Sketch, frame: Frame, warnings: list[str]) -> str | None:
    """The name of a plane turned about the edge the sketch's plane is, by the same parameter, or None.

    The engine turns a plane from a base, and what comes out has the base's own axes. So the base is the
    sketch's plane as it is before the turn, held by a sketch of ours whose one point is its origin; the
    engine brings it onto the edge, wherever that goes, and turns it. None where the edge or the
    parameter is not found, or where the plane does not come out where the file has the sketch.
    """
    from f3d2solidcraft.mappers.components import placed_point

    turn = sketch.stands_on.turn if sketch.stands_on is not None else None
    angle = named_length(ctx, turn.parameter, turn.degrees, "deg") if turn is not None else None
    if angle is None:
        return None
    point = placed_point(ctx, sketch.stands_on.point)
    tip = placed_point(ctx, tuple(p + a for p, a in zip(sketch.stands_on.point, turn.about)))
    about = tuple(t - p for t, p in zip(tip, point))
    found = _mark(ctx, point, frame.normal, sketch.stands_on, about)
    if found is None or "edge" not in found[1]:
        return None
    body, pick, _ = found
    held = f"Turned {len(ctx.engine.timeline_ids())}"
    params = {"base": f"{held} base", "axis": {**pick, "body": body}, "through_axis": True, "name": held}
    off = tuple(o - p for o, p in zip(frame.origin, point))
    origin = tuple(p + d for p, d in zip(point, _spun(off, about, -turn.degrees)))
    before = Frame(origin, *(_spun(v, about, -turn.degrees) for v in (frame.normal, frame.u_axis)))
    depth, timeline = ctx.engine.undo_depth(), ctx.engine.timeline_ids()
    try:
        ctx.engine.execute("sketch.create", {"plane": plane_spec(before), "name": f"{held} origin"})
        ctx.engine.execute("sketch.point", {"point": [0, 0], "connect": False})
        ctx.engine.execute("sketch.finish", {})
        ctx.engine.execute("browser.visibility", {"visible": False, "items": [f"{held} origin"]})
        base = {"base": {"sketch": f"{held} origin"}, "offset": "0 mm", "name": f"{held} base"}
        ctx.engine.execute("construct.plane.offset", base)
        # The engine takes the edge's own way for the turn, and does not say which that is.
        quarter = _spun(before.normal, about, 90.0)
        ours = _plane_at(ctx, {**params, "angle": "90 deg"}).normal
        params["angle"] = angle if sum(a * b for a, b in zip(ours, quarter)) > 0 else negated(angle)
        there = _plane_at(ctx, params)
        if any(
            math.dist(getattr(there, k), getattr(frame, k)) > VERTEX_DUST
            for k in ("origin", "normal", "u_axis")
        ):
            roll_back(ctx.engine, depth, timeline)
            return None
        ctx.engine.execute("construct.plane.at_angle", params)
    except CommandRefused:
        roll_back(ctx.engine, depth, timeline)
        return None
    warnings.append(f"its plane turns about the edge it stands on, by {turn.parameter}")
    return held


def _plane_at(ctx: Context, params: dict) -> Frame:
    """Where the engine puts a plane at an angle, read from a sketch on it; nothing of it is left."""
    depth, timeline = ctx.engine.undo_depth(), ctx.engine.timeline_ids()
    ctx.engine.execute("construct.plane.at_angle", params)
    ctx.engine.execute("sketch.create", {"plane": params["name"], "name": f"{params['name']} seen"})
    ctx.engine.execute("sketch.finish", {})
    there = ctx.engine.query("sketch.inspect", {"sketch": f"{params['name']} seen"})["world_plane"]
    roll_back(ctx.engine, depth, timeline)
    x, y = tuple(there["x_dir"]), tuple(there["y_dir"])
    return Frame(tuple(there["origin"]), _cross(x, y), x)


def _spun(v: Vec3, about: Vec3, degrees: float) -> Vec3:
    """A vector turned right-handed about a unit direction."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    along = sum(a * b for a, b in zip(v, about))
    return tuple(c * a + s * b + (1 - c) * along * d for a, b, d in zip(v, _cross(about, v), about))


def _level(ctx: Context, on: StandsOn) -> tuple[str, float] | None:
    """The name of a parameter that measures where a body's face or edge is along a direction, and what
    it reads now, in mm.

    A sketch of ours, square to the face, takes an edge of it (or a vertex where it has no straight
    one) and dimensions its place along the normal; driven, the dimension is a read-only parameter that
    any later expression can use. One per place: two sketches on one face share it. None where the
    rebuilt bodies have none or the engine refuses it, and the plane then stays where it is.
    """
    from f3d2solidcraft.mappers.components import placed_point

    point = placed_point(ctx, on.point)
    tip = placed_point(ctx, tuple(p + n for p, n in zip(on.point, on.normal)))
    normal = tuple(t - p for t, p in zip(tip, point))
    height = sum(p * n for p, n in zip(point, normal))
    key = (
        on.body,
        *(round(n, 6) + 0.0 for n in normal),
        round(height, 5) + 0.0,
        *(() if on.whole else point),
    )
    if key in ctx.levels:
        return ctx.levels[key]
    found = _mark(ctx, point, normal, on)
    if found is None:
        return None
    body, pick, beside = found
    name = f"level_{len(ctx.levels) + 1}"
    (box,) = (b["bbox"] for b in ctx.engine.body_readings([body]))
    # A power of ten, for the expression to read well.
    behind = 10.0 ** math.ceil(math.log10(LEVEL_SIZES * math.dist(box["min"], box["max"])))
    origin = [n * (height - behind) for n in normal]
    dimension = {
        "entities": ["origin", {**pick, "body": body}],
        "type": "horizontal",
        "driven": True,
        "name": name,
    }
    depth, timeline = ctx.engine.undo_depth(), ctx.engine.timeline_ids()
    try:
        plane = {"origin": origin, "x_dir": list(normal), "y_dir": beside}
        ctx.engine.execute("sketch.create", {"plane": plane, "name": f"Level {len(ctx.levels) + 1}"})
        ctx.engine.execute("sketch.dimension", dimension)
        ctx.engine.execute("sketch.finish", {})
        ctx.engine.execute(
            "browser.visibility", {"visible": False, "items": [f"Level {len(ctx.levels) + 1}"]}
        )
    except CommandRefused:
        roll_back(ctx.engine, depth, timeline)
        return None
    ctx.levels[key] = name, behind
    return ctx.levels[key]


def _mark(
    ctx: Context, point, normal, on: StandsOn, about: Vec3 | None = None
) -> tuple[str, dict, list[float]] | None:
    """What of a rebuilt body tells a place, how to pick it and the way it runs across the normal.

    A straight edge in the plane, or a vertex there where it has none, as a round face: any of a whole
    face, else one at the point. Of several, the one the fewest features made, then the shortest name:
    the engine finds again what one feature made whatever the others become. With `about`, only an edge
    on the line that runs that way through the point.
    """

    def off(p) -> float:
        return abs(sum((a - b) * n for a, b, n in zip(p, point, normal)))

    def aside(p, way) -> float:
        return math.dist(_cross(tuple(a - b for a, b in zip(p, point)), way), (0.0, 0.0, 0.0))

    def rank(edge) -> tuple[int, int]:
        name = str(edge.get("name"))
        return len(set(_MADE_BY.findall(name))), len(name)

    live = set(ctx.engine.body_names())
    its = ctx.body_names.get(on.body)
    straight, ends = [], []
    for body in [its] if its in live else dict.fromkeys(n for n in ctx.body_names.values() if n in live):
        for edge in ctx.engine.query("model.edges", {"body": body}).get("edges") or []:
            a, b, mid = edge["start"], edge["end"], edge["mid"]
            here = [p for p in (a, b) if on.whole or math.dist(p, point) <= VERTEX_DUST]
            if about is not None:
                # Along its line rather than at its end: a fillet made since can have shortened it.
                here = [a, b] if max(aside(a, about), aside(b, about)) <= VERTEX_DUST else []
            if not here or off(here[0]) > VERTEX_DUST:
                continue
            flat = max(off(a), off(b), off(mid)) <= VERTEX_DUST
            middle = [(p + q) / 2 for p, q in zip(a, b)]
            if flat and math.dist(a, b) > VERTEX_DUST and math.dist(middle, mid) <= VERTEX_DUST:
                straight.append((rank(edge), body, edge))
            if flat or not on.whole:
                ends += [(rank(edge), body, p) for p in here]
    if straight:
        _, body, edge = min(straight, key=lambda s: s[0])
        length = math.dist(edge["start"], edge["end"])
        return body, {"edge": edge["mid"]}, [(q - p) / length for p, q in zip(edge["start"], edge["end"])]
    if not ends:
        return None
    least = min(range(3), key=lambda i: abs(normal[i]))
    beside = _cross(normal, tuple(1.0 if i == least else 0.0 for i in range(3)))
    _, body, vertex = min(ends, key=lambda e: e[0])
    return body, {"vertex": list(vertex)}, [c / math.dist(beside, (0, 0, 0)) for c in beside]
