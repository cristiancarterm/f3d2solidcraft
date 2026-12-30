"""The comparison of a design's answers to its parameters with Fusion's, on synthetic references."""

import pytest

from f3d2solidcraft import parametric
from f3d2solidcraft.engine import Engine


def _box(height, name="Body", faces=6):
    return {
        "name": name,
        "faces": faces,
        "volume": 600.0 * height,
        "centre": [10.0, 15.0, height / 2],
        "box": [[0.0, 0.0, 0.0], [20.0, 30.0, height]],
    }


def _parameter(name, value, **more):
    row = {"name": name, "kind": "model", "expression": f"{value} mm", "unit": "mm", "value": value}
    return {**row, "role": None, "owner": None, "owner_type": None, "count": False, **more}


def _reference(parameters, changes, bodies=None):
    rows = {
        name: {"unhealthy": [], **change} if "skipped" not in change else change
        for name, change in changes.items()
    }
    return {"bodies": bodies or [_box(10.0)], "parameters": parameters, "changes": rows, "sketches": []}


def _saved_box(tools, folder, height, *extra):
    path = folder / "box.solidcraft"
    with Engine(tools.solidcraft_cli, [folder]) as eng:
        eng.new_design("box")
        eng.execute("parameters.add", {"name": "fusion_d1", "expression": "10 mm"})
        for name, expression in extra:
            eng.execute("parameters.add", {"name": name, "expression": expression})
        eng.execute("solid.box", {"length": 20, "width": 30, "height": height, "corner": [0, 0, 0]})
        eng.save(path)
    return path


def _check(tools, path, reference):
    with Engine(tools.solidcraft_cli, [path.parent]) as eng:
        return parametric.check_parameters(eng, path, reference)


def test_a_box_that_follows_its_height_as_fusion_does_is_proven(tools, tmp_path):
    reference = _reference([_parameter("d1", 10.0)], {"d1": {"value": 10.5, "bodies": [_box(10.5)]}})
    check = _check(tools, _saved_box(tools, tmp_path, "fusion_d1"), reference)
    assert [(o.presence, o.result) for o in check.outcomes] == [(parametric.AS_PARAMETER, parametric.SAME)]
    assert check.proven


def test_a_parameter_nothing_follows_has_no_effect_where_it_has_one_in_fusion(tools, tmp_path):
    reference = _reference([_parameter("d1", 10.0)], {"d1": {"value": 10.5, "bodies": [_box(10.5)]}})
    check = _check(tools, _saved_box(tools, tmp_path, "10 mm"), reference)
    assert [(o.presence, o.result) for o in check.outcomes] == [(parametric.IDLE, parametric.NO_EFFECT)]
    assert not check.proven


def test_a_different_answer_says_by_how_much(tools, tmp_path):
    reference = _reference([_parameter("d1", 10.0)], {"d1": {"value": 10.5, "bodies": [_box(12.0)]}})
    (outcome,) = _check(tools, _saved_box(tools, tmp_path, "fusion_d1"), reference).outcomes
    assert outcome.result == parametric.DIFFERENT
    assert "volume +300 for +1200" in outcome.detail


def test_a_design_with_nothing_changed_is_not_proven(tools, tmp_path):
    reference = _reference([_parameter("d1", 10.0)], {"d1": {"skipped": "driven"}})
    check = _check(tools, _saved_box(tools, tmp_path, "fusion_d1"), reference)
    assert check.counts() == {parametric.NOT_CHANGED: 1}
    assert not check.proven


