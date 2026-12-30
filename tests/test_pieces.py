"""A Fusion body made of separate pieces: no feature may leave one of them out and be reported exact."""

import pytest

from f3d2solidcraft.engine import Engine
from f3d2solidcraft.mappers import MAPPERS, Context
from f3d2solidcraft.mappers.outputs import name_outputs
from f3d2solidcraft.model import Combine, Design, Feature, Pattern
from f3d2solidcraft.reader.cadir11 import _shell_counts
from f3d2solidcraft.replay import replay


def _feature(ordinal, name, tag, outputs, shells=(), **more) -> Feature:
    return Feature(
        ordinal=ordinal,
        name=name,
        tag=tag,
        definition_kind="x",
        suppressed=False,
        outputs=outputs,
        outputs_known=True,
        output_shells=shells,
        item=ordinal + 10,
        **more,
    )


def _box(at, length="10 mm"):
    def build(feature, ctx):
        params = {"length": length, "width": "10 mm", "height": "10 mm", "corner": at, "operation": "new"}
        name_outputs(feature, ctx, ctx.engine.execute("solid.box", params), [])
        return []

    return build


@pytest.fixture
def boxes(monkeypatch):
    monkeypatch.setitem(MAPPERS, "__near", _box([5, 0, 0]))
    monkeypatch.setitem(MAPPERS, "__between", _box([-6, 0, 10], "12 mm"))


MIRROR = Pattern(
    form="mirror",
    pattern_kind="resolved",
    seed_kind="features",
    seed_bodies=(),
    mirror_origin=(0.0, 0.0, 0.0),
    mirror_normal=(1.0, 0.0, 0.0),
    seed_features=(10,),
)


def _design(*features) -> Design:
    return Design(source="", parameters=[], sketches={}, features=list(features), bodies=[])


def test_a_state_counts_the_shells_of_each_body():
    """Two pieces of one body, their faces all in one shell record, as Fusion's files have them."""
    faces = {"f1": "s1", "f2": "s1", "f3": "s1", "f4": "s1", "f5": "s2"}
    edges = {"f1": "e1", "f2": "e1", "f3": "e2", "f4": "e2"}  # the last, a sphere, has none
    state = {
        "regions": {"r1": {"body": "a"}, "r2": {"body": "b"}},
        "shells": {"s1": {"region": "r1"}, "s2": {"region": "r2"}},
        "faces": {f: {"shell": s} for f, s in faces.items()},
        "loops": {f"l{f}": {"face": f} for f in edges},
        "coedges": {f"c{f}": {"owner_loop": f"l{f}", "edge": e} for f, e in edges.items()},
    }
    assert _shell_counts(state) == {"a": 2, "b": 1}


def test_a_mirrored_copy_that_touches_nothing_stays_one_body_and_a_combine_takes_both(tools, boxes):
    first = _feature(0, "Boss", "__near", ("a",), (1,))
    mirror = _feature(1, "Mirror1", "Mirror", ("a",), (2,), pattern=MIRROR)
    other = _feature(2, "Block", "__between", ("b",), (1,))
    combine = Combine("join", "resolved", ("b",), 1, 1, tool_bodies=("a",))
    both = _feature(3, "Combine1", "Combine", ("b",), (1,), combine=combine)
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        result, _ctx = replay(_design(first, mirror, other, both), eng)
        bodies = eng.measure()["bodies"]
    assert [r.status for r in result.features] == ["exact"] * 4
    assert any("joined into one" in w for w in result.features[1].warnings)
    assert [b["volume_mm3"] for b in bodies] == [pytest.approx(3200.0)]


def test_a_mirrored_copy_against_its_seed_is_one_piece_with_it(tools, monkeypatch):
    """What the file counts one shell of: left apart, both bodies have one shell too."""
    monkeypatch.setitem(MAPPERS, "__against", _box([0, 0, 0]))
    first = _feature(0, "Boss", "__against", ("a",), (1,))
    mirror = _feature(1, "Mirror1", "Mirror", ("a",), (1,), pattern=MIRROR)
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        result, ctx = replay(_design(first, mirror), eng)
        (body,) = eng.measure()["bodies"]
    assert [r.status for r in result.features] == ["exact"] * 2
    assert body["volume_mm3"] == pytest.approx(2000.0) and ctx.body_names == {"a": body["name"]}


