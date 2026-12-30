"""Features that hold no recipe: a base feature's B-rep or mesh, and a canvas that is only an image."""

from __future__ import annotations

import math
import re
import struct
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from f3d2solidcraft.mappers import Context, NoGeometry, Unsupported, definition, register
from f3d2solidcraft.mappers.components import ROOT
from f3d2solidcraft.model import Feature, FrozenPiece, Mesh

# STL stores single-precision floats: the volume and box are compared within what that rounding moves.
MESH_VOLUME_TOLERANCE = 1e-5
MESH_BOX_TOLERANCE = 1e-4
# A base feature's B-rep, measured by cadmpeg in the file and by SolidCraft once imported: areas and
# volumes relative, the box in millimetres (the converter's own box tolerance, `fallback.same_body`).
FROZEN_TOLERANCE = 1e-5
FROZEN_BOX_TOLERANCE = 0.01


def _off(name: str, wanted: float | None, got: float | None) -> list[str]:
    """How a measure of the import differs from the file's, or nothing when it does not."""
    if wanted is None and got is None:
        return []
    if wanted is None or got is None or not math.isclose(wanted, got, rel_tol=FROZEN_TOLERANCE):
        return [f"{name} {got} against {wanted}"]
    return []


def _differences(piece: FrozenPiece, reading: dict) -> list[str]:
    """What the import of a lump measures otherwise than the file's own B-rep of it."""
    out = _off("area", piece.area, reading.get("area_mm2"))
    out += _off("volume", piece.volume, reading.get("volume_mm3"))
    # `faces` counts neighbours on one surface as one face, `kernel` counts them as the file does.
    counted = {reading.get("faces"), (reading.get("kernel") or {}).get("faces")}
    if piece.faces not in counted:
        out.append(f"{reading.get('faces')} faces against {piece.faces}")
    box = reading.get("bbox") or {}
    got = [*box.get("min", ()), *box.get("max", ())]
    wanted = [c for corner in piece.box or () for c in corner]
    if len(got) != 6 or len(wanted) != 6:
        out.append("a box could not be measured")
    elif any(abs(g - w) > FROZEN_BOX_TOLERANCE for g, w in zip(got, wanted)):
        out.append(f"box {got} against {wanted}")
    return out


def _unusable(feature: Feature) -> str | None:
    """Why the B-rep the file gives after this base feature cannot stand for its bodies, or None."""
    pieces = feature.frozen
    held = {p.of for p in pieces}
    if not pieces and not feature.outputs:
        return "the file lists no body and no mesh for this base feature, and no body changes at it"
    if not pieces or held != set(feature.outputs):
        return (
            f"a base feature carries B-rep and no recipe, and the file's state after it holds "
            f"{len(held & set(feature.outputs))} of its {len(feature.outputs)} body(ies)"
        )
    for piece in pieces:
        if piece.refused or piece.step is None:
            return f"its B-rep could not be written out: {piece.refused}"
        if piece.unread_faces:
            return (
                f"cadmpeg could not read the surface of {piece.unread_faces} of the {piece.faces} faces "
                "of a body this base feature holds, so an import of it would lack them"
            )
        if piece.area is None or piece.box is None:
            return "cadmpeg could not measure a body this base feature holds, so an import is unchecked"
    if len({p.body for p in pieces}) != len(pieces):
        return (
            f"one of its bodies is made of separate lumps that no later feature lets go ({len(pieces)} "
            f"lumps for {len(held)} body(ies)), and SolidCraft holds each lump as a body"
        )
    return None


