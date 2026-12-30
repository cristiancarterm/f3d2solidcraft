"""A sketch's pattern made as SolidCraft's own, so that its counts and extents stay parameters."""

from __future__ import annotations

import math

from f3d2solidcraft.engine import CommandRefused
from f3d2solidcraft.geometry import _uv
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.params import named_length, negated
from f3d2solidcraft.model import SketchConstraint, SketchEntity

KINDS = {"circular_pattern", "linear_pattern"}
# How near a copy the engine makes must come to the file's, in mm, to be it: what a dimension of the
# sketch is checked to (`sketch.MEASURE_TOLERANCE`), both being the rounding of a computed place.
_COPY = 1e-5


def copies(pattern: SketchConstraint) -> set[str]:
    """The entities of the sketch that are this pattern's copies."""
    instances = pattern.definition.get("pattern", {}).get("instances") or []
    return {e for i in instances if isinstance(i, dict) for e in i.get("entities") or []}


def make_pattern(
    ctx: Context, name: str, c: SketchConstraint, entities: dict[str, SketchEntity]
) -> str | None:
    """Repeat the pattern's seeds in the open sketch and register its copies; or say why it was not made.

    Nothing is left of one that does not give every copy the file has where the file has it.
    """
    pattern = c.definition.get("pattern") or {}
    seeds = [e for e in pattern.get("seed") or [] if e in entities and entities[e].kind != "point"]
    drawn = [ctx.curve_ids.get(e, ()) for e in seeds]
    if not seeds or any(len(ids) != 1 for ids in drawn):
        return "a curve it repeats is not drawn as one curve"
    params = {"entities": [ids[0] for ids in drawn]}
    layout = _circular(ctx, pattern) if c.kind == "circular_pattern" else _linear(ctx, pattern)
    if layout is None:
        return "its layout is not one that is rebuilt"
    command = "sketch.pattern.circular" if c.kind == "circular_pattern" else "sketch.pattern.rectangular"
    before = {r["id"] for r in _curves(ctx, name)}
    try:
        ctx.engine.execute(command, params | layout)
    except CommandRefused as exc:
        return f"refused by SolidCraft: {exc.message}"
    # Read off the sketch: past some size the reply only counts the curves it made.
    there = [r for r in _curves(ctx, name) if r["id"] not in before]
    wanted = [entities[e] for e in copies(c) if e in entities and entities[e].kind != "point"]
    found = {e.id: [r["id"] for r in there if is_drawn(e, r, _COPY)] for e in wanted}
    if len(there) != len(wanted) or any(len(ids) != 1 for ids in found.values()):
        ctx.engine.undo()
        return "SolidCraft's copies are not where the file has them"
    ctx.curve_ids.update({e: (ids[0],) for e, ids in found.items()})
    # A copy takes its seed's construction flag, and Fusion lets each copy have its own: one drawn solid
    # where the file has a construction line cuts the regions it crosses.
    solid = {r["id"]: not r.get("construction") for r in there}
    for aside in (True, False):
        turned = [
            found[e.id][0] for e in wanted if e.construction is aside and solid[found[e.id][0]] is aside
        ]
        if turned:
            ctx.engine.execute("sketch.construction", {"curves": turned, "value": aside})
    return None


def _curves(ctx: Context, name: str) -> list[dict]:
    return ctx.engine.query("sketch.inspect", {"sketch": name})["curves"]


def _amount(ctx: Context, direction: dict, key: str, unit: str) -> str | int | None:
    """A count or an extent: its parameter where the design has it at that value, else its number."""
    value = direction.get(key)
    if not isinstance(value, int | float):
        return None
    named = named_length(ctx, direction.get(f"{key}_parameter"), value, unit)
    if named is not None:
        return named
    return round(value) if not unit else f"{value:.10g} {unit}"


def _circular(ctx: Context, pattern: dict) -> dict | None:
    center, directions = pattern.get("center") or {}, pattern.get("directions") or []
    if center.get("kind") != "frame" or center.get("frame") != "origin" or len(directions) != 1:
        return None
    count, angle = _amount(ctx, directions[0], "count", ""), _amount(ctx, directions[0], "amount", "deg")
    if directions[0].get("spacing") != "span" or count is None or angle is None:
        return None
    return {"center": "origin", "count": count, "angle": angle}


def _linear(ctx: Context, pattern: dict) -> dict | None:
    directions = pattern.get("directions") or []
    if len(directions) not in (1, 2):
        return None
    out: dict = {}
    for d, second in zip(directions, ("", "2")):
        count, extent = _amount(ctx, d, "count", ""), _amount(ctx, d, "amount", "mm")
        if d.get("spacing") != "span" or d.get("angle") is None or count is None or extent is None:
            return None
        turn = math.radians(d["angle"])
        if d["amount"] < 0:  # an extent has no sign: the other way round instead
            turn, extent = turn + math.pi, negated(extent)
        out |= {f"count{second}": count, f"dir{second}": [math.cos(turn), math.sin(turn)]}
        out |= {f"distance{second or 1}": "count_extent", f"extent{second or 1}": extent}
    return out


def is_drawn(e: SketchEntity, drawn: dict, within: float) -> bool:
    """Whether a curve as `sketch.inspect` gives it is this one of the file's, whichever way it runs."""
    g = e.geometry

    def near(a, b) -> bool:
        return a is not None and b is not None and math.dist(a, b) <= within

    if e.kind == "circle":
        same = drawn["type"] == "circle" and near(drawn.get("center_at"), _uv(g["center"]))
        return same and abs(drawn["radius"] - float(g["radius"])) <= within
    if e.kind == "line":
        a, b = _uv(g["start"]), _uv(g["end"])
    elif e.kind == "arc" and near(drawn.get("center_at"), _uv(g["center"])):
        (cx, cy), r = _uv(g["center"]), float(g["radius"])
        a, b = (
            (cx + r * math.cos(t), cy + r * math.sin(t))
            for t in (float(g["start_angle"]), float(g["end_angle"]))
        )
    else:
        return False
    s, t = drawn.get("start_at"), drawn.get("end_at")
    return drawn["type"] == e.kind and ((near(s, a) and near(t, b)) or (near(s, b) and near(t, a)))