def test_a_join_that_does_not_give_the_files_pieces_is_not_exact(tools, boxes):
    """The copy stands apart and the file has one piece: Fusion's copy is elsewhere."""
    first = _feature(0, "Boss", "__near", ("a",), (1,))
    mirror = _feature(1, "Mirror1", "Mirror", ("a",), (1,), pattern=MIRROR)
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        result, _ctx = replay(_design(first, mirror), eng)
    assert [r.status for r in result.features] == ["exact", "fallback"]
    assert "1 shells" in result.features[1].detail


def test_a_feature_that_leaves_a_piece_out_is_not_exact(tools, boxes):
    """The file's body has two pieces and one was built: nothing here is the other one."""
    alone = _feature(0, "Boss", "__near", ("a",), (2,))
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        result, _ctx = replay(_design(alone), eng)
        left = eng.body_names()
    assert [r.status for r in result.features] == ["fallback"]
    assert "2 shells" in result.features[0].detail and left == []


def _two_boxes(at):
    """One feature that leaves a body of two boxes, or of a box with another hollowed out of it."""

    def build(feature, ctx):
        first = ctx.engine.execute(
            "solid.box", {"length": 10, "width": 10, "height": 10, "corner": [0, 0, 0]}
        )
        (body,) = first["created_bodies"]
        inside = at == [2, 2, 2]
        second = {**dict.fromkeys(("length", "width", "height"), 5 if inside else 10), "corner": at}
        way = {"operation": "cut"} if inside else {"operation": "join", "touching": "one_body"}
        ctx.engine.execute("solid.box", {**second, **way, "targets": [body]})
        name_outputs(feature, ctx, {"created_bodies": [body]}, [])
        return []

    return build


@pytest.mark.parametrize(
    ("at", "shells", "status"),
    [
        ([20, 0, 0], 1, "fallback"),  # a stray piece
        ([20, 0, 0], 2, "exact"),
        ([2, 2, 2], 1, "fallback"),  # a cavity
        ([2, 2, 2], 2, "exact"),
        # Along one edge: one shell in Fusion, two here. At a corner, two in both.
        ([10, 10, 0], 1, "exact"),
        ([10, 10, 0], 2, "exact"),
        ([10, 10, 10], 1, "fallback"),
    ],
)
def test_a_body_with_a_piece_or_a_cavity_the_file_has_not_is_not_exact(
    tools, monkeypatch, at, shells, status
):
    monkeypatch.setitem(MAPPERS, "__two", _two_boxes(at))
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        result, _ctx = replay(_design(_feature(0, "Boss", "__two", ("a",), (shells,))), eng)
    assert [r.status for r in result.features] == [status]


@pytest.mark.parametrize(
    ("at", "changed", "status"),
    [
        ([30, 0, 0], True, "fallback"),  # beside the body: nothing cut, and Fusion cut something
        ([30, 0, 0], False, "exact"),  # nor did Fusion's
        ([5, 0, 0], True, "exact"),
    ],
)
def test_a_cut_that_takes_nothing_where_fusion_s_does_is_not_exact(
    tools, boxes, monkeypatch, at, changed, status
):
    def cut(feature, ctx):
        params = {"length": 2, "width": 20, "height": 20, "corner": at}
        out = ctx.engine.execute(
            "solid.box", {**params, "operation": "cut", "targets": [ctx.body_names["a"]]}
        )
        name_outputs(feature, ctx, out, [])
        return []

    monkeypatch.setitem(MAPPERS, "__cut", cut)
    first = _feature(0, "Boss", "__near", ("a",), (1,), outputs_changed=(True,))
    second = _feature(1, "Cut", "__cut", ("a",), (1,), outputs_changed=(changed,))
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        result, _ctx = replay(_design(first, second), eng)
    assert [r.status for r in result.features] == ["exact", status]


def test_a_new_output_never_takes_the_name_of_the_body_beside_it():
    feature = _feature(1, "Extrude2", "Extrude", ("a", "c"))
    ctx = Context(None, _design(), {}, {}, {}, {"a": "Body1"}, {})
    name_outputs(feature, ctx, {"created_bodies": ["Body2"], "changed_bodies": ["Body1"]}, [])
    assert ctx.body_names == {"a": "Body1", "c": "Body2"} and ctx.orphan_bodies == ()


def test_a_copy_no_output_names_is_left_over():
    feature = _feature(1, "Mirror1", "Mirror", ("a",))
    ctx = Context(None, _design(), {}, {}, {}, {"a": "Body1"}, {})
    name_outputs(feature, ctx, {"created_bodies": ["Body1 (2)"]}, [])
    assert ctx.body_names == {"a": "Body1"} and ctx.orphan_bodies == ("Body1 (2)",)