def test_counterparts_name_each_way_a_parameter_can_be_there():
    listed = [
        {"name": "Width", "source": "user", "expression": "20 mm", "value": 20.0, "uses": []},
        {"name": "fusion_d9", "source": "user", "expression": "4 mm", "value": 4.0, "uses": []},
        {"name": "d1", "source": "sketch", "expression": "Width / 2", "value": 10.0, "uses": ["Width"]},
        {
            "name": "d2",
            "source": "feature",
            "expression": "-3 mm",
            "value": -3.0,
            "uses": [],
            "feature": "Extrude1",
            "input": "Distance",
        },
    ]
    parameters = [
        _parameter("Width", 20.0),
        _parameter("d5", 10.0, expression="Width / 2", owner="Sketch1", owner_type="Sketch"),
        _parameter("d6", 3.0, role="AlongDistance", owner="Extrude1", owner_type="ExtrudeFeature"),
        _parameter("d7", 8.0, role="Radius", owner="Fillet1", owner_type="FilletFeature"),
        _parameter("d9", 4.0),
    ]
    found = parametric.counterparts(parameters, listed)
    assert found == {
        "Width": parametric.Counterpart(parametric.AS_PARAMETER, "Width"),
        "d5": parametric.Counterpart(parametric.AS_FORMULA, "d1"),
        "d6": parametric.Counterpart(parametric.AS_NUMBER, "d2", negated=True),
        "d7": parametric.Counterpart(parametric.MISSING),
        "d9": parametric.Counterpart(parametric.IDLE, "fusion_d9"),
    }


@pytest.mark.parametrize(
    ("fusion", "ours", "result"),
    [
        (None, None, parametric.FAILS_IN_BOTH),
        (10.5, None, parametric.BUILD_ERROR),
        (None, 10.5, parametric.FAILS_IN_FUSION),
        (10.0, 10.0, parametric.INERT),
        (10.5, 10.0, parametric.NO_EFFECT),
        (10.0, 10.5, parametric.DIFFERENT),
        (10.5, 10.5, parametric.SAME),
    ],
)
def test_each_pair_of_answers_has_its_result(fusion, ours, result):
    def bodies(height):
        return None if height is None else [parametric.truth(_box(height))]

    start = bodies(10.0)
    assert parametric.judge((start, bodies(fusion)), (start, bodies(ours)), [(0, 0)])[0] == result


def test_a_sketch_free_where_fusion_holds_it_is_a_defect():
    sketch = {
        "name": "Sketch1",
        "fully_constrained": True,
        "constraints": {"CoincidentConstraint": 4},
        "curves": {"count": 4, "projected": 0},
        "points": {"free": 0, "fixed": 1},
        "dimensions": [{"driving": True}, {"driving": False}],
    }
    ours = {"name": "Sketch1", "dof": 3, "curves": 4, "constraints": 1, "dimensions": 1, "fixed": 1}
    (row,) = parametric.compare_sketches({"sketches": [sketch]}, [ours])
    assert row["freer"] and row["constraints"] == [4, 1] and row["dimensions"] == [1, 1]
    (held,) = parametric.compare_sketches({"sketches": [sketch]}, [{**ours, "dof": 0}])
    assert not held["freer"]


def test_a_change_fusion_marks_without_making_it_is_a_failure_there():
    """A sketch Fusion can no longer solve keeps its last result, under a warning."""
    start, pairs = [parametric.truth(_box(10.0))], [(0, 0)]
    mark = [{"name": "Sketch1", "state": 1, "message": "failed"}]
    stuck = {"unhealthy": mark, "bodies": [_box(10.0)]}
    warned = {"unhealthy": mark, "bodies": [_box(10.5)]}
    assert parametric.fusion_answer(start, stuck, pairs) is None
    assert parametric.fusion_answer(start, {"unhealthy": [], "bodies": [_box(10.0)]}, pairs) == start
    assert parametric.fusion_answer(start, warned, pairs) == [parametric.truth(_box(10.5))]


def test_an_answer_fusion_itself_marks_is_reported_apart(tools, tmp_path):
    mark = [{"name": "Extrude2", "state": 1, "message": "lost its reference"}]
    change = {"value": 10.5, "unhealthy": mark, "bodies": [_box(12.0)]}
    reference = _reference([_parameter("d1", 10.0)], {"d1": change})
    check = _check(tools, _saved_box(tools, tmp_path, "fusion_d1"), reference)
    assert check.counts() == {parametric.MARKED: 1}
    assert not check.proven


