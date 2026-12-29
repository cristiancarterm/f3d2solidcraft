"""A primitive cylinder CADIR 11 places: built where the file says, following its parameters."""

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.primitives import map_primitive
from f3d2solidcraft.model import Design, Feature

SOLID = {
    "kind": "cylinder",
    "radius": 6.25,
    "height": 30.0,
    "base": [1.0, 2.0, 3.0],
    "axis": [0.0, 1.0, 0.0],
    "radius_parameter": "d7",
    "diameter": True,
    "height_parameter": "d8",
    "op": "new_body",
}


def _feature(**more) -> Feature:
    return Feature(
        ordinal=0,
        name="Cylinder1",
        tag="CylinderPrimitive",
        definition_kind="primitive",
        suppressed=False,
        outputs=("b",),
        primitive={**SOLID, **more},
    )


def _ctx(engine, feature, names=None) -> Context:
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    return Context(engine, design, names or {}, {}, {}, {}, {})


def test_it_stands_where_the_file_places_it(tools, tmp_path):
    feature = _feature()
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        ctx = _ctx(eng, feature)
        status, _warnings = map_primitive(feature, ctx)
        body = next(b for b in eng.measure()["bodies"] if b["name"] == ctx.body_names["b"])
    assert status == "exact"
    lo, hi = body["bbox"]["min"], body["bbox"]["max"]
    assert [round(v, 6) for v in lo] == [-5.25, 2.0, -3.25]
    assert [round(v, 6) for v in hi] == [7.25, 32.0, 9.25]


class _Recorder:
    def __init__(self):
        self.calls = []

    def execute(self, command, params):
        self.calls.append((command, params))
        return {"created_bodies": ["Body1"]}


def test_its_size_follows_the_parameters_the_file_binds():
    feature = _feature()
    engine = _Recorder()
    map_primitive(feature, _ctx(engine, feature, {"d7": "fusion_d7", "d8": "fusion_d8"}))
    ((command, params),) = engine.calls
    assert command == "solid.cylinder"
    assert (params["radius"], params["height"]) == ("(fusion_d7) / 2", "fusion_d8")
