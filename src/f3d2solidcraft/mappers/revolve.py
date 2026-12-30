"""Revolve: a whole sketch or the regions it declares, turned about an axis of its sketch."""

from __future__ import annotations

import math
from itertools import combinations

from f3d2solidcraft.engine import CommandRefused, rolled_back
from f3d2solidcraft.geometry import UnsupportedGeometry, _cross, boundary_polygon, profile_polygon
from f3d2solidcraft.mappers import JOIN_TOUCHING, Context, Unsupported, definition, register
from f3d2solidcraft.mappers.components import holder_of, world_transform
from f3d2solidcraft.mappers.extrude import _infer_regions, declared_regions, engine_profiles, picking
from f3d2solidcraft.mappers.outputs import name_outputs, no_target
from f3d2solidcraft.mappers.params import follows
from f3d2solidcraft.model import Feature, Frame, Vec3
from f3d2solidcraft.oracle import OracleUnavailable
from f3d2solidcraft.reader.cadir11 import SHAPE_KINDS

_OPERATIONS = {"new_body": "new", "join": "join", "cut": "cut", "intersect": "intersect"}

# How far the axis may sit from the sketch's own origin and still be through it. The design
# declares its own linear tolerance — `mango para lima` says 1e-5 mm — and this is that order:
# inside it, Fusion itself cannot tell the two apart.
AXIS_ORIGIN_DUST = 1e-5
# How far the axis's direction may sit from one of the sketch's. The file writes these as exact 0.0
# and ±1.0, so this only has to be tight enough that a tilted axis never passes as a square one.
AXIS_DIRECTION_DUST = 1e-9


def sketch_axis(frame: Frame, origin: Vec3, direction: Vec3) -> tuple[str, float] | None:
    """The `solid.revolve` name for this axis in the **sketch's** own terms, or None if it has none.

    `solid.revolve` names an axis as `x` or `y` of the sketch, or `X`/`Y`/`Z` of the world. The
    world names were the obvious reading of a file that resolves its axis as an origin and a
    direction — and they are **wrong**, which the placement work found: the axis the file states is
    in the *component's* coordinates, exactly like the sketch, so naming it in the world's only
    agrees while the component sits at the identity. Once a placement moves the component, the
    engine answers `the Z axis does not lie in the sketch plane` — measured on `mango para lima`,
    where both revolves fell back the moment their component was placed (spec section 101).

    So the axis is named in the sketch's terms, which no placement can move it out of.
    `plane_spec` builds every sketch with `x` along the file's `u_axis` and `y` along
    `normal x u_axis`, so those two vectors are what the axis is compared against, through the
    sketch's own origin. The sign comes out with it: the engine turns the profile the right-hand
    way about the named axis, and the opposite direction turns the other way.
    """
    if any(abs(a - b) > AXIS_ORIGIN_DUST for a, b in zip(origin, frame.origin)):
        return None
    for name, candidate in (("x", frame.u_axis), ("y", _cross(frame.normal, frame.u_axis))):
        length = math.sqrt(sum(c * c for c in candidate))
        if length <= AXIS_DIRECTION_DUST:
            continue
        along = sum(a * b for a, b in zip(direction, candidate)) / length
        square = math.sqrt(sum(c * c for c in direction))
        if square > AXIS_DIRECTION_DUST and abs(abs(along / square) - 1.0) <= AXIS_DIRECTION_DUST:
            return name, math.copysign(1.0, along)
    return None


def _free_axis(ctx: Context, rev, frame: Frame) -> tuple[dict, float]:
    """An axis that is no axis of its sketch, as `{origin, dir}`, and the sign the turn takes.

    The file states it in the coordinates of the component holding the sketch, as it does the
    sketch, so it is carried into the world with that component's placement (see `sketch_axis` for
    what naming it in the world got wrong). The sign: Fusion turns the profile the right-hand way
    about its axis, and SolidCraft 0.75.0 turns it towards the sketch normal's side whatever way an
    `{origin, dir}` axis points (measured, kept as a tripwire). So the turn keeps its sign where a
    point of the profile moves along the normal under the right-hand turn, and flips it otherwise.
    """
    point = _profile_point(ctx, rev, frame)
    arm = [p - o for p, o in zip(point, rev.axis_origin)]
    motion = _cross(rev.axis_direction, arm)
    along = sum(m * n for m, n in zip(motion, frame.normal))
    if abs(along) <= AXIS_DIRECTION_DUST:
        raise Unsupported(
            "the profile of this revolve lies on its axis, so which way it turns is not decided"
        )
    placement = world_transform(ctx, holder_of(ctx, rev.sketch) or "")
    tip = [o + d for o, d in zip(rev.axis_origin, rev.axis_direction)]
    origin, tip = (_placed(placement, p) for p in (rev.axis_origin, tip))
    direction = [t - o for t, o in zip(tip, origin)]
    return {"origin": list(origin), "dir": direction}, math.copysign(1.0, along)


