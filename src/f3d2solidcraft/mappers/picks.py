"""The profile Fusion itself states (`definitions.overlay`), as what the engine is told to take."""

from __future__ import annotations

import math
from dataclasses import dataclass

from f3d2solidcraft.geometry import point_in_polygon, polygon_area, polygon_centroid
from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.extrude import engine_profiles, picking
from f3d2solidcraft.mappers.faces import _same_surface
from f3d2solidcraft.model import FusionPick, Vec3

# How far apart Fusion's area of a region and the engine's may be, as a share of it and in mm2: the
# polygon Fusion's boundary comes as is not what is compared, both kernels measure the curves.
AREA_SHARE = 1e-3
AREA_DUST = 1e-4


@dataclass(frozen=True)
class Selection:
    """What one command takes of a profile: regions or texts of one sketch, or coplanar faces."""

    params: dict
    said: str
    sketch: str | None = None  # the file's id of the sketch
    normal: Vec3 | None = None  # the outward normal of a face


def _inside(point, rings) -> bool:
    """Whether a point is in a region: inside its outer ring and outside its holes."""
    outer, *holes = rings
    return point_in_polygon(point, outer) and not any(point_in_polygon(point, h) for h in holes)


def region_indexes(ctx: Context, picks: list[FusionPick], sketch_name: str) -> list[int]:
    """The engine's regions the picks are, one for one or, where the engine splits one, all its pieces.

    A region of the pick's own area and centre of area is the pick. Otherwise a curve the file draws
    and Fusion does not count splits it: the pick is then the regions whose centres it holds, taken
    only when their areas add up to its own. Two picks that share a region are refused.
    """
    profiles = engine_profiles(ctx, sketch_name)
    found: list[int] = []
    for number, pick in enumerate(picks, start=1):
        size = max(AREA_SHARE * pick.area, AREA_DUST)
        whole = [i for i, p in enumerate(profiles) if abs(_area(p) - pick.area) <= size]
        own = [i for i in whole if _same_place(pick, profiles[i])]
        if len(own) != 1:
            own = [i for i, p in enumerate(profiles) if _centre(p) and _inside(_centre(p), pick.rings)]
            covered = sum(_area(profiles[i]) for i in own)
            if abs(covered - pick.area) > size:
                raise Unsupported(
                    f"region {number} of the {len(picks)} Fusion takes covers {pick.area:.4f} mm2, and the "
                    f"engine's {len(own)} region(s) there {covered:.4f} mm2 of the {len(profiles)} it finds"
                )
        if set(own) & set(found):
            raise Unsupported(f"two of the {len(picks)} regions Fusion takes are one region of the engine's")
        found += own
    return found


def _area(profile: dict) -> float:
    return float(profile.get("area_mm2") or 0.0)


def _centre(profile: dict) -> tuple[float, float] | None:
    at = profile.get("centroid_sketch")
    return (float(at[0]), float(at[1])) if isinstance(at, list) and len(at) >= 2 else None


def _same_place(pick: FusionPick, profile: dict) -> bool:
    """Whether a region of the pick's area is the pick, by its centre of area."""
    centre = _centre(profile)
    if centre is None:
        return False
    total, u, v = 0.0, 0.0, 0.0
    for ring, sign in zip(pick.rings, (1.0, *(-1.0 for _ in pick.rings[1:]))):
        area = polygon_area(list(ring)) * sign
        at = polygon_centroid(list(ring))
        total, u, v = total + area, u + area * at[0], v + area * at[1]
    if total <= 0.0:
        return False
    # All that lies between the strokes and the curves, and what the kernels read an area apart, moves the
    # centre at most as if it were at the region's far end.
    across = math.dist(*(tuple(f(p[i] for p in pick.rings[0]) for i in range(2)) for f in (min, max)))
    return math.dist(centre, (u / total, v / total)) <= (AREA_SHARE + pick.slack / total) * across + AREA_DUST


def text_links(ctx: Context, picks: list[FusionPick], sketch_name: str) -> list[str]:
    """The engine's links of the texts picked: what an extrude follows when the words change."""
    curves = {
        c.get("id"): c.get("link")
        for c in ctx.engine.query("sketch.inspect", {"sketch": sketch_name}).get("curves") or []
    }
    links = []
    for pick in picks:
        named = {curves.get(c) for c in ctx.curve_ids.get(pick.entity, ())} - {None}
        if len(named) != 1:
            raise Unsupported(f"a text it takes is not drawn in '{sketch_name}': see that sketch's warnings")
        links.append(named.pop())
    return links


def selections(ctx: Context, picks: tuple[FusionPick, ...], bodies: tuple[str, ...] = ()) -> list[Selection]:
    """The picks as the fewest selections one command each can take, in the order Fusion lists them.

    `bodies` are the file's bodies the feature leaves: where no sketch is picked, theirs is the
    component whose coordinates the faces are in.
    """
    from f3d2solidcraft.mappers.components import holder_of, world_transform

    out: list[Selection] = []
    groups: dict[tuple, list[FusionPick]] = {}
    for pick in picks:
        groups.setdefault((pick.kind, pick.sketch), []).append(pick)
    for (kind, sid), members in groups.items():
        if kind == "face":
            # A face Fusion names in a component's coordinates, the one the sketches beside it are in.
            beside = [p.sketch for p in picks if p.sketch is not None] or bodies
            holder = next((holder_of(ctx, key) for key in beside), None)
            placement = world_transform(ctx, holder or "")
            points = [_placed(placement, p.point) for p in members]
            params = {"faces": points, "face_body": _face_body(ctx, members[0], placement)}
            out.append(Selection(params, f"{len(points)} face(s)", normal=members[0].normal))
            continue
        name = ctx.sketch_names.get(sid)
        if name is None:
            raise Unsupported("its sketch was not rebuilt")
        if kind == "text":
            profiles: object = {"type": "text_regions", "links": text_links(ctx, members, name)}
            said = f"{len(members)} live text(s) of '{name}'"
        else:
            profiles = region_indexes(ctx, members, name)
            said = f"{len(members)} region(s) of '{name}'"
        out.append(Selection({"sketch": name, **picking(profiles)}, said, sketch=sid))
    return out


def _face_body(ctx: Context, pick: FusionPick, placement) -> str:
    """The one body the file names that has a face in the plane of the face picked, facing its way.

    The engine refuses a point on faces of two bodies, and a mesh kept beside the body it was drawn
    from has the same faces.
    """
    wanted = {"kind": "plane", "origin": pick.point, "normal": pick.normal}
    live = set(ctx.engine.body_names())
    holding = []
    for name in dict.fromkeys(n for n in ctx.body_names.values() if n in live):
        faces = ctx.engine.query("model.faces", {"body": name}).get("faces") or []
        if any(_same_surface(wanted, f, placement) for f in faces):
            holding.append(name)
    if len(holding) != 1:
        raise Unsupported(f"{len(holding)} bodies have a face in the plane of the face it takes")
    return holding[0]


def _placed(placement, point) -> list[float]:
    if placement is None:
        return [float(c) for c in point]
    return [sum(placement[i][k] * point[k] for k in range(3)) + placement[i][3] for i in range(3)]