@register("Base Feature")
@definition("base_feature")
def map_base_feature(feature: Feature, ctx: Context) -> list[str]:
    """Insert the B-rep a Fusion base feature holds, at its place in the timeline.

    Fusion's base feature is where direct modelling lives: finished B-rep and no history. It is
    frozen in Fusion too, so the same B-rep at the same place in the timeline is what Fusion has, and
    the later features build on it. It comes from the file's state right after the feature
    (`FrozenPiece`), never from the design's final bodies, one import per lump, and each import is
    checked against what the file's own B-rep measures: area, volume, faces and box.

    SolidCraft puts an import in a component of its own; its body is moved to the component the
    feature belongs to, where Fusion has it and where the later features look for it.
    """
    if feature.sketches_held is not None and not feature.outputs:
        raise NoGeometry(
            f"Fusion records {feature.sketches_held} sketch(es) and no body in this base feature: the "
            "sketches are features of their own, and it makes no geometry"
        )
    refusal = _unusable(feature)
    if refusal is not None:
        raise Unsupported(refusal)
    for number, piece in enumerate(feature.frozen, start=1):
        name = feature.name if len(feature.frozen) == 1 else f"{feature.name} ({number})"
        made = ctx.engine.execute("file.insert_step", {"path": str(piece.step), "name": name, "link": False})
        names = list(made.get("created_bodies") or [])
        if len(names) != 1:
            raise Unsupported(f"SolidCraft made {len(names)} bodies of one lump of this base feature")
        (reading,) = ctx.engine.body_readings(names)
        differences = _differences(piece, reading)
        if differences:
            raise Unsupported(f"the imported body is not the file's: {'; '.join(differences)}")
        ctx.engine.execute(
            "component.move_bodies", {"bodies": names, "component": ctx.active_component or ROOT}
        )
        ctx.body_names[piece.body] = names[0]
    ctx.orphan_bodies = ()
    said = f"{len(feature.frozen)} body(ies) imported as the file has them right after this feature"
    lumps = len(feature.frozen) - len(feature.outputs)
    if lumps:
        said += f": {lumps} of them are lumps of one Fusion body that a later feature lets go"
    return [said]


@register("Lienzo")
@register("Canevas")
@register("Canvas")
def map_canvas(feature: Feature, ctx: Context) -> list[str]:
    """A canvas is a reference image placed on a plane: no geometry, and nothing failed.

    Reported `failed` it read as something that should have worked, and it sat at ordinal 0 of
    `soporte controles` among four failures that are real gaps. It has no output body, so it condemns
    nothing either.
    """
    raise NoGeometry("a canvas is a reference image on a plane: it makes no geometry")


@register("Ground")
def map_ground(feature: Feature, ctx: Context) -> list[str]:
    """A ground holds a component where it is; every component is placed and held from the file anyway."""
    raise NoGeometry("a ground holds a component in place, where the design already puts it: no geometry")


@register("Component Insert")
def map_component_insert(feature: Feature, ctx: Context) -> list[str]:
    """Refuse the insert in its own words: what it places is built from the design's occurrences.

    Fusion records inserting a component as a timeline feature, and `corpus-08`
    has one for the member cadmpeg merges out of its `.f3z`. There is nothing to replay: the
    component and its placement come from the design's occurrence list, which the replay builds
    before the timeline, and its bodies come back with the rest of the import. Reported `failed` as
    "no mapper for Component Insert" it read like geometry we lose, which is not what happens —
    this says what it is instead, and claims nothing about having rebuilt it.
    """
    raise Unsupported(
        "a component insert places a component the design's occurrences already build, so it "
        "carries no recipe of its own"
    )


def mesh_volume(mesh: Mesh) -> float:
    """The volume a closed triangle mesh encloses: the sum of each triangle's signed tetrahedron."""
    total = 0.0
    for a, b, c in mesh.triangles:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = (mesh.vertices[i] for i in (a, b, c))
        total += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return abs(total) / 6.0


def mesh_area(mesh: Mesh) -> float:
    """The area of a mesh's triangles, whether it is closed or not."""
    corners = ((mesh.vertices[i] for i in triangle) for triangle in mesh.triangles)
    return sum(math.hypot(*_cross(_minus(b, a), _minus(c, a))) / 2.0 for a, b, c in corners)


def _minus(a: tuple, b: tuple) -> tuple:
    return tuple(x - y for x, y in zip(a, b))


def _cross(a: tuple, b: tuple) -> tuple:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def loose_edges(mesh: Mesh) -> int:
    """How many edges of a mesh are not between two triangles: any at all, and it encloses nothing.

    Corners at one place are one corner, in the single precision an STL carries them in.
    """
    placed = [struct.pack("<3f", *(c + 0.0 for c in vertex)) for vertex in mesh.vertices]
    uses = Counter(
        frozenset((placed[a], placed[b]))
        for x, y, z in mesh.triangles
        for a, b in ((x, y), (y, z), (z, x))
        if placed[a] != placed[b]
    )
    return sum(n != 2 for n in uses.values())


def _write_stl(mesh: Mesh, path: Path) -> None:
    """Binary STL: an 80-byte header, the triangle count, then per triangle a normal (left zero, which
    readers recompute from the winding), its three corners and a zero attribute word."""
    with path.open("wb") as out:
        out.write(bytes(80) + struct.pack("<I", len(mesh.triangles)))
        for triangle in mesh.triangles:
            corners = [coordinate for i in triangle for coordinate in mesh.vertices[i]]
            out.write(struct.pack("<12fH", 0.0, 0.0, 0.0, *corners, 0))