def _placed(placement, point) -> tuple[float, ...]:
    if placement is None:
        return tuple(float(c) for c in point)
    return tuple(sum(placement[i][k] * point[k] for k in range(3)) + placement[i][3] for i in range(3))


def _profile_point(ctx: Context, rev, frame: Frame) -> Vec3:
    """A point of the profile, in the sketch's component coordinates: the vertex of its first loop
    farthest from the axis, so that it is not a point on the axis itself."""
    sketch = ctx.design.sketches[rev.sketch]
    try:
        if rev.regions:
            polygon = profile_polygon(sketch, rev.regions[0][0])
        elif rev.trimmed_boundaries and rev.trimmed_boundaries[0]:
            polygon = boundary_polygon(sketch, rev.trimmed_boundaries[0])
        elif rev.fusion_picks and rev.fusion_picks[0].rings:
            polygon = list(rev.fusion_picks[0].rings[0])
        elif sketch.profiles:
            polygon = profile_polygon(sketch, 0)
        else:
            raise Unsupported("the sketch of this revolve has no loop to tell which way it turns")
    except UnsupportedGeometry as exc:
        raise Unsupported(str(exc)) from None
    v_axis = _cross(frame.normal, frame.u_axis)
    points = [
        tuple(o + u * a + v * b for o, a, b in zip(frame.origin, frame.u_axis, v_axis)) for u, v in polygon
    ]
    norm = math.sqrt(sum(d * d for d in rev.axis_direction))

    def distance(p) -> float:
        arm = [a - o for a, o in zip(p, rev.axis_origin)]
        return math.sqrt(sum(c * c for c in _cross(rev.axis_direction, arm))) / norm

    return max(points, key=distance)


