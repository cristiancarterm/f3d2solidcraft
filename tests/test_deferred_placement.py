"""Occurrences move where the timeline moves them, not before the first feature."""

from f3d2solidcraft.mappers import Context
from f3d2solidcraft.mappers.components import apply_placements, create_components, holder_of
from f3d2solidcraft.model import Component, Design, Occurrence
from f3d2solidcraft.replay import ASSEMBLY_MOTION

TURNED = ((-1.0, 0.0, 0.0, 0.0), (0.0, -1.0, 0.0, 65.6), (0.0, 0.0, 1.0, 0.0))


class _Engine:
    def __init__(self):
        self.commands = []

    def execute(self, command, params):
        self.commands.append(command)
        if command == "component.create":
            return {"component": "C1", "occurrence": "O1"}
        if command == "occurrence.move":
            # the engine's answer: a 4x4 for row vectors, the rotation transposed
            rows = [[TURNED[i][j] for i in range(3)] + [0.0] for j in range(3)]
            return {"transform": [*rows, [TURNED[i][3] for i in range(3)] + [1.0]]}
        return {}


def _ctx(engine) -> Context:
    component = Component("c1", "Top", (), ())
    occurrence = Occurrence("o1", "c1", None, None, 0, TURNED, (1.0, 1.0, 1.0))
    design = Design(
        source="",
        parameters=[],
        sketches={},
        features=[],
        bodies=[],
        components={"c1": component},
        occurrences=[occurrence],
    )
    return Context(engine, design, {}, {}, {}, {}, {})


def test_a_component_is_built_where_it_was_modelled_and_moved_when_the_timeline_moves_it():
    engine = _Engine()
    ctx = _ctx(engine)
    create_components(ctx)
    # In-context features before the first move see the component unmoved, as Fusion's did.
    assert "occurrence.move" not in engine.commands and ctx.placements == {}
    assert apply_placements(ctx) == []
    assert "occurrence.move" in engine.commands and ctx.placements == {"c1": TURNED}
    # once only
    engine.commands.clear()
    assert apply_placements(ctx) == [] and engine.commands == []


def test_the_features_that_move_components_are_the_assembly_ones():
    assert {"Position", "Assemble"} <= set(ASSEMBLY_MOTION)


def test_a_body_the_timeline_consumed_belongs_to_the_component_whose_brep_stream_holds_it():
    # A component's bodies all live in one B-rep stream, so a body a later combine consumed, which
    # no component lists any more, is still known by the stream its id names.
    component = Component("c1", "Top", ("f3d:brep/u1.smbh/brep:entity#1",), ())
    design = Design(
        source="", parameters=[], sketches={}, features=[], bodies=[], components={"c1": component}
    )
    ctx = Context(None, design, {}, {}, {}, {}, {})
    assert holder_of(ctx, "f3d:brep/u1.smbh/brep:entity#7") == "c1"
    assert holder_of(ctx, "f3d:brep/u2.smbh/brep:entity#7") is None


def test_while_components_wait_to_be_placed_bodies_of_the_others_are_not_overlap_evidence():
    from f3d2solidcraft.mappers.extrude import unplaced_neighbours

    top = Component("c1", "Top", ("f3d:brep/u1.smbh/brep:entity#1",), ())
    bottom = Component("c2", "Bottom", ("f3d:brep/u2.smbh/brep:entity#1",), ())
    design = Design(
        source="", parameters=[], sketches={}, features=[], bodies=[], components={"c1": top, "c2": bottom}
    )
    names = {"f3d:brep/u1.smbh/brep:entity#1": "Body1", "f3d:brep/u2.smbh/brep:entity#1": "Body2"}
    ctx = Context(None, design, {}, {}, {}, names, {}, component_ids={"c1": "C1", "c2": "C2"})
    ctx.active_component = "C2"
    assert unplaced_neighbours(ctx) == set()  # every component already placed
    ctx.pending_placements.append(("occurrence", "O1", "Top"))
    assert unplaced_neighbours(ctx) == {"Body1"}


def test_an_opaque_joint_or_position_condemns_no_body():
    # A joint or a captured position moves components, which the replay does from the placements the
    # file resolves (`apply_placements`); it changes no body, so its own failure condemns none.
    from f3d2solidcraft.model import Feature
    from f3d2solidcraft.replay import _suspect

    design = Design(source="", parameters=[], sketches={}, features=[], bodies=[])
    ctx = Context(None, design, {}, {}, {}, {"b1": "Body1"}, {})
    for tag in ASSEMBLY_MOTION:
        joint = Feature(
            ordinal=3, name="Joint1", tag=tag, definition_kind="native", suppressed=False, outputs=()
        )
        assert _suspect(joint, ctx) == ()
