"""Draft: tilt faces about a neutral plane by the angle the file states, along its pull direction."""

from __future__ import annotations

import math

from f3d2solidcraft.mappers import Context, Unsupported, definition, register
from f3d2solidcraft.mappers.components import placed_point
from f3d2solidcraft.mappers.faces import found_faces
from f3d2solidcraft.mappers.outputs import name_outputs
from f3d2solidcraft.mappers.params import named_length
from f3d2solidcraft.model import Feature, Vec3


def _placed_direction(ctx: Context, direction: Vec3) -> list[float]:
    """A direction the file states in a component's coordinates, carried into the world."""
    at, tip = placed_point(ctx, (0.0, 0.0, 0.0)), placed_point(ctx, direction)
    return [t - a for t, a in zip(tip, at)]


@register("Draft")
@definition("draft")
def map_draft(feature: Feature, ctx: Context) -> list[str]:
    """One `solid.draft` per set of faces, each face found on the rebuilt body by its surface.

    The neutral plane and the pull are the ones the file resolves; the angle follows the parameter
    the file binds it to where the engine computed that parameter to the same value.
    """
    draft = feature.draft
    if draft is None:
        raise Unsupported(f"cadmpeg decoded this draft as {feature.definition_kind!r}")
    if draft.neutral is None or draft.pull is None:
        raise Unsupported("the file does not resolve this draft's neutral plane and pull direction")
    origin, normal = draft.neutral
    neutral = {"origin": list(placed_point(ctx, origin)), "normal": _placed_direction(ctx, normal)}
    pull = _placed_direction(ctx, draft.pull)
    warnings: list[str] = []
    for index, s in enumerate(draft.sets):
        if s.angle_form != "one" or s.angle_rad is None:
            raise Unsupported(
                f"a set of this draft states its angle as {s.angle_form!r}, and one angle is read"
            )
        if not s.faces or len(s.face_surfaces) != len(s.faces):
            raise Unsupported("the file does not resolve the faces this draft tilts in its input state")
        body, points, _count = found_faces(ctx, s.face_surfaces, s.face_bodies, "draft tilts", "solid.draft")
        degrees = math.degrees(s.angle_rad)
        params = {
            "faces": points,
            "angle": named_length(ctx, s.angle_param, degrees, "deg") or f"{degrees:.10g} deg",
            "neutral": neutral,
            "pull": pull,
            "body": body,
            "name": feature.name if index == 0 else f"{feature.name} ({index + 1})",
        }
        name_outputs(feature, ctx, ctx.engine.execute("solid.draft", params), warnings)
    return warnings
