"""A revolve whose profile is regions the file declares: translated by curve id, as an extrude's are."""

import pytest

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.revolve import map_revolve
from f3d2solidcraft.model import Design, Feature, Frame, ProfileEdge, Revolve, Sketch, SketchEntity

CORNERS = [(10, 0), (20, 0), (20, 10), (10, 10), (30, 0), (40, 0), (40, 10), (30, 10)]


def _sketch() -> Sketch:
    lines = []
    for square in (0, 4):
        for i in range(4):
            a, b = CORNERS[square + i], CORNERS[square + (i + 1) % 4]
            geometry = {"kind": "line", "start": dict(zip("uv", a)), "end": dict(zip("uv", b))}
            lines.append(SketchEntity(f"l{square + i}", "line", False, geometry))
    loops = tuple(tuple(ProfileEdge(f"l{square + i}", False) for i in range(4)) for square in (0, 4))
    frame = Frame((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
    return Sketch(id="s", frame=frame, entities=tuple(lines), profiles=loops, constraints=())


class _Engine:
    def __init__(self):
        self.revolved = []

    def call(self, tool, params):
        # the engine's regions, in its own order: the second square first
        squares = [{"curves": [f"L{i}" for i in range(4, 8)], "holes": [], "area_mm2": 100.0}]
        squares.append({"curves": [f"L{i}" for i in range(4)], "holes": [], "area_mm2": 100.0})
        return {"sketches": [{"name": "Sketch1", "profiles": squares}]}

    def execute(self, command, params):
        self.revolved.append((command, params))
        return {"created_bodies": ["Body1"]}


def _run(engine, **more):
    revolve = Revolve(
        construction="resolved",
        profile_kind="sketch_regions",
        sketch="s",
        profiles=(),
        op="new_body",
        extent_kind="one_sided",
        angle_rad=3.141592653589793,
        axis_origin=(0.0, 0.0, 0.0),
        axis_direction=(0.0, 1.0, 0.0),
        **{"regions": ((0, ()),), "region_count": 1, **more},
    )
    feature = Feature(
        ordinal=2,
        name="Revolve1",
        tag="Revolve",
        definition_kind="revolve",
        suppressed=False,
        outputs=("b",),
        sketch="s",
        revolve=revolve,
    )
    design = Design(source="", parameters=[], sketches={"s": _sketch()}, features=[feature], bodies=[])
    curve_ids = {f"l{i}": (f"L{i}",) for i in range(8)}
    ctx = Context(engine, design, {}, {"s": "Sketch1"}, curve_ids, {}, {})
    return map_revolve(feature, ctx)


def test_the_declared_region_is_the_engine_region_with_the_same_curves():
    engine = _Engine()
    _run(engine)
    ((command, params),) = engine.revolved
    assert command == "solid.revolve" and params["profiles"] == [1]


def test_a_region_no_engine_region_matches_is_refused():
    with pytest.raises(Unsupported, match="covers 0.000 mm"):
        _run(_Engine(), regions=((0, (1,)),))
