"""Pattern: a mirror or an array of a seed. Read in full, and refused by what the file leaves out."""

from __future__ import annotations

import math

from f3d2solidcraft.engine import CommandRefused
from f3d2solidcraft.mappers import Context, Unsupported, definition, register
from f3d2solidcraft.mappers.faces import found_faces
from f3d2solidcraft.mappers.outputs import name_outputs
from f3d2solidcraft.mappers.params import named_length
from f3d2solidcraft.model import Feature


@register("Mirror")
@definition("pattern")
def map_pattern(feature: Feature, ctx: Context) -> tuple[str, list[str]] | list[str]:
    """Build a mirror of bodies about the plane CADIR 11 resolves; refuse any other pattern by what is missing.

    Since lot 3 a mirror whose seed bodies were rebuilt and whose plane is resolved is built (`_mirror`):
    all three of `Caja parametrica v2` are. What follows is the history of the refusals.

    The corpus holds one — `Caja parametrica v2`'s `Mirror 4`, ordinal 33 — and it is the clearest
    *half* recipe in the file. The seed is `resolved` and names a body id; the pattern itself comes
    back `{"kind": "unresolved", "form": "mirror"}`. So the file says it is a mirror and does not say
    about what plane, and a plane is not guessable: a mirror built about the wrong one is a body in
    the wrong place, reported as a rebuild.

    There is no mapper-shaped gap behind this, which is the whole reason the mapper exists:
    `replay._unmapped` said *"no mapper for Mirror (cadmpeg decoded it as pattern)"*, which reads as
    this converter's work still to do. It is not — sections 109 and 113 made the same point for
    `Combine` and for the loft.

    And **the seed is out of reach too**, which the refusals below say in order. Measured on that
    feature (spec section 116):

    | | |
    | --- | --- |
    | the seed id | `…smbh/brep:entity#4` |
    | what produces it in the file | `Combine 3`, **ordinal 46** — thirteen later |
    | `ctx.body_names` at ordinal 33 | **empty**: 11 features have already fallen |
    | that body at ordinal 33 | **already condemned** |

    So an operand the file calls `resolved` is not the same as one the replay can reach. The plane is
    named first all the same, because it is the half that is missing from the *file* — the seed is
    missing from this *run*, and a file whose earlier features all rebuilt would have it.
    """
    pattern = feature.pattern
    if pattern is None:
        raise Unsupported(
            f"cadmpeg decoded this pattern as {feature.definition_kind!r}, so the file hands over "
            "neither a seed nor a pattern to rebuild it from"
        )
    if pattern.pattern_kind != "resolved":
        raise Unsupported(
            f"the file says this is a {pattern.form} pattern and resolves nothing of the pattern "
            f"itself ({pattern.pattern_kind!r}), so there is no plane, axis or count to build it "
            "about — and none of those is guessable"
        )
    if pattern.form == "circular" and pattern.seed_kind == "faces":
        return _circular_faces(feature, ctx)
    if pattern.seed_kind == "features" and pattern.form in ("mirror", "circular"):
        return _of_features(feature, ctx)
    if pattern.seed_kind != "bodies" or not pattern.seed_bodies:
        raise Unsupported(
            f"this {pattern.form} pattern takes its seed as {pattern.seed_kind!r}, which names no "
            "body of the design"
        )
    missing = [b for b in pattern.seed_bodies if b not in ctx.body_names]
    if missing:
        raise Unsupported(
            f"the {len(missing)} seed body(ies) of this {pattern.form} pattern were not rebuilt, so "
            "there is nothing here to pattern"
        )
    if pattern.form == "mirror" and pattern.mirror_origin is not None and pattern.mirror_normal is not None:
        return _mirror(feature, ctx)
    # A rectangular, circular or path pattern of bodies has no case to measure it against yet.
    raise Unsupported(
        f"this {pattern.form} pattern resolves its seed and its pattern, which no case in the "
        "corpus does, so the geometry to build it from has never been read"
    )


