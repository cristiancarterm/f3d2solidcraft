"""A mirror of bodies about the plane CADIR 11 resolves."""

import pytest

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.pattern import map_pattern
from f3d2solidcraft.model import Design, Feature, Pattern


class _Engine:
    def __init__(self):
        self.mirrored = []

    def execute(self, command, params):
        self.mirrored.append((command, params))
        return {"created_bodies": ["Body2"]}


def _run(engine, **more):
    pattern = Pattern(
        **{
            "form": "mirror",
            "pattern_kind": "resolved",
            "seed_kind": "bodies",
            "seed_bodies": ("b1",),
            "mirror_origin": (0.0, 0.0, 0.0),
            "mirror_normal": (1.0, 0.0, 0.0),
            **more,
        }
    )
    feature = Feature(
        ordinal=6,
        name="Mirror1",
        tag="Mirror",
        definition_kind="pattern",
        suppressed=False,
        outputs=("b2",),
        pattern=pattern,
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    return map_pattern(feature, Context(engine, design, {}, {}, {}, {"b1": "Body1"}, {}))


def test_the_seed_bodies_are_mirrored_about_the_resolved_plane_joined_or_not():
    engine = _Engine()
    _run(engine, join=True)
    ((command, params),) = engine.mirrored
    assert command == "solid.mirror"
    assert params["bodies"] == ["Body1"] and params["combine"] is True
    assert params["plane"] == {"origin": [0.0, 0.0, 0.0], "normal": [1.0, 0.0, 0.0]}


def test_a_pattern_other_than_a_mirror_still_says_what_it_lacks():
    with pytest.raises(Unsupported, match="circular"):
        _run(_Engine(), form="circular")