def test_a_body_that_comes_apart_is_the_same_matter_in_one_piece_or_two():
    halves = [parametric.truth(_box(10.0)), parametric.truth(_box(4.0))]
    halves[1]["bbox"] = {"min": [0.0, 0.0, 20.0], "max": [20.0, 30.0, 24.0]}
    halves[1]["center_of_mass"] = [10.0, 15.0, 22.0]
    start = [parametric.truth(_box(24.0))]
    assert parametric.judge((start, halves), (start, [parametric._together(halves)]), [(0, 0)]) == (
        parametric.SAME,
        "bodies +0 for +1",
    )
    shorter = [parametric.truth(_box(23.0))]
    assert parametric.volume_gap((start, halves), (start, shorter), [(0, 0)]) == pytest.approx(0.9)
    assert parametric.judge((start, halves), (start, shorter), [(0, 0)])[0] == parametric.DIFFERENT


def test_the_same_shape_split_into_other_faces_is_told_apart():
    start = [parametric.truth(_box(10.0))]
    after, split = [parametric.truth(_box(10.5))], [parametric.truth(_box(10.5, faces=8))]
    result, detail = parametric.judge((start, after), (start, split), [(0, 0)])
    assert result == parametric.SAME_SPLIT and "faces +2 for +0" in detail
    resplit = [parametric.truth(_box(10.0, faces=5))]
    assert parametric.judge((start, resplit), (start, start), [(0, 0)])[0] == parametric.INERT


def test_a_free_sketch_that_places_the_same_matter_elsewhere_is_told_apart(tools, tmp_path):
    moved = _box(10.5)
    moved["box"] = [[c + 1.0 for c in corner] for corner in moved["box"]]
    moved["centre"] = [c + 1.0 for c in moved["centre"]]
    row = _parameter("d1", 10.0, owner="Sketch1", owner_type="Sketch")
    sketch = {
        "name": "Sketch1",
        "fully_constrained": False,
        "constraints": {},
        "curves": {"count": 4, "projected": 0},
        "points": {"free": 2, "fixed": 1},
        "dimensions": [],
    }
    reference = _reference([row], {"d1": {"value": 10.5, "bodies": [moved]}}) | {"sketches": [sketch]}
    check = _check(tools, _saved_box(tools, tmp_path, "fusion_d1"), reference)
    assert check.counts() == {parametric.LOOSE: 1}
    assert not check.proven


def test_a_formula_that_is_one_term_of_a_longer_place_is_found_there():
    """A plane whose base is off the origin: its offset is that place plus Fusion's own formula."""
    listed = [
        {"name": "Deep", "source": "user", "expression": "3 mm", "value": 3.0, "uses": []},
        {
            "name": "d1",
            "source": "feature",
            "expression": "37.5 mm + (-Deep)",
            "value": 34.5,
            "uses": ["Deep"],
            "feature": "Plane1",
            "input": "Offset",
        },
    ]
    row = _parameter("d4", -3.0, expression="-Deep", role="AlongDistance", owner="Plane1")
    found = parametric.counterparts([_parameter("Deep", 3.0), row], listed)
    assert found["d4"] == parametric.Counterpart(parametric.AS_FORMULA, "d1", term="(-Deep)")


def test_dimensions_of_one_formula_are_told_apart_by_what_the_conversion_says():
    """Two dimensions restate `Wall`: by their order the second would be taken for the first."""
    formula = {"source": "sketch", "expression": "Wall", "value": 2.0, "uses": ["Wall"]}
    listed = [{"name": "Wall", "source": "user", "expression": "2 mm", "value": 2.0, "uses": []}]
    listed += [{"name": name, **formula} for name in ("d7", "d8", "d9")]
    rows = [
        _parameter(name, 2.0, expression="Wall", owner="Sketch1", owner_type="Sketch")
        for name in ("d1", "d2")
    ]
    found = parametric.counterparts(
        [_parameter("Wall", 2.0), *rows], listed, {"d1": ["d9"], "d2": ["d7", "d8"]}
    )
    assert found["d1"] == parametric.Counterpart(parametric.AS_FORMULA, "d9")
    assert found["d2"] == parametric.Counterpart(parametric.AS_FORMULA, "d7", also=("d8",))