def _mirror(feature: Feature, ctx: Context) -> list[str]:
    """Mirror the seed bodies about the plane CADIR 11 resolves, joined to them or not.

    The plane is stated in the coordinates of the component the seed belongs to (a public design
    mirrors about that component's own YZ plane), so it is carried to the world by the placement the
    replay applied to that component; before the timeline's first assembly feature none is applied
    and it is used as it is.
    """
    from f3d2solidcraft.mappers.components import holder_of, world_transform

    pattern = feature.pattern
    holders = {holder_of(ctx, b) for b in pattern.seed_bodies}
    if len(holders) != 1:
        raise Unsupported(f"the seeds of this mirror belong to {len(holders)} components, each its own plane")
    placement = world_transform(ctx, next(iter(holders)) or "")
    origin, normal = list(pattern.mirror_origin), list(pattern.mirror_normal)
    if placement is not None:
        origin = [sum(placement[i][k] * origin[k] for k in range(3)) + placement[i][3] for i in range(3)]
        normal = [sum(placement[i][k] * normal[k] for k in range(3)) for i in range(3)]
    params = {
        "bodies": [ctx.body_names[b] for b in pattern.seed_bodies],
        "plane": {"origin": origin, "normal": normal},
        "combine": pattern.join,
        "name": feature.name,
    }
    warnings: list[str] = []
    out = ctx.engine.execute("solid.mirror", params)
    name_outputs(feature, ctx, out, warnings)
    return warnings


def _seed_of(feature: Feature, ctx: Context) -> tuple[dict, list[str]]:
    """What the engine is handed to repeat a pattern's seed features, and what was said about it.

    The features themselves, by the engine's names for them, unless they are every feature that made
    and changed the bodies they touch: then repeating them is repeating those bodies, which the
    engine does for any feature (it repeats a shell only as the body it hollowed).
    """
    pattern = feature.pattern
    seeds = set(pattern.seed_features)
    seeded = [f for f in ctx.design.features if f.item in seeds]
    bodies = sorted({b for f in seeded for b in f.outputs})
    alone = (
        bodies
        and len(seeded) == len(seeds)
        and all(b in ctx.body_names for b in bodies)
        and all(
            f.item in seeds
            for f in ctx.design.features
            if f.ordinal < feature.ordinal and set(f.outputs) & set(bodies)
        )
    )
    if alone:
        said = f"the seed features are every feature that made and changed its {len(bodies)} body(ies): those are repeated"
        return {"bodies": [ctx.body_names[b] for b in bodies]}, [said]
    names = ctx.engine.timeline_names()
    return {
        "features": [names[e] for i in pattern.seed_features for e in ctx.timeline_of[i] if e in names]
    }, []


def _of_features(feature: Feature, ctx: Context) -> list[str]:
    """A mirror or circular pattern that repeats features: the engine repeats them by their names.

    The features are found by the timeline entries the replay recorded for each (`timeline_of`), so
    by the engine's own names for them; the plane or the axis is the one CADIR 11 resolves, used as
    it is (a features pattern belongs to the component its features are authored in, which is the
    one the replay has active).
    """
    pattern = feature.pattern
    if not pattern.seed_features:
        raise Unsupported("the file names no feature for this pattern to repeat")
    missing = [i for i in pattern.seed_features if not ctx.timeline_of.get(i)]
    if missing:
        raise Unsupported(
            f"{len(missing)} of the {len(pattern.seed_features)} features this pattern repeats were not rebuilt"
        )
    seed, warnings = _seed_of(feature, ctx)
    if pattern.form == "mirror":
        if pattern.mirror_origin is None or pattern.mirror_normal is None:
            raise Unsupported("the file resolves no plane for this mirror")
        params = {
            **seed,
            "plane": {"origin": list(pattern.mirror_origin), "normal": list(pattern.mirror_normal)},
            "name": feature.name,
        }
        command = "solid.mirror"
    else:
        if pattern.axis_origin is None or pattern.axis_direction is None:
            raise Unsupported("the file resolves no axis for this circular pattern")
        if pattern.count is None or pattern.angle_rad is None:
            raise Unsupported("the file gives this circular pattern no count or no angle")
        degrees = math.degrees(pattern.angle_rad)
        params = {
            **seed,
            "axis": {"origin": list(pattern.axis_origin), "dir": list(pattern.axis_direction)},
            "count": named_length(ctx, pattern.count_param, pattern.count, "") or round(pattern.count),
            "angle": named_length(ctx, pattern.angle_param, degrees, "deg") or f"{degrees:.10g} deg",
            "name": feature.name,
        }
        command = "solid.pattern.circular"
    try:
        out = ctx.engine.execute(command, params)
    except CommandRefused as exc:
        raise Unsupported(
            f"{command} refused to repeat {', '.join(next(iter(seed.values())))}: {exc.message}"
        ) from None
    name_outputs(feature, ctx, out, warnings)
    return warnings


