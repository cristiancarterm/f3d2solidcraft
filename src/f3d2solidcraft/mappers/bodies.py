"""Delete, split and paste of whole bodies.

Three families cadmpeg types. A delete and a paste are refused by the bodies the file does not
name (spec section 117). A split is rebuilt where CADIR 11 resolves its target body and its plane.
"""

from __future__ import annotations

from f3d2solidcraft.mappers import Context, Unsupported, definition, register
from f3d2solidcraft.mappers.components import placed_point
from f3d2solidcraft.mappers.planes import plane_for
from f3d2solidcraft.model import Feature


def _recipe(feature: Feature, family: str) -> object:
    """The body operation the reader parsed, or a refusal naming the decoder."""
    op = feature.body_op
    if op is None:
        raise Unsupported(
            f"cadmpeg decoded this {family} as {feature.definition_kind!r}, so the file hands over "
            "no bodies to work on"
        )
    return op


@register("RemoveBody")
@definition("delete_body")
def map_delete_body(feature: Feature, ctx: Context) -> list[str]:
    """Refuse a delete by the bodies it does not name.

    Both of the corpus's (`corpus-03`, ordinals 51 and 53) state the mode — `delete_selected` —
    and name the bodies as a `native` operand group: one opaque id, no body list. So *that* it
    deletes a selection is in the file and *which* selection is not, and deleting the wrong body is
    not a near miss.

    Worth saying for whoever reads this next: a delete is the one family where the result could in
    principle be read off the original instead, since a body the design does not end with is a
    candidate. That is not done, and the reason is in section 92's rule: the bodies that end up
    missing are already brought back by the fallback import, so a guess here would trade a body the
    user has for a body we picked.
    """
    op = _recipe(feature, "delete")
    raise Unsupported(
        f"the file names the bodies to delete as a {op.operand_kind!r} operand group and lists "
        f"{op.operand_bodies} of them, so which bodies this "
        f"{op.mode or 'delete'} removes is not in the file"
    )


@register("Split")
@definition("split_body")
def map_split_body(feature: Feature, ctx: Context) -> list[str]:
    """Split one body along a plane with `solid.split_body`, each piece under the file's body id.

    CADIR 11 resolves the target body and the plane (a datum plane's frame or an origin plane), and
    the state after the split gives each body it leaves with a point of it off the plane. The engine
    keeps the body's name on a piece of its own choice, the larger, and which piece holds the target's
    point says which id each name stands for. It is not told where to keep the name (`keep_name_at`):
    that is a fixed point, which a changed parameter can leave outside every piece, and the split then
    fails with all that follows it. A split that leaves more than two bodies is refused: two points
    do not name three pieces.
    """
    op = _recipe(feature, "split")
    if op.tool_kind != "plane":
        raise Unsupported(f"its tool is {op.tool_kind!r}, and only a plane is read")
    if op.tool_frame is None:
        raise Unsupported("the file does not resolve the plane this split cuts along")
    if len(op.targets) != 1:
        raise Unsupported(
            f"the file resolves {len(op.targets)} target bodies for this split, and solid.split_body "
            "takes one"
        )
    (target,) = op.targets
    name = ctx.body_names.get(target)
    if name is None:
        raise Unsupported("its body was not rebuilt natively")
    points = dict(op.pieces)
    others = [body for body in points if body != target]
    if points.get(target) is None or len(others) != 1 or points[others[0]] is None:
        raise Unsupported(
            f"the file gives {len(points)} piece(s) for this split, with a point off the plane for "
            f"{sum(p is not None for p in points.values())}; one point on each of two pieces is read"
        )
    out = ctx.engine.execute(
        "solid.split_body",
        {
            "body": name,
            "plane": plane_for(ctx, op.tool_datum, op.tool_frame),
            "name": feature.name,
        },
    )
    created = list(out.get("created_bodies") or [])
    if len(created) != 1:
        raise Unsupported(f"the split of {name!r} made {len(created)} new bodies where the file has one")
    asked = {"body": name, "points": [list(placed_point(ctx, points[target]))]}
    (place,) = ctx.engine.query("inspect.classify_points", asked)["results"]
    kept = place["class"] != "outside"
    ctx.body_names[target], ctx.body_names[others[0]] = (name, created[0]) if kept else (created[0], name)
    ctx.orphan_bodies = ()
    return []


@register("CopyPasteBodies")
@definition("insert_bodies")
def map_insert_bodies(feature: Feature, ctx: Context) -> list[str]:
    """Refuse a paste of bodies by the list the file calls resolved and does not fill.

    The corpus's one (`corpus-03` ordinal 56) states `bodies: {kind: "resolved", value: {native:
    …}}`: the word is `resolved` and what is under it is a single opaque id, with no body among
    them. That is section 116's lesson a second time — `resolved` in the file is a claim about the
    file's own record, not about anything this converter can reach.
    """
    op = _recipe(feature, "paste of bodies")
    raise Unsupported(
        f"the file calls this paste's body list {op.operand_kind!r} and lists {op.operand_bodies} "
        "bodies under it, so which bodies are pasted is not in the file"
    )
