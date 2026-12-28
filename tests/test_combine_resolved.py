"""A combine whose target and tools the file resolves (CADIR 11): built from them."""

import pytest

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.combine import map_combine
from f3d2solidcraft.model import Combine, Design, Feature


class _Engine:
    def __init__(self):
        self.combined = []

    def execute(self, command, params):
        self.combined.append((command, params))
        return {"changed_bodies": ["Body1"]}


def _run(engine, keep_tools=False, names=None):
    combine = Combine(
        op="cut",
        target_kind="resolved_set",
        target_bodies=("t",),
        target_count=1,
        tool_count=2,
        state_bodies=5,
        tool_bodies=("a", "b"),
        keep_tools=keep_tools,
    )
    feature = Feature(
        ordinal=4,
        name="Combine1",
        tag="Combine",
        definition_kind="combine",
        suppressed=False,
        outputs=("t",),
        combine=combine,
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    bodies = names if names is not None else {"t": "Body1", "a": "Body2", "b": "Body3"}
    return map_combine(feature, Context(engine, design, {}, {}, {}, dict(bodies), {}))


def test_the_bodies_the_file_names_are_combined_with_its_operation_and_its_tools_kept_or_not():
    engine = _Engine()
    _run(engine, keep_tools=True)
    ((command, params),) = engine.combined
    assert command == "solid.combine"
    assert (params["target"], params["tools"], params["operation"], params["keep_tools"]) == (
        "Body1",
        ["Body2", "Body3"],
        "cut",
        True,
    )


def test_a_tool_that_was_not_rebuilt_is_refused():
    with pytest.raises(Unsupported, match="1 of its 3 bodies"):
        _run(_Engine(), names={"t": "Body1", "a": "Body2"})


def test_a_tool_the_file_does_not_resolve_is_named_as_such():
    combine = Combine(
        op="cut",
        target_kind="resolved_set",
        target_bodies=("t",),
        target_count=1,
        tool_count=2,
        tools_unresolved=1,
    )
    feature = Feature(
        ordinal=4,
        name="Combine1",
        tag="Combine",
        definition_kind="combine",
        suppressed=False,
        outputs=("t",),
        combine=combine,
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    with pytest.raises(Unsupported, match="1 of its 2 tools"):
        map_combine(feature, Context(_Engine(), design, {}, {}, {}, {"t": "Body1"}, {}))
