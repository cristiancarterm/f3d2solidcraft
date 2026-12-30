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
    return surface_gap(wanted, face, placement) <= SURFACE_DUST


def surface_gap(wanted: dict, face: dict, placement) -> float:
    """How far an engine face lies from the surface the file gives for a face, in mm: infinite where it
    is of another kind or turned otherwise, and for a kind that is not compared."""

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
        return math.inf
    if kind == "sphere":
        sphere = face.get("sphere") or {}
        return max(
            math.dist(at(wanted["center"]), sphere.get("center") or (math.inf,) * 3),
            abs(wanted["radius"] - float(sphere.get("radius") or 0.0)),
        )
    if kind == "cylinder":
        cylinder = face.get("cylinder") or {}
        axis, origin = along(wanted["axis"]), at(wanted["origin"])
        offset = [a - b for a, b in zip(cylinder.get("origin") or (math.inf,) * 3, origin)]
        across = math.dist(_cross(offset, axis), (0, 0, 0)) / math.dist(axis, (0, 0, 0))
        if not parallel(axis, cylinder.get("axis") or (0, 0, 1)):
            return math.inf
        return max(across, abs(wanted["radius"] - float(cylinder.get("radius") or 0.0)))
    if kind == "plane":
        normal, origin = along(wanted["normal"]), at(wanted["origin"])
        point = face.get("point") or (math.inf,) * 3
        height = sum((p - o) * n for p, o, n in zip(point, origin, normal)) / math.dist(normal, (0, 0, 0))
        return abs(height) if parallel(normal, face.get("plane_normal") or (0, 0, 0)) else math.inf
    return math.inf


def _along_axis(wanted: dict, face: dict, placement) -> bool:
    """Whether a face of the wanted cylinder can be the wanted face: its point is in that one's span.

    The face itself always passes, so where it is the only one that does it is found.
    """
    low, high = wanted["span"]
    origin = _placed(wanted["origin"], placement)
    tip = _placed([o + a for o, a in zip(wanted["origin"], wanted["axis"])], placement)
    axis = [t - o for t, o in zip(tip, origin)]
    at = sum((p - o) * a for p, o, a in zip(face["point"], origin, axis)) / math.dist(axis, (0, 0, 0))
    return low - SURFACE_DUST <= at <= high + SURFACE_DUST


def found_faces(
    ctx: Context, surfaces: tuple[dict, ...], bodies: tuple[str, ...], verb: str, command: str
) -> tuple[str, list[list[float]], int]:
    """The rebuilt body the file's faces are on, a point picking each of them, and its face count.

    The file names each face by its id in the input state, which carries its surface: the face of
    the rebuilt body on that same surface (a sphere's centre and radius, a cylinder's axis and
    radius, a plane) is the face. A plane can hold several faces of a body, so for a planar face
    the reader also gives a point inside it, taken from its own boundary: that point picks it, once
    some face of the body is seen on the plane. One body per feature, as the commands take; a
    surface no face of the body lies on, or a curved one more than one face does, is refused.
    """
    from f3d2solidcraft.mappers.components import holder_of, world_transform

    if any(s.get("kind") not in _IDENTIFIED for s in surfaces):
        kinds = sorted({str(s.get("kind")) for s in surfaces} - set(_IDENTIFIED))
        raise Unsupported(f"this {verb} a {', '.join(kinds)} face, which this does not find on a body")
    if len(set(bodies)) != 1:
        raise Unsupported(f"this {verb} faces of {len(set(bodies))} bodies, and {command} takes one")
    (body,) = set(bodies)
    name = ctx.body_names.get(body)
    if name is None:
        raise Unsupported("its body was not rebuilt natively")
    placement = world_transform(ctx, holder_of(ctx, body) or "")
    faces = ctx.engine.query("model.faces", {"body": name}).get("faces") or []
    points = []
    for wanted in surfaces:
        found = [f for f in faces if _same_surface(wanted, f, placement)]
        inside = wanted.get("inside") if wanted.get("kind") == "plane" else None
        if inside is not None and found:
            points.append(_placed(inside, placement))
            continue
        if len(found) > 1 and wanted.get("span"):
            found = [f for f in found if _along_axis(wanted, f, placement)]
        if len(found) != 1:
            raise Unsupported(
                f"the {wanted['kind']} this {verb} is the surface of {len(found)} faces of {name}"
            )
        points.append(list(found[0]["point"]))
    return name, points, len(faces)


def _placed(point, placement) -> list[float]:
    if placement is None:
        return [float(c) for c in point]
    return [sum(placement[i][k] * point[k] for k in range(3)) + placement[i][3] for i in range(3)]


def _offset_resolved(feature: Feature, ctx: Context) -> list[str]:
    """Offset the faces the file names (`found_faces`) with `solid.offset_face`.

    Fusion and SolidCraft 0.75.0 both run a positive distance along the face's outward normal (read
    on a public design: a concave sphere of 1.75 mm offset -0.3 comes out at 2.05).
    """
    motion = feature.face_motion
    name, points, _count = found_faces(
        ctx, motion.face_surfaces, motion.face_bodies, "offset moves", "solid.offset_face"
    )
    distance = named_length(ctx, motion.distance_param, motion.distance_mm) or f"{motion.distance_mm} mm"
    params = {"faces": points, "distance": distance, "body": name, "name": feature.name}
    warnings: list[str] = []
    out = ctx.engine.execute("solid.offset_face", params)
    name_outputs(feature, ctx, out, warnings)
    return warnings


@register("SurfaceDeleteFace")
@definition("delete_faces")
def map_delete_faces(feature: Feature, ctx: Context) -> list[str]:
    """Delete Face: the faces the file names (`found_faces`), healed or left open as it says.

    Fusion's `SurfaceDeleteFace` leaves the gap open (`heal: open`) and the rest a surface body;
    `face.delete` does the same with `heal: false`.
    """
    motion = feature.face_motion
    if motion is None or not motion.faces or len(motion.face_surfaces) != len(motion.faces):
        raise Unsupported("the file does not resolve the faces this deletes in its input state")
    name, points, count = found_faces(ctx, motion.face_surfaces, motion.face_bodies, "deletes", "face.delete")
    warnings: list[str] = []
    if len(points) >= count:
        # Every face the body has left: Fusion lets that go and the body is gone; SolidCraft 0.75.0
        # refuses it ("to remove the body, select the body itself"), so the body is removed. Read on
        # a public design whose two sheet bodies lose their last walls this way.
        ctx.engine.execute("solid.remove", {"bodies": [name], "name": feature.name})
        for body in feature.outputs:
            ctx.body_names.pop(body, None)
        return warnings
    params = {"faces": points, "body": name, "heal": motion.heal, "name": feature.name}
    out = ctx.engine.execute("face.delete", params)
    name_outputs(feature, ctx, out, warnings)
    return warnings


_IDENTIFIED = ("plane", "cylinder", "sphere")
