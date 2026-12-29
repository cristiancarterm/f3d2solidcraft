"""A mirror or circular pattern that copies features: the engine repeats those features by name."""

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import MAPPERS, Context
from f3d2solidcraft.mappers.pattern import map_pattern
from f3d2solidcraft.model import Design, Feature, Pattern

BOSS = Feature(
    ordinal=1,
    name="Boss",
    tag="Extrude",
    definition_kind="extrude",
    suppressed=False,
    outputs=("b",),
    item=30,
)


def _mirror(**more) -> Feature:
    pattern = Pattern(
        form="mirror",
        pattern_kind="resolved",
        seed_kind="features",
        seed_bodies=(),
        mirror_origin=(0.0, 0.0, 0.0),
        mirror_normal=(1.0, 0.0, 0.0),
        seed_features=(30,),
        **more,
    )
    return Feature(
        ordinal=2,
        name="Mirror1",
        tag="Mirror",
        definition_kind="pattern",
        suppressed=False,
        outputs=(),
        pattern=pattern,
    )


def test_a_mirror_of_a_feature_repeats_it_on_the_other_side(tools, tmp_path):
    mirror = _mirror()
    design = Design(source="", parameters=[], sketches={}, features=[BOSS, mirror], bodies=[])
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute(
            "solid.box", {"length": "10 mm", "width": "10 mm", "height": "10 mm", "corner": [1, 0, 0]}
        )
        ctx = Context(eng, design, {}, {}, {}, {}, {})
        ctx.timeline_of[30] = tuple(eng.timeline_ids())  # what the replay records for the boss
        map_pattern(mirror, ctx)
        boxes = [b["bbox"] for b in eng.measure()["bodies"]]
    lows = sorted(round(b["min"][0], 6) for b in boxes)
    assert lows == [-11.0, 1.0]


def test_the_replay_records_what_each_feature_added_to_the_timeline(tools):
    """A fillet the engine names itself (`Fillet1`) is found by the Fusion feature that made it."""
    from f3d2solidcraft.replay import replay

    def box(feature, ctx):
        ctx.engine.execute("solid.box", {"length": "10 mm", "width": "10 mm", "height": "10 mm"})
        return []

    def fillet(feature, ctx):
        ctx.engine.execute("solid.fillet", {"edges": [[5, 0, 0]], "radius": "1 mm"})
        return []

    MAPPERS["__test_box"], MAPPERS["__test_fillet"] = box, fillet
    first = Feature(
        ordinal=0, name="Box9", tag="__test_box", definition_kind="x", suppressed=False, outputs=(), item=11
    )
    second = Feature(
        ordinal=1,
        name="Fillet8",
        tag="__test_fillet",
        definition_kind="x",
        suppressed=False,
        outputs=(),
        item=12,
    )
    try:
        with Engine(tools.solidcraft_cli) as eng:
            eng.new_design()
            _result, ctx = replay(
                Design(source="", parameters=[], sketches={}, features=[first, second], bodies=[]), eng
            )
            names = eng.timeline_names()
    finally:
        del MAPPERS["__test_box"], MAPPERS["__test_fillet"]
    assert [names[i] for i in ctx.timeline_of[12]] == ["Fillet1"]
    assert [names[i] for i in ctx.timeline_of[11]] == ["Box1"]


def test_features_that_alone_built_a_body_are_repeated_as_that_body(tools, tmp_path):
    """The engine repeats some features only as the body they make (a shell among them): when the
    seed features are every feature that made and changed a body, the copies are that body's."""
    made = Feature(
        ordinal=1,
        name="Boss",
        tag="Extrude",
        definition_kind="extrude",
        suppressed=False,
        outputs=("b",),
        item=30,
    )
    hollowed = Feature(
        ordinal=2,
        name="Shell1",
        tag="Shell",
        definition_kind="shell",
        suppressed=False,
        outputs=("b",),
        item=31,
    )
    pattern = Pattern(
        form="circular",
        pattern_kind="resolved",
        seed_kind="features",
        seed_bodies=(),
        seed_features=(30, 31),
        axis_origin=(0.0, 0.0, 0.0),
        axis_direction=(0.0, 0.0, 1.0),
        count=3.0,
        angle_rad=6.283185307179586,
    )
    copies = Feature(
        ordinal=3,
        name="C-Pattern1",
        tag="C-Pattern",
        definition_kind="pattern",
        suppressed=False,
        outputs=(),
        pattern=pattern,
    )
    design = Design(source="", parameters=[], sketches={}, features=[made, hollowed, copies], bodies=[])
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        body = eng.execute(
            "solid.box", {"length": "4 mm", "width": "4 mm", "height": "4 mm", "corner": [10, 0, 0]}
        )["created_bodies"][0]
        first = tuple(eng.timeline_ids())
        eng.execute("solid.shell", {"faces": [[12, 2, 4]], "thickness": "1 mm", "body": body})
        ctx = Context(eng, design, {}, {}, {}, {"b": body}, {})
        ctx.timeline_of.update({30: first, 31: tuple(i for i in eng.timeline_ids() if i not in first)})
        warnings = map_pattern(copies, ctx)
        bodies = eng.measure()["bodies"]
    assert len(bodies) == 3 and len({round(b["volume_mm3"], 3) for b in bodies}) == 1
    assert "every feature that made" in " ".join(warnings)
