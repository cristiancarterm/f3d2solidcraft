"""A Fusion mesh base feature, inserted as the mesh it holds."""

import struct

import pytest

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.records import map_mesh_base_feature, mesh_volume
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
