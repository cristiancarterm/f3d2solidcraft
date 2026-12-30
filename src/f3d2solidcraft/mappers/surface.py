"""Surface Patch and Surface Stitch: a flat face closing an open edge loop, and sheets sewn into one body."""

from __future__ import annotations

from f3d2solidcraft.mappers import Context, Unsupported, definition, register
from f3d2solidcraft.mappers.components import placed_point
from f3d2solidcraft.mappers.outputs import name_outputs
from f3d2solidcraft.mappers.params import named_length
from f3d2solidcraft.model import Feature


@register("SurfacePatch")
@definition("patch")
def map_patch(feature: Feature, ctx: Context) -> list[str]:
    """One `surface.patch` on the edges the file resolves, each picked by the points along it.

    Read only where the file's own patch is a plane. A flat loop has one flat patch, whatever the
    continuity asked of its edges, and `surface.patch` makes exactly that plane; over any other loop
    each program fits a surface of its own, so SolidCraft's would not be Fusion's.
    """
    patch = feature.patch
    if patch is None:
        raise Unsupported(f"cadmpeg decoded this patch as {feature.definition_kind!r}")
    if patch.bounds != "loops":
        raise Unsupported(f"this patch is bounded by a {patch.bounds!r}, and body edges are read")
    if patch.inner_loops or patch.passing:
        raise Unsupported(
            f"this patch has {patch.inner_loops} inner boundary(ies) and "
            f"{'passes' if patch.passing else 'does not pass'} through other geometry; one outer loop is read"
        )
    if not patch.edge_points or not all(patch.edge_points):
        raise Unsupported("the file does not resolve every edge this patch is bounded by")
    if patch.surface != "plane":
        raise Unsupported(
            f"the file's patch is a {patch.surface or 'surface it does not give'}, not a plane, and "
            "SolidCraft fits a surface of its own over such a loop"
        )
    bodies = set(patch.edge_bodies)
    if len(bodies) != 1:
        raise Unsupported(f"the edges of this patch lie on {len(bodies)} bodies, and one is read")
    name = ctx.body_names.get(bodies.pop())
    if name is None:
        raise Unsupported("the body whose edges bound this patch was not rebuilt")
    warnings: list[str] = []
    out = ctx.engine.execute(
        "surface.patch",
        {
            "body": name,
            "edges": [list(placed_point(ctx, p)) for along in patch.edge_points for p in along],
            "name": feature.name,
        },
    )
    name_outputs(feature, ctx, out, warnings)
    return warnings


@register("SurfaceStitch")
@definition("knit")
def map_stitch(feature: Feature, ctx: Context) -> list[str]:
    """One `surface.stitch` of the bodies the file lists, at its tolerance: a solid when they close.

    Both programs make a solid of sheets that close, so whether this one came out closed is checked
    against the body the file has after the stitch. The bodies sewn in end here, in Fusion too.
    """
    stitch = feature.stitch
    if stitch is None:
        raise Unsupported(f"cadmpeg decoded this stitch as {feature.definition_kind!r}")
    if len(stitch.bodies) < 2:
        raise Unsupported(f"the file resolves {len(stitch.bodies)} of the bodies this stitch sews together")
    if stitch.tolerance is None or stitch.solid is None:
        raise Unsupported("the file does not give this stitch's tolerance and the one body it leaves")
    missing = [b for b in stitch.bodies if b not in ctx.body_names]
    if missing:
        raise Unsupported(
            f"{len(missing)} of the {len(stitch.bodies)} bodies this stitch sews together were not rebuilt"
        )
    params = {
        "bodies": [ctx.body_names[b] for b in stitch.bodies],
        "tolerance": named_length(ctx, stitch.tolerance_param, stitch.tolerance)
        or f"{stitch.tolerance:.10g} mm",
        "allow_open": not stitch.solid,
        "name": feature.name,
    }
    out = ctx.engine.execute("surface.stitch", params)
    touched = [*(out.get("created_bodies") or []), *(out.get("changed_bodies") or [])]
    if len(touched) != 1:
        raise Unsupported(f"the stitch left {len(touched)} bodies where the file has one")
    (reading,) = ctx.engine.body_readings(touched)
    if (reading.get("closed") is True) != stitch.solid:
        raise Unsupported(
            f"the stitch left {'a closed' if reading.get('closed') else 'an open'} body where the "
            f"file has {'a solid' if stitch.solid else 'an open one'}"
        )
    for body in stitch.bodies:
        ctx.body_names.pop(body)
    warnings: list[str] = []
    name_outputs(feature, ctx, out, warnings)
    return warnings