def _circular_faces(feature: Feature, ctx: Context) -> tuple[str, list[str]] | list[str]:
    """A circular pattern of faces (a boss or a pocket): `solid.pattern.circular` with `faces`.

    The faces are found on the rebuilt body as an offset's are (`found_faces`), the axis is the one
    CADIR 11 resolves, carried to the world by the placement of the faces' component, and the count
    and angle follow the parameters the file names where the engine computes them to the same value.
    """
    from f3d2solidcraft.mappers.components import holder_of, world_transform

    pattern = feature.pattern
    if not pattern.seed_faces or len(pattern.seed_face_surfaces) != len(pattern.seed_faces):
        raise Unsupported("the file does not resolve the faces this pattern copies in its input state")
    if pattern.axis_origin is None or pattern.axis_direction is None:
        raise Unsupported("the file resolves no axis for this circular pattern")
    if pattern.count is None or pattern.angle_rad is None:
        raise Unsupported("the file gives this circular pattern no count or no angle")
    name, points, _count = found_faces(
        ctx, pattern.seed_face_surfaces, pattern.seed_face_bodies, "pattern copies", "solid.pattern.circular"
    )
    placement = world_transform(ctx, holder_of(ctx, pattern.seed_face_bodies[0]) or "")
    origin, direction = list(pattern.axis_origin), list(pattern.axis_direction)
    if placement is not None:
        origin = [sum(placement[i][k] * origin[k] for k in range(3)) + placement[i][3] for i in range(3)]
        direction = [sum(placement[i][k] * direction[k] for k in range(3)) for i in range(3)]
    degrees = math.degrees(pattern.angle_rad)
    params = {
        "faces": points,
        "body": name,
        "axis": {"origin": origin, "dir": direction},
        "count": named_length(ctx, pattern.count_param, pattern.count, "") or round(pattern.count),
        "angle": named_length(ctx, pattern.angle_param, degrees, "deg") or f"{degrees:.10g} deg",
        "name": feature.name,
    }
    warnings: list[str] = []
    try:
        out = ctx.engine.execute("solid.pattern.circular", params)
    except CommandRefused as exc:
        maker = pattern.seed_face_maker
        if maker is None or not ctx.timeline_of.get(maker):
            raise
        # The faces are exactly what one earlier feature made (reader, `_face_maker`): that feature is
        # repeated instead, about the same axis, the same count over the same angle.
        names = ctx.engine.timeline_names()
        made = [names[e] for e in ctx.timeline_of[maker] if e in names]
        params = {**{k: v for k, v in params.items() if k not in ("faces", "body")}, "features": made}
        out = ctx.engine.execute("solid.pattern.circular", params)
        warnings.append(
            f"the engine would not repeat the faces ({exc.message}); the feature that made exactly those "
            f"faces, {', '.join(made)}, is repeated instead"
        )
        name_outputs(feature, ctx, out, warnings)
        return ("inferred", warnings)
    name_outputs(feature, ctx, out, warnings)
    return warnings
