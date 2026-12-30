"""Sweep: a sketch profile moved along a path of sketch curves or of a body's edges."""

from __future__ import annotations

from f3d2solidcraft.mappers import JOIN_TOUCHING, Context, Unsupported, definition, register
from f3d2solidcraft.mappers.components import placed_point
from f3d2solidcraft.mappers.extrude import declared_regions, engine_profiles, picking
from f3d2solidcraft.mappers.outputs import name_outputs, no_target
from f3d2solidcraft.mappers.picks import region_indexes
from f3d2solidcraft.model import Feature, Sweep

_OPERATIONS = {"new_body": "new", "join": "join", "cut": "cut", "intersect": "intersect"}
#: How far from the whole path (1 along, 0 against) a sweep's extent may read and still be it.
WHOLE_PATH_DUST = 1e-9


def _path(ctx: Context, sweep: Sweep) -> dict:
    """The path as `solid.sweep` takes it: a sketch's curves in the file's order, or a body's edges."""
    if sweep.path_kind == "sketch_curves":
        holders = {
            sid
            for entity in sweep.path_entities
            for sid, sketch in ctx.design.sketches.items()
            if any(e.id == entity for e in sketch.entities)
        }
        if len(holders) != 1:
            raise Unsupported(
                f"the curves of this sweep's path lie in {len(holders)} sketches, and one is read"
            )
        (sid,) = holders
        name = ctx.sketch_names.get(sid)
        drawn = [ctx.curve_ids.get(entity) for entity in sweep.path_entities]
        if name is None or not all(drawn):
            raise Unsupported("the sketch of this sweep's path, or a curve of it, was not drawn")
        return {"path_sketch": name, "path": [curve for curves in drawn for curve in curves]}
    if sweep.path_kind == "edges":
        bodies = set(sweep.path_bodies)
        if len(bodies) != 1 or len(sweep.path_points) != len(sweep.path_bodies):
            raise Unsupported(f"the edges of this sweep's path lie on {len(bodies)} bodies, and one is read")
        name = ctx.body_names.get(bodies.pop())
        if name is None:
            raise Unsupported("the body whose edges are this sweep's path was not rebuilt natively")
        return {"path_body": name, "path_edges": [list(placed_point(ctx, p)) for p in sweep.path_points]}
    raise Unsupported(f"this sweep's path is {sweep.path_kind!r}, and sketch curves or body edges are read")


@register("Sweep")
@definition("sweep")
def map_sweep(feature: Feature, ctx: Context) -> list[str]:
    """One `solid.sweep` of the profile's regions along the whole path, square to it as it turns.

    Read only as Fusion's plain sweep: a solid, the whole path one way (`along` 1, `against` 0), the
    profile following the path, no guide rail, twist or scale. The regions are matched as an
    extrude's are (`declared_regions`); a join or a cut works on the bodies the file resolves.
    """
    sweep = feature.sweep
    if sweep is None:
        raise Unsupported(f"cadmpeg decoded this sweep as {feature.definition_kind!r}")
    if not sweep.solid:
        raise Unsupported("this sweep makes a surface, not a solid")
    if sweep.op not in _OPERATIONS:
        raise Unsupported(f"sweep operation {sweep.op}")
    if sweep.guides or sweep.other_controls or sweep.orientation != "follow_path":
        raise Unsupported(
            f"this sweep has {sweep.guides} guide(s), orientation {sweep.orientation!r} and controls "
            f"{list(sweep.other_controls)}; a plain sweep following its path is read"
        )
    # The whole path: all of it along from the profile, and none or all of it against (a profile
    # part way along a path sweeps both ways to its ends, which is what the engine does with a chain).
    if (
        sweep.along is None
        or sweep.against is None
        or abs(sweep.along - 1.0) > WHOLE_PATH_DUST
        or min(abs(sweep.against), abs(sweep.against - 1.0)) > WHOLE_PATH_DUST
    ):
        raise Unsupported(f"this sweep runs {sweep.along} of its path along and {sweep.against} against it")
    if (sweep.profile_kind != "sketch_regions" and not sweep.fusion_picks) or sweep.sketch is None:
        raise Unsupported(f"sweep profile kind {sweep.profile_kind}")
    sketch_name = ctx.sketch_names.get(sweep.sketch)
    if sketch_name is None or sweep.sketch in ctx.partial_sketches:
        raise Unsupported("the sketch of its profile was not drawn whole")
    path = _path(ctx, sweep)
    operation = _OPERATIONS[sweep.op]
    targets = [ctx.body_names[t] for t in sweep.targets or feature.outputs if t in ctx.body_names]
    if operation != "new" and not targets:
        raise no_target(ctx, operation)
    sketch = ctx.design.sketches[sweep.sketch]
    if sweep.fusion_picks:
        profiles = region_indexes(ctx, list(sweep.fusion_picks), sketch_name)
        warnings = [f"its profile is Fusion's own: {len(profiles)} region(s) of '{sketch_name}'"]
    else:
        profiles, warnings = declared_regions(
            ctx, "sweep", sweep, sketch, engine_profiles(ctx, sketch_name), []
        )
    params = {
        "sketch": sketch_name,
        **picking(profiles),
        **path,
        "operation": operation,
        "name": feature.name,
        "touching": JOIN_TOUCHING,
    }
    if operation != "new":
        params["targets"] = targets
    name_outputs(feature, ctx, ctx.engine.execute("solid.sweep", params), warnings)
    return warnings
