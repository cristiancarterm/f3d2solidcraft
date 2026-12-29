"""Features that hold no recipe: a base feature's B-rep or mesh, and a canvas that is only an image."""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path

from f3d2solidcraft.mappers import Context, NoGeometry, Unsupported, definition, register
from f3d2solidcraft.model import Feature, Mesh

# STL stores single-precision floats: the volume and box are compared within what that rounding moves.
MESH_VOLUME_TOLERANCE = 1e-5
MESH_BOX_TOLERANCE = 1e-4


@register("Base Feature")
@definition("base_feature")
def map_base_feature(feature: Feature, ctx: Context) -> list[str]:
    """Refuse a base feature in its own words, so its bodies come from the original.

    Fusion's base feature is where direct modelling lives: it carries finished B-rep and no history,
    so there is no recipe to replay — `corpus-10` is one of these and nothing else, three
    bodies with no timeline behind them. The fallback import was always the only possible outcome and
    already was what happened; this only replaces "no mapper for Base Feature" with the reason.
    """
    raise Unsupported(
        f"a base feature carries B-rep and no recipe, so its {len(feature.outputs)} body(ies) come "
        "from the original"
    )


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


def _write_stl(mesh: Mesh, path: Path) -> None:
    """Binary STL: an 80-byte header, the triangle count, then per triangle a normal (left zero, which
    readers recompute from the winding), its three corners and a zero attribute word."""
    with path.open("wb") as out:
        out.write(bytes(80) + struct.pack("<I", len(mesh.triangles)))
        for triangle in mesh.triangles:
            corners = [coordinate for i in triangle for coordinate in mesh.vertices[i]]
            out.write(struct.pack("<12fH", 0.0, 0.0, 0.0, *corners, 0))


@register("Mesh Base Feature")
@definition("mesh_base_feature")
def map_mesh_base_feature(feature: Feature, ctx: Context) -> list[str]:
    """Insert the mesh a Fusion mesh base feature holds, at its place in the timeline.

    The feature is frozen in Fusion too: a mesh with no recipe, which later features build beside or
    on. It is written as STL into the one folder the engine may read and inserted with
    `file.insert_mesh` in millimetres, its coordinates kept. SolidCraft 0.75.0 puts the mesh body in
    a new component named after the feature, where Fusion keeps it in the root. The check is the
    file's own: the volume its triangles enclose and the box around them, against what SolidCraft
    measured of the body it made from them.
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
        volume = sum(float(r.get("volume_mm3") or 0.0) for r in readings)
        wanted = mesh_volume(mesh)
        low = [min(v[k] for v in mesh.vertices) for k in range(3)]
        high = [max(v[k] for v in mesh.vertices) for k in range(3)]
        boxes = [r.get("bbox") or {} for r in readings]
        got_low = [min(b["min"][k] for b in boxes) for k in range(3)] if boxes else None
        got_high = [max(b["max"][k] for b in boxes) for k in range(3)] if boxes else None
        same_box = got_low is not None and all(
            math.isclose(g, w, abs_tol=MESH_BOX_TOLERANCE)
            for g, w in zip([*got_low, *got_high], [*low, *high])
        )
        if not readings or not math.isclose(volume, wanted, rel_tol=MESH_VOLUME_TOLERANCE) or not same_box:
            raise Unsupported(
                f"the mesh encloses {wanted:.3f} mm³ and SolidCraft measured {volume:.3f} mm³ "
                f"of the {len(readings)} body(ies) it made from it, box {got_low}..{got_high} "
                f"against {low}..{high}"
            )
        warnings.append(
            f"mesh of {len(mesh.triangles)} triangles inserted as {', '.join(names)}: {volume:.3f} mm³ "
            "and its box, as its triangles enclose"
        )
    return warnings
