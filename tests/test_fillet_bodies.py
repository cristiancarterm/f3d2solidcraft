"""A fillet whose edges lie on several bodies: one command per body, all or none."""

from f3d2solidcraft.engine import CommandRefused
from f3d2solidcraft.mappers import Context, edges
from f3d2solidcraft.model import Design, EdgeOp, Feature

POINTS = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 5.0, 0.0))


class _Engine:
    def __init__(self, refuse: str | None = None):
        self.applied: list[dict] = []
        self.undone = 0
        self.refuse = refuse

    def execute(self, command, params):
        if params["body"] == self.refuse:
            raise CommandRefused(command, "no edge there")
        self.applied.append(params)
        return {}

    def undo_depth(self):
        return len(self.applied)

    def undo(self):
        self.applied.pop()
        self.undone += 1

    def timeline_ids(self):
        return list(range(len(self.applied)))


def _feature(bodies):
    op = EdgeOp("fillet", 2.0, None, 3, POINTS, edge_bodies=bodies)
    return Feature(
        ordinal=3,
        name="Fillet1",
        tag="Fillet",
        definition_kind="fillet",
        suppressed=False,
        outputs=(),
        edge_op=op,
    )


def _ctx(engine):
    design = Design(source="", parameters=[], sketches={}, features=[], bodies=[])
    return Context(engine, design, {}, {}, {}, {"b1": "Body1", "b2": "Body2"}, {})


def test_edges_on_two_bodies_are_rounded_by_one_command_each():
    engine = _Engine()
    feature = _feature(("b1", "b1", "b2"))
    warnings, refused = edges._declared(feature, _ctx(engine))
    assert refused is None and "2 on 'Body1', 1 on 'Body2'" in warnings[0]
    assert [(p["body"], p["edges"]) for p in engine.applied] == [
        ("Body1", [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]]),
        ("Body2", [[0.0, 5.0, 0.0]]),
    ]


def test_a_refusal_on_one_body_undoes_the_others():
    engine = _Engine(refuse="Body2")
    warnings, refused = edges._declared(_feature(("b1", "b1", "b2")), _ctx(engine))
    assert warnings is None and "on 'Body2'" in refused
    assert engine.applied == [] and engine.undone == 1


def test_edges_on_one_body_or_on_a_body_not_rebuilt_take_the_one_body_path():
    ctx = _ctx(_Engine())
    assert edges._per_body(_feature(("b1", "b1", "b1")), ctx) is None
    assert edges._per_body(_feature(("b1", "b1", "b9")), ctx) is None
    assert edges._per_body(_feature(()), ctx) is None