class _Found(NamedTuple):
    same: bool
    said: str  # both measurements, for a refusal
    kept: str  # what was measured the same, for the report


def _enclosed(mesh: Mesh, readings: list[dict]) -> _Found | None:
    """The volume the engine measured against the triangles' own, or None for a mesh with none.

    None only where the engine measures none and the triangles leave edges loose: a closed mesh the
    engine gives no volume of did not come in as it is.
    """
    volumes = [r.get("volume_mm3") for r in readings]
    if None in volumes and loose_edges(mesh):
        return None
    volume, wanted = sum(float(v or 0.0) for v in volumes), mesh_volume(mesh)
    return _Found(
        math.isclose(volume, wanted, rel_tol=MESH_VOLUME_TOLERANCE),
        f"the mesh encloses {wanted:.3f} mm³ and SolidCraft measured {volume:.3f} mm³",
        f"{volume:.3f} mm³ and its box, as its triangles enclose",
    )


def _spread(mesh: Mesh, readings: list[dict]) -> _Found:
    """The triangles and the area the engine measured of a mesh that is not closed, against the file's."""
    count, wanted = sum(int(r.get("faces") or 0) for r in readings), len(mesh.triangles)
    area, own = sum(float(r.get("area_mm2") or 0.0) for r in readings), mesh_area(mesh)
    return _Found(
        count == wanted and math.isclose(area, own, rel_tol=MESH_VOLUME_TOLERANCE),
        f"the open mesh has {wanted} triangles of {own:.3f} mm² and SolidCraft measured {count} of {area:.3f} mm²",
        f"it is not closed ({loose_edges(mesh)} edges are not between two triangles), so it has no volume to "
        f"measure; its triangles, their area ({area:.3f} mm²) and its box are the file's",
    )


@register("Mesh Base Feature")
@definition("mesh_base_feature")
def map_mesh_base_feature(feature: Feature, ctx: Context) -> list[str]:
    """Insert the mesh a Fusion mesh base feature holds, at its place in the timeline.

    The feature is frozen in Fusion too: a mesh with no recipe, which later features build beside or
    on. It is written as STL into the one folder the engine may read and inserted with
    `file.insert_mesh` in millimetres, its coordinates kept. SolidCraft 0.75.0 puts the mesh body in
    a new component named after the feature, where Fusion keeps it in the root. The check is the
    file's own: the volume its triangles enclose and the box around them, against what SolidCraft
    measured of the body it made from them. A mesh that is not closed encloses no volume and SolidCraft
    measures none: its triangles are counted and their area compared instead, and the report says so.
    """
    if not feature.meshes:
        raise Unsupported("this mesh base feature has no tessellation the reader could take")
    if not ctx.engine.allow_paths:
        raise Unsupported("the engine has no folder it may read the mesh from")
    folder = Path(ctx.engine.allow_paths[0])
    stem = re.sub(r"[^\w -]+", "_", feature.name).strip() or "mesh"
    warnings = []
    for number, mesh in enumerate(feature.meshes, start=1):
        path = folder / (f"{stem}.stl" if len(feature.meshes) == 1 else f"{stem} {number}.stl")
        _write_stl(mesh, path)
        made = ctx.engine.execute(
            "file.insert_mesh", {"path": str(path), "name": feature.name, "units": "mm"}
        )
        names = list(made.get("created_bodies") or [])
        readings = [r for r in ctx.engine.body_readings(names) if r.get("name") in names]
        low = [min(v[k] for v in mesh.vertices) for k in range(3)]
        high = [max(v[k] for v in mesh.vertices) for k in range(3)]
        boxes = [r.get("bbox") or {} for r in readings]
        got_low = [min(b["min"][k] for b in boxes) for k in range(3)] if boxes else None
        got_high = [max(b["max"][k] for b in boxes) for k in range(3)] if boxes else None
        same_box = got_low is not None and all(
            math.isclose(g, w, abs_tol=MESH_BOX_TOLERANCE)
            for g, w in zip([*got_low, *got_high], [*low, *high])
        )
        found = _enclosed(mesh, readings) or _spread(mesh, readings)
        if not readings or not found.same or not same_box:
            raise Unsupported(
                f"{found.said} of the {len(readings)} body(ies) it made from it, box {got_low}..{got_high} "
                f"against {low}..{high}"
            )
        warnings.append(
            f"mesh of {len(mesh.triangles)} triangles inserted as {', '.join(names)}: {found.kept}"
        )
    return warnings
