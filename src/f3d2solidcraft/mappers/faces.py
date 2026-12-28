"""OffsetFaces: the motion is in the file, and since CADIR 11 the faces it moves too."""

from __future__ import annotations

import math

from f3d2solidcraft.geometry import _cross
from f3d2solidcraft.mappers import Context, Unsupported, definition, register
from f3d2solidcraft.mappers.outputs import name_outputs
from f3d2solidcraft.mappers.params import named_length
from f3d2solidcraft.model import Feature


@register("OffsetFaces")
@definition("move_face")
def map_offset_faces(feature: Feature, ctx: Context) -> list[str]:
    """Refuse an offset of faces by the faces, with the distance it would have used in the sentence.

    Twelve in the corpus — the largest family with a recipe and no mapper — and all twelve say the
    same thing: `motion` is an `offset` with a real distance, and `faces` is an opaque operand group
    (eleven `native`, one `historical`). `solid.offset_face` takes **points on the faces**, and no
    point, no face id and no `face_geometry` for them appears anywhere in the corpus.

    What the file *does* record is the input state, and it is worth saying in the refusal because it
    is the measure of how far off a guess would be: the state lists **every** face of the bodies in
    scope, 15 for the smallest of the twelve and 206 for the largest, 871 in all (spec section 118).

    | file | ordinals | distance | faces in the state |
    | --- | --- | --- | --- |
    | `Caja parametrica v2` | 23, 38 | -0.3 | 43, 15 |
    | `corpus-03` | 11, 12, 20, 47, 48 | 0.5 … -4.475 | 90 … 206 |
    | `mango para lima` | 17, 18, 20, 21, 22 | -0.2 | 41, 13 |

    **And that is also what rules out searching for them**, which would otherwise be the obvious next
    move: `edges.py` searches edge subsets against the original because a fillet's input topology
    names *its own* edges — 71 subsets at the worst, against a limit of 32. Here the file names a
    whole body's faces instead, so the subsets of a 15-face state are already 32768 and of a 206-face
    one are not worth writing down. The measurement says no, rather than a hunch.
    """
    motion = feature.face_motion
    if motion is None:
        raise Unsupported(
            f"cadmpeg decoded this face motion as {feature.definition_kind!r}, so the file hands "
            "over neither faces nor a motion"
        )
    if motion.kind != "offset":
        raise Unsupported(f"this face motion is a {motion.kind!r}, and only an offset is read")
    if motion.distance_mm is None:
        raise Unsupported("the file gives this offset of faces no distance")
    if motion.faces and len(motion.face_surfaces) == len(motion.faces):
        return _offset_resolved(feature, ctx)
    raise Unsupported(
        f"the file states this offset's distance ({motion.distance_mm:.4g} mm) and names the faces "
        f"it moves as a {motion.faces_kind!r} operand group; the input state it records lists all "
        f"{motion.state_faces} face(s) of its {motion.state_bodies} body(ies) with no geometry, so "
        "which of them moved is not in the file"
    )


# How far apart two readings of the same surface may be, in mm, and how far from parallel two of
# its directions: the file writes its geometry to about 1e-12 and the engine to about 1e-9.
SURFACE_DUST = 1e-6


def _same_surface(wanted: dict, face: dict, placement) -> bool:
    """Whether an engine face (`model.faces`) lies on the surface the file gives for a face."""

    def at(point):
        if placement is None:
            return tuple(point)
        return tuple(sum(placement[i][k] * point[k] for k in range(3)) + placement[i][3] for i in range(3))

    def along(direction):
        if placement is None:
            return tuple(direction)
        return tuple(sum(placement[i][k] * direction[k] for k in range(3)) for i in range(3))

    def parallel(a, b) -> bool:
        dot = sum(x * y for x, y in zip(a, b)) / (math.dist(a, (0, 0, 0)) * math.dist(b, (0, 0, 0)))
        return abs(abs(dot) - 1.0) <= SURFACE_DUST

    kind = wanted.get("kind")
    if kind != face.get("surface_type"):
        return False
    if kind == "sphere":
        sphere = face.get("sphere") or {}
        return (
            math.dist(at(wanted["center"]), sphere.get("center") or (math.inf,) * 3) <= SURFACE_DUST
            and abs(wanted["radius"] - float(sphere.get("radius") or 0.0)) <= SURFACE_DUST
        )
    if kind == "cylinder":
        cylinder = face.get("cylinder") or {}
        axis, origin = along(wanted["axis"]), at(wanted["origin"])
        offset = [a - b for a, b in zip(cylinder.get("origin") or (math.inf,) * 3, origin)]
        across = math.dist(_cross(offset, axis), (0, 0, 0)) / math.dist(axis, (0, 0, 0))
        return (
            parallel(axis, cylinder.get("axis") or (0, 0, 1))
            and across <= SURFACE_DUST
            and abs(wanted["radius"] - float(cylinder.get("radius") or 0.0)) <= SURFACE_DUST
        )
    if kind == "plane":
        normal, origin = along(wanted["normal"]), at(wanted["origin"])
        point = face.get("point") or (math.inf,) * 3
        height = sum((p - o) * n for p, o, n in zip(point, origin, normal)) / math.dist(normal, (0, 0, 0))
        return parallel(normal, face.get("plane_normal") or (0, 0, 0)) and abs(height) <= SURFACE_DUST
    return False


def _offset_resolved(feature: Feature, ctx: Context) -> list[str]:
    """Offset the faces the file names, each found on the rebuilt body by the surface it lies on.

    `solid.offset_face` takes a point on each face, and the file names each face by its id in the
    input state, which carries its surface: the face of the rebuilt body on that same surface (a
    sphere\x27s centre and radius, a cylinder\x27s axis and radius, a plane) is the face. One body per
    feature, as the command takes; a surface no face or more than one face of the body lies on is
    refused. Fusion and SolidCraft 0.75.0 both run a positive distance along the face\x27s outward
    normal (read on a public design: a concave sphere of 1.75 mm offset -0.3 comes out at 2.05).
    """
    from f3d2solidcraft.mappers.components import holder_of, world_transform

    motion = feature.face_motion
    if any(s.get("kind") not in _IDENTIFIED for s in motion.face_surfaces):
        kinds = sorted({str(s.get("kind")) for s in motion.face_surfaces} - set(_IDENTIFIED))
        raise Unsupported(f"this offset moves a {', '.join(kinds)} face, which this does not find on a body")
    bodies = set(motion.face_bodies)
    if len(bodies) != 1:
        raise Unsupported(f"this offset moves faces of {len(bodies)} bodies, and solid.offset_face takes one")
    (body,) = bodies
    name = ctx.body_names.get(body)
    if name is None:
        raise Unsupported("its body was not rebuilt natively")
    placement = world_transform(ctx, holder_of(ctx, body) or "")
    faces = ctx.engine.query("model.faces", {"body": name}).get("faces") or []
    points = []
    for wanted in motion.face_surfaces:
        found = [f for f in faces if _same_surface(wanted, f, placement)]
        if len(found) != 1:
            raise Unsupported(
                f"the {wanted['kind']} this offset moves is the surface of {len(found)} faces of {name}"
            )
        points.append(list(found[0]["point"]))
    distance = named_length(ctx, motion.distance_param, motion.distance_mm) or f"{motion.distance_mm} mm"
    params = {"faces": points, "distance": distance, "body": name, "name": feature.name}
    warnings: list[str] = []
    out = ctx.engine.execute("solid.offset_face", params)
    name_outputs(feature, ctx, out, warnings)
    return warnings


_IDENTIFIED = ("plane", "cylinder", "sphere")