@register("Revolve")
@definition("revolve")
def map_revolve(feature: Feature, ctx: Context) -> tuple[str, list[str]] | list[str]:
    """Rebuild a revolve of a sketch's regions about an axis of its sketch.

    Measured over the corpus under cadmpeg 0.6.8, that is the only revolve the file resolves at all:
    2 of 5, both in `mango para lima`, both a full turn of a whole sketch into a new body about the
    Z axis. The other 3 come back `unresolved` — `Caja parametrica v2`'s two and this file's third —
    and carry no recipe to read, so they are refused by saying exactly that.

    The leverage is the cascade behind them, which was measured before the mapper was written: of
    `mango para lima`'s 18 fallback features, **two** are the file's own gaps (these revolves) and
    the other 16 read "builds on a body that is already a fallback import". Both of the design's
    bodies are born in a revolve, so the whole timeline hung off these two features.
    """
    rev = feature.revolve
    if rev is None:
        raise Unsupported(
            f"cadmpeg decoded this revolve as {feature.definition_kind!r}, so the file hands over "
            "no profile, axis or angle to rebuild it from"
        )
    if rev.construction != "resolved":
        # Before every other field, because an unresolved construction leaves them all empty and
        # any of the checks below would then blame a field the file never filled in.
        raise Unsupported(
            f"the file resolves this revolve's construction to {rev.construction!r}, so it hands "
            "over no profile, axis or angle to rebuild it from"
        )
    if not rev.solid:
        raise Unsupported("this revolve makes a surface, not a solid")
    if rev.profile_kind not in ("sketch", "sketch_regions") and not rev.fusion_picks:
        raise Unsupported(f"revolve profile kind {rev.profile_kind}")
    if rev.sketch is None:
        raise Unsupported("the file names no sketch for this revolve's profile")
    if rev.extent_kind != "one_sided" or rev.angle_rad is None:
        raise Unsupported(f"revolve extent {rev.extent_kind}")
    if rev.op not in _OPERATIONS:
        raise Unsupported(f"revolve operation {rev.op}")
    if rev.axis_origin is None or rev.axis_direction is None:
        raise Unsupported("the file resolves no axis for this revolve")
    sketch_name = ctx.sketch_names.get(rev.sketch)
    if sketch_name is None:
        raise Unsupported("its sketch was not rebuilt")
    frame = ctx.design.sketches[rev.sketch].frame
    if frame is None:
        raise Unsupported("the file resolves no plane for this revolve's sketch, so its axes are unknown")
    named = sketch_axis(frame, rev.axis_origin, rev.axis_direction)
    if named is not None:
        axis, sign = named
    else:
        axis, sign = _free_axis(ctx, rev, frame)
    if rev.sketch in ctx.partial_sketches and not rev.fusion_picks:
        # Same reason as an extrude's (spec section 87): the sketch is in the design but short an
        # entity this converter cannot draw, so turning it would turn a profile Fusion did not have.
        raise Unsupported("its sketch is missing an entity this converter cannot draw")
    operation = _OPERATIONS[rev.op]
    targets = [ctx.body_names[o] for o in feature.outputs if o in ctx.body_names]
    if operation != "new" and not targets:
        raise no_target(ctx, operation)
    warnings: list[str] = []
    turn = {
        "axis": axis,
        "angle": follows(ctx, feature, "AlongAngle", math.degrees(rev.angle_rad) * sign, "deg")
        or f"{math.degrees(rev.angle_rad) * sign:.10g} deg",
    }
    # Declared regions are translated by curve id, as an extrude's are, and refused when they cannot
    # be. A `sketch` profile is a pick the file leaves opaque within the sketch: the whole sketch only
    # when it holds one region. With several, which of them Fusion turned is not in the file: read
    # as all of them, the public `mango para lima`'s first revolve turned its bore solid and was
    # reported exact. They are measured against the original as an extrude's are: `inferred`.
    profiles: object = "all"
    inferred = False
    if rev.fusion_picks:
        from f3d2solidcraft.mappers.picks import selections

        taken = selections(ctx, rev.fusion_picks)
        if len(taken) != 1 or taken[0].sketch is None:
            raise Unsupported(f"it turns {' and '.join(s.said for s in taken)}, and one sketch is read")
        profiles = taken[0].params["profiles"]
        warnings.append(f"its profile is Fusion's own: {taken[0].said}")
    elif rev.profile_kind == "sketch_regions":
        sketch = ctx.design.sketches[rev.sketch]
        profiles, warnings = declared_regions(
            ctx, "revolve", rev, sketch, engine_profiles(ctx, sketch_name), warnings
        )
    elif len(engine_profiles(ctx, sketch_name)) > 1:
        profiles, warnings = _shaped_regions(ctx, rev, sketch_name, turn, operation, targets) or (
            _measured_regions(ctx, feature, sketch_name, turn, operation, targets)
        )
        inferred = True
    params = {
        "sketch": sketch_name,
        **picking(profiles),
        **turn,
        "operation": operation,
        "name": feature.name,
        "touching": JOIN_TOUCHING,
    }
    if operation != "new":
        params["targets"] = targets
    out = ctx.engine.execute("solid.revolve", params)
    name_outputs(feature, ctx, out, warnings)
    return ("inferred", warnings) if inferred else warnings


# Most regions whose every non-empty subset is built once to find the one whose body is the file's:
# 2^6 - 1 = 63 revolves, each undone.
MAX_SHAPED_REGIONS = 6
# How close a cylinder's radius must be to the file's to count as the same face.
RADIUS_DUST = 1e-3


