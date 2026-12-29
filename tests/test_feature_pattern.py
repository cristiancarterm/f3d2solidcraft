"""A mirror or circular pattern that copies features: the engine repeats those features by name."""

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import Context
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
            "solid.box",
            {"length": "10 mm", "width": "10 mm", "height": "10 mm", "corner": [1, 0, 0], "name": "Boss"},
        )
        ctx = Context(eng, design, {}, {}, {}, {}, {})
        map_pattern(mirror, ctx)
        boxes = [b["bbox"] for b in eng.measure()["bodies"]]
    lows = sorted(round(b["min"][0], 6) for b in boxes)
    assert lows == [-11.0, 1.0]
