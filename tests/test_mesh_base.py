"""A Fusion mesh base feature, inserted as the mesh it holds."""

import struct

import pytest

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.records import loose_edges, map_mesh_base_feature, mesh_area, mesh_volume
from f3d2solidcraft.model import Design, Feature, Mesh

# a tetrahedron with legs of 6 mm: 36 mm³
TETRA = Mesh(
    vertices=((0.0, 0.0, 0.0), (6.0, 0.0, 0.0), (0.0, 6.0, 0.0), (0.0, 0.0, 6.0)),
    triangles=((0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)),
)


class _Engine:
    def __init__(self, folder, volume=36.0):
        self.allow_paths, self.volume, self.inserted = [folder], volume, []

    def execute(self, command, params):
        assert command == "file.insert_mesh"
        self.inserted.append(params)
        return {"created_bodies": ["Mesh1"]}

    def body_readings(self, names=None):
        box = {"min": [0.0, 0.0, 0.0], "max": [6.0, 6.0, 6.0]}
        return [{"name": "Mesh1", "volume_mm3": self.volume, "bbox": box}]


def _run(engine, meshes=(TETRA,)):
    feature = Feature(
        ordinal=0,
        name="Mesh1",
        tag="BaseFeature",
        definition_kind="mesh_base_feature",
        suppressed=False,
        outputs=(),
        meshes=meshes,
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    return map_mesh_base_feature(feature, Context(engine, design, {}, {}, {}, {}, {}))


def test_the_volume_the_triangles_enclose():
    assert mesh_volume(TETRA) == pytest.approx(36.0)


def test_the_mesh_is_written_as_stl_inserted_and_checked_against_its_own_triangles(tmp_path):
    engine = _Engine(tmp_path)
    warnings = _run(engine)
    ((params),) = engine.inserted
    assert params["units"] == "mm" and params["name"] == "Mesh1"
    data = (tmp_path / "Mesh1.stl").read_bytes()
    assert struct.unpack_from("<I", data, 80)[0] == 4 and len(data) == 84 + 4 * 50
    assert "36.000 mm³" in warnings[0]


def test_a_mesh_that_comes_in_otherwise_is_refused(tmp_path):
    with pytest.raises(Unsupported, match="encloses 36.000 mm³ and SolidCraft measured 30.000"):
        _run(_Engine(tmp_path, volume=30.0))


def test_a_feature_with_no_mesh_read_is_refused(tmp_path):
    with pytest.raises(Unsupported, match="no tessellation"):
        _run(_Engine(tmp_path), meshes=())


# the same with its slanted side missing, and with a triangle too many: neither encloses a volume
OPEN = Mesh(vertices=TETRA.vertices, triangles=TETRA.triangles[:3])
FINNED = Mesh(vertices=TETRA.vertices, triangles=(*TETRA.triangles, (0, 1, 2)))


def test_a_mesh_is_closed_when_every_edge_is_between_two_triangles():
    assert loose_edges(TETRA) == 0 and loose_edges(OPEN) == 3 and loose_edges(FINNED) == 3
    # corners written once per triangle are still one corner where they are at one place
    apart = [TETRA.vertices[i] for t in TETRA.triangles for i in t]
    unwelded = Mesh(vertices=tuple(apart), triangles=tuple((i, i + 1, i + 2) for i in range(0, 12, 3)))
    assert loose_edges(unwelded) == 0
    assert mesh_area(OPEN) == pytest.approx(54.0)


@pytest.mark.parametrize("mesh, area", [(OPEN, "54.000"), (FINNED, "103.177")])
def test_a_mesh_that_is_not_closed_is_held_to_its_triangles_and_says_so(tools, tmp_path, mesh, area):
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        (said,) = _run(eng, (mesh,))
    assert "is not closed" in said and "no volume to measure" in said and f"{area} mm²" in said


def test_an_open_mesh_that_loses_a_triangle_is_refused(tmp_path):
    class _Short(_Engine):
        def body_readings(self, names=None):
            (row,) = super().body_readings(names)
            return [{**row, "volume_mm3": None, "faces": 2, "area_mm2": 36.0}]

    with pytest.raises(Unsupported, match="3 triangles of 54.000 mm² and SolidCraft measured 2 of 36.000"):
        _run(_Short(tmp_path), (OPEN,))


def test_a_closed_mesh_the_engine_gives_no_volume_of_is_refused(tmp_path):
    with pytest.raises(Unsupported, match="encloses 36.000 mm³ and SolidCraft measured 0.000"):
        _run(_Engine(tmp_path, volume=None))