def _shaped_regions(
    ctx: Context, rev, sketch_name: str, turn: dict, operation: str, targets: list[str]
) -> tuple[list[int], list[str]] | None:
    """The one set of regions whose revolve leaves the body the file's state after it holds, or None.

    The file leaves the pick opaque but keeps the body the revolve made: how many planes, cones,
    tori and spheres it has and each cylinder's radius (freeform faces are not counted: SolidCraft
    splits a closed one where Fusion keeps it whole). Each subset of the sketch's regions is turned
    and undone, and the one set that leaves that same body is the profile. Read on the public
    `mango para lima`: its second revolve's sketch has 2 regions, region 0 alone lacks the file's
    cone, both together give its 4 planes, its cone and its cylinders of r 6 and 9.
    None when the file has no such body, the sketch has too many regions, or not exactly one set fits.
    """
    total = len(engine_profiles(ctx, sketch_name))
    if rev.output_kinds is None or total > MAX_SHAPED_REGIONS:
        return None
    wanted = (dict(rev.output_kinds), rev.output_cylinders)
    scored = []
    for size in range(1, total + 1):
        for subset in combinations(range(total), size):
            shape = _turned_shape(ctx, sketch_name, list(subset), turn, operation, targets)
            if shape is not None:
                scored.append((shape_distance(shape, wanted), list(subset)))
    scored.sort(key=lambda item: item[0])
    # Only a set whose body is the file's on every count, and the only such set: a near miss is no
    # answer. Read on the public `mango para lima`: on its first revolve the handle's region gives
    # one cone more than Fusion's and the bore's two faces off, so neither is taken and it falls back.
    if not scored or scored[0][0] != 0 or (len(scored) > 1 and scored[1][0] == 0):
        return None
    best = scored[0][1]
    said = (
        f"the file leaves the profile opaque within a sketch of {total} regions; regions {best} are "
        "the one set whose revolve leaves the body the file has after it (each analytic face kind "
        "counted, each cylinder radius)"
    )
    return best, [said]


def _turned_shape(
    ctx: Context, sketch_name: str, subset: list[int], turn: dict, operation: str, targets: list[str]
) -> tuple[dict[str, int], tuple[float, ...]] | None:
    """The analytic face counts and cylinder radii of the body this subset's revolve leaves."""
    params = {
        "sketch": sketch_name,
        **picking(subset),
        **turn,
        "operation": operation,
        "name": "f3d2solidcraft trial",
        "touching": JOIN_TOUCHING,
    }
    if operation != "new":
        params["targets"] = targets
    depth = ctx.engine.undo_depth()
    with rolled_back(ctx.engine, depth):
        try:
            out = ctx.engine.execute("solid.revolve", params)
        except CommandRefused:
            return None
        body = targets[0] if operation != "new" else (out.get("created_bodies") or [None])[0]
        if body is None:
            return None
        faces = ctx.engine.query("model.faces", {"body": body}).get("faces") or []
    kinds = {k: sum(1 for f in faces if f.get("surface_type") == k) for k in SHAPE_KINDS}
    radii = sorted(
        float(f["cylinder"]["radius"])
        for f in faces
        if f.get("surface_type") == "cylinder" and f.get("cylinder")
    )
    return kinds, tuple(radii)


def shape_distance(a: tuple, b: tuple) -> int:
    """How many analytic faces two bodies differ by: per kind, and per cylinder radius unmatched."""
    kinds_a, radii_a = a
    kinds_b, radii_b = b
    apart = sum(abs(kinds_a.get(k, 0) - kinds_b.get(k, 0)) for k in SHAPE_KINDS)
    left = list(radii_b)
    for r in radii_a:
        match = next((x for x in left if math.isclose(r, x, abs_tol=RADIUS_DUST)), None)
        if match is None:
            apart += 1
        else:
            left.remove(match)
    return apart + len(left)


def _measured_regions(
    ctx: Context, feature: Feature, sketch_name: str, turn: dict, operation: str, targets: list[str]
) -> tuple[list[int], list[str]]:
    """The regions of a sketch the file leaves opaque, measured against the original."""
    total = len(engine_profiles(ctx, sketch_name))
    if ctx.oracle is None:
        raise Unsupported(
            f"the file leaves this revolve's profile opaque within a sketch of {total} regions, so "
            "which of them Fusion turned is not in the file and there is no original to measure them against"
        )
    try:
        picks, total, warnings = _infer_regions(
            ctx, feature, sketch_name, turn, operation, targets, command="solid.revolve"
        )
    except OracleUnavailable as exc:
        raise Unsupported(f"the original solid could not be measured: {exc}") from None
    except Unsupported as exc:
        raise Unsupported(
            f"the file leaves this revolve's profile opaque within a sketch of {total} regions; no set "
            f"of them leaves the body the file has after it on every face count, and measuring them "
            f"against the original gave no answer: {exc}"
        ) from None
    said = (
        f"the file leaves the profile opaque within a sketch of {total} regions, so {len(picks)} of "
        "them were measured against the original"
    )
    return picks, [said, *warnings]
