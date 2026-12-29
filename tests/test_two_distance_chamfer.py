"""Two-distance chamfers: both distances from the file, the face order measured against the original."""

from contextlib import contextmanager

import pytest

from f3d2solidcraft.mappers import Context, Unsupported, edges
from f3d2solidcraft.model import Design, EdgeOp, Feature

POINTS = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))


class _Engine:
    def __init__(self):
        self.applied: list[dict] = []

    def execute(self, command, params):
        assert command == "solid.chamfer"
        self.applied.append(params)
        return {}

    def undo_depth(self):
        return len(self.applied)


class _Oracle:
    """The original took the first distance on the other face for one edge and not for the other.

    Each edge chamfered the right way takes away its 10 mm³ of bevel; the wrong way it also cuts
    3 mm³ of material the original keeps. `fits=False`: no order is right for either edge.
    """

    def __init__(self, engine, fits=True):
        self.engine, self.fits, self.asked = engine, fits, 0
        self.bodies = ["reference"]

    def questions_left(self):
        return 10

    def charge(self, questions=1):
        self.asked += questions

    def standing_for(self, body, declared=None):
        return "reference"

    def shortfall(self, body, reference=None):
        self.asked += 1
        right = wrong = 0
        for applied in self.engine.applied:
            for point in applied["edges"]:
                wanted = tuple(point) == POINTS[0]
                if self.fits and applied["flip"] is wanted:
                    right += 1
                else:
                    wrong += 1
        return 3.0 * wrong, 10.0 * (len(POINTS) - right - wrong)


@pytest.fixture(autouse=True)
def _plain_trials(monkeypatch):
    @contextmanager
    def rolled_back(engine, depth):
        try:
            yield
        finally:
            del engine.applied[depth:]

    monkeypatch.setattr(edges, "rolled_back", rolled_back)
    monkeypatch.setattr(edges, "placed_point", lambda ctx, point: point)


def _feature() -> Feature:
    op = EdgeOp("chamfer", 5.0, None, 2, POINTS, distance2=10.0, distance2_param="d8")
    return Feature(
        ordinal=3,
        name="Chamfer1",
        tag="Chamfer",
        definition_kind="chamfer",
        suppressed=False,
        outputs=("b",),
        edge_op=op,
    )


def _ctx(engine, oracle) -> Context:
    design = Design(source="", parameters=[], sketches={}, features=[], bodies=[])
    ctx = Context(engine, design, {"d8": "fusion_d8"}, {}, {}, {"b": "Body1"}, {}, oracle=oracle)
    ctx.param_values["d8"] = (10.0, "mm")
    return ctx


def test_the_face_order_that_matches_the_original_is_built_and_each_distance_follows_the_file():
    engine = _Engine()
    status, warnings = edges.map_chamfer(_feature(), _ctx(engine, _Oracle(engine)))
    assert status == "inferred"
    # one command per face order, each edge in the one its own measurement chose
    assert [(b["edges"], b["flip"]) for b in engine.applied] == [
        ([list(POINTS[0])], True),
        ([list(POINTS[1])], False),
    ]
    assert {(b["distance"], b["distance2"]) for b in engine.applied} == {("5.0 mm", "fusion_d8")}
    assert "face order" in warnings[0]


def test_without_the_original_the_face_order_is_not_guessed():
    engine = _Engine()
    with pytest.raises(Unsupported, match="which face takes which distance"):
        edges.map_chamfer(_feature(), _ctx(engine, None))
    assert engine.applied == []


def test_when_neither_order_fits_an_edge_the_chamfer_is_refused():
    engine = _Engine()
    with pytest.raises(Unsupported, match="neither face order fits edge 0"):
        edges.map_chamfer(_feature(), _ctx(engine, _Oracle(engine, fits=False)))
    assert engine.applied == []
