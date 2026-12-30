"""A saved design that opens as it was saved: references kept once a body beside them goes, and the check."""

import math

import pytest

from f3d2solidcraft.engine import CommandRefused, Engine, repick_lost
from f3d2solidcraft.verify import (
    Verification,
    check_reopened,
    compare,
    measure_shapes,
    settle_by_shape,
)

LENGTH, WIDTH, HEIGHT, CORNER = 40.0, 30.0, 10.0, 3.0


def _rimmed_block(engine: Engine, name: str) -> None:
    """A block with rounded corners and a 1 x 2 mm rim swept along its top edges, joined to it alone."""
    a, b, r = LENGTH, WIDTH, CORNER
    lines = [((r, 0), (a - r, 0)), ((a, r), (a, b - r)), ((a - r, b), (r, b)), ((0, b - r), (0, r))]
    centers = [(a - r, r), (a - r, b - r), (r, b - r), (r, r)]
    engine.execute("sketch.create", {"plane": "XY", "name": f"{name} outline"})
    for i, (start, end) in enumerate(lines):
        engine.execute("sketch.line", {"points": [start, end]})
        arc = {"center": centers[i], "start": end, "end": lines[(i + 1) % 4][0]}
        engine.execute("sketch.arc.center_point", arc)
    engine.execute("sketch.finish", {})
    body = {"operation": "new", "name": f"{name} body", "body_name": name}
    engine.execute(
        "solid.extrude", {"sketch": f"{name} outline", "profiles": [0], "distance": HEIGHT, **body}
    )
    plane = {"origin": [a / 2, 0, HEIGHT], "x_dir": [0, 1, 0], "y_dir": [0, 0, 1]}
    engine.execute("sketch.create", {"plane": plane, "name": f"{name} profile"})
    engine.execute("sketch.line", {"points": [[0, -1], [1, -1], [1, 1], [0, 1]], "closed": True})
    engine.execute("sketch.finish", {})
    k = r * math.sqrt(0.5)
    path = [(a / 2, 0), (a - r + k, r - k), (a, b / 2), (a - r + k, b - r + k)]
    path += [(a / 2, b), (r - k, b - r + k), (0, b / 2), (r - k, r - k)]
    engine.execute(
        "solid.sweep",
        {
            "sketch": f"{name} profile",
            "profiles": [0],
            "path_body": name,
            "path_edges": [[x, y, HEIGHT] for x, y in path],
            "operation": "join",
            "targets": [name],
            "name": f"{name} rim",
        },
    )


def test_a_chamfer_named_after_a_body_that_goes_is_made_again(tools, tmp_path):
    """On the engine: a twin at the same place lends its face names to the part, then is deleted."""
    with Engine(tools.solidcraft_cli, [tmp_path]) as engine:
        engine.new_design("twins")
        _rimmed_block(engine, "Twin")
        twin = engine.timeline_ids()
        _rimmed_block(engine, "Part")
        sides = [(LENGTH / 2, 0), (LENGTH, WIDTH / 2), (LENGTH / 2, WIDTH), (0, WIDTH / 2)]
        edges = [[x, y, HEIGHT + 1] for x, y in sides]
        engine.execute("solid.chamfer", {"body": "Part", "edges": edges, "distance": 0.3, "name": "Edge"})
        (whole,) = engine.body_readings(["Part"])
        engine.execute("timeline.delete", {"features": twin})
        repick_lost(engine)
        assert engine.timeline_errors() == {}
        (healed,) = engine.body_readings(["Part"])
        assert healed["volume_mm3"] == pytest.approx(whole["volume_mm3"], rel=1e-9)
        saved = tmp_path / "part.sc"
        engine.save(saved)
        assert check_reopened(engine, saved, [whole]) == []


def test_a_projection_named_after_a_body_that_goes_is_linked_again(tools, tmp_path):
    with Engine(tools.solidcraft_cli, [tmp_path]) as engine:
        engine.new_design("twins")
        _rimmed_block(engine, "Twin")
        twin = engine.timeline_ids()
        _rimmed_block(engine, "Part")
        engine.execute("sketch.create", {"plane": "XY", "name": "S"})
        sides = [(LENGTH / 2, 0), (LENGTH, WIDTH / 2), (LENGTH / 2, WIDTH), (0, WIDTH / 2)]
        for x, y in sides:
            engine.execute("sketch.project", {"refs": [{"edge": [x, y, HEIGHT + 1], "body": "Part"}]})
        engine.execute("sketch.finish", {})
        engine.execute("timeline.delete", {"features": twin})
        assert [name for name, _ in engine.timeline_errors().values()] == ["S"]
        assert repick_lost(engine) == ["S"]
        saved = tmp_path / "part.sc"
        engine.save(saved)
        engine.open(saved)
        assert engine.timeline_errors() == {}


def test_a_sketch_is_linked_again_on_the_body_as_it_was_when_it_was_drawn(tools, tmp_path):
    """A chamfer before it lost its edges too: linked first, the sketch would take the unchamfered ones."""
    with Engine(tools.solidcraft_cli, [tmp_path]) as engine:
        engine.new_design("twins")
        _rimmed_block(engine, "Twin")
        twin = engine.timeline_ids()
        _rimmed_block(engine, "Part")
        engine.execute(
            "solid.chamfer", {"body": "Part", "edges": [[LENGTH / 2, 0, HEIGHT + 1]], "distance": 0.3}
        )
        engine.execute("sketch.create", {"plane": "XY", "name": "S"})
        source = {"edge": [LENGTH / 2, 0.3, HEIGHT + 1], "body": "Part"}
        engine.execute("sketch.project", {"refs": [source]})
        sketch = engine.execute("sketch.finish", {})["sketch"]
        engine.execute("timeline.delete", {"features": twin})
        repick_lost(engine)
        assert engine.timeline_errors() == {}
        (line,) = engine.query("sketch.inspect", {"sketch": sketch})["curves"]
        assert line["start_at"][1] == pytest.approx(0.3)


class _Timeline:
    """A timeline whose failed features are cured by making them again, unless refused."""

    def __init__(self, errors: dict, made: dict, refused: tuple[int, ...] = ()):
        self.errors, self.made, self.refused, self.calls = errors, made, refused, []
        self.links: dict = {}

    def timeline_errors(self):
        return {k: v for k, v in self.errors.items() if v}

    def query(self, command, params):
        assert command == "timeline.inspect"
        return {"definition": {"body": "Part"}}

    def execute(self, command, params):
        self.calls.append((command, params["feature"], params["command"]))
        if params["feature"] in self.refused:
            raise CommandRefused(command, "no such edge")
        self.errors[params["feature"]] = None


def test_only_what_this_run_made_is_made_again_and_a_refusal_leaves_it_failed():
    engine = _Timeline(
        {1: ("A", "lost"), 2: ("B", "lost"), 3: ("C", "lost")},
        {1: ("solid.chamfer", {}), 2: ("solid.fillet", {})},
        refused=(2,),
    )
    assert repick_lost(engine) == ["A"]
    assert engine.calls == [
        ("timeline.redefine", 1, "solid.chamfer"),
        ("timeline.redefine", 2, "solid.fillet"),
    ]


class _DrawnFromAFace:
    """An extrude of a face, 53, whose own sketch, 52, lost the face; made again it draws sketch 54."""

    def __init__(self, users: list[str]):
        self.made = {53: ("solid.extrude", {"faces": [[0, 0, 0]]})}
        self.sketch, self.users, self.deleted = 52, users, []
        self.links: dict = {}

    def timeline_errors(self):
        gone = 52 in self.deleted
        return (
            {} if gone else {52: ("Sketch1", "lost"), **({53: ("Cut", "lost")} if self.sketch == 52 else {})}
        )

    def query(self, command, params):
        if command == "timeline.inspect":
            return {"definition": {"sketch": self.sketch}}
        assert (command, params) == ("timeline.dependents", {"feature": 52})
        return {"deleted_with_it": self.users, "would_fail": []}

    def execute(self, command, params):
        if command == "timeline.redefine":
            self.sketch = 54
        else:
            self.deleted += params["features"]


@pytest.mark.parametrize(("users", "deleted"), [([], [52]), (["Other"], [])])
def test_the_sketch_a_remade_feature_leaves_goes_unless_something_uses_it(users, deleted):
    engine = _DrawnFromAFace(users)
    assert repick_lost(engine) == ["Cut"]
    assert engine.deleted == deleted


def _reading(name: str, volume: float = 1000.0) -> dict:
    box = {"min": [0.0] * 3, "max": [10.0] * 3}
    return {"name": name, "faces": 6, "volume_mm3": volume, "bbox": box, "center_of_mass": [5.0] * 3}


class _Reopened:
    def __init__(self, bodies, errors=None, refuses=False):
        self.bodies, self.errors, self.refuses = bodies, errors or {}, refuses

    def open(self, path):
        if self.refuses:
            raise CommandRefused("doc.open", "not a design")

    def timeline_errors(self):
        return self.errors

    def body_readings(self):
        return list(self.bodies)


def test_what_the_reopened_file_shows_otherwise_is_said(tmp_path):
    saved = [_reading("Body1"), _reading("Body2")]
    assert check_reopened(_Reopened(saved), tmp_path, saved) == []
    failing = _Reopened([_reading("Body1"), _reading("Body2", 1010.0)], {7: ("Edge", "lost its edge")})
    assert check_reopened(failing, tmp_path, saved) == [
        "Edge fails: lost its edge",
        "the body 'Body2' is not the one that was saved",
    ]
    assert check_reopened(_Reopened([], refuses=True), tmp_path, saved) == [
        "the saved file does not open: not a design"
    ]


def test_a_design_that_reopens_otherwise_is_not_verified():
    assert Verification().ok
    assert not Verification(reopen_errors=["Edge fails: lost its edge"]).ok


class _Compared:
    """The converted design with the original inserted beside it, and one distance for every pair."""

    def __init__(self, inserted, deviation):
        self.inserted, self.deviation, self.names, self.asked = inserted, deviation, ["Body1"], []

    def body_names(self):
        return list(self.names)

    def execute(self, command, params):
        assert command == "file.insert_step"
        self.names += [b["name"] for b in self.inserted]

    def body_readings(self, names):
        return [b for b in self.inserted if b["name"] in names]

    def query(self, command, params):
        assert command == "inspect.compare"
        self.asked.append((params["a"], params["b"]))
        return {"deviation": {"max_mm": self.deviation}}


@pytest.mark.parametrize(("deviation", "ok"), [(0.002, True), (0.02, False)])
def test_faces_split_otherwise_are_settled_by_the_distance_between_the_surfaces(tmp_path, deviation, ok):
    original, split = _reading("original"), {**_reading("Body1"), "faces": 7}
    engine = _Compared([{**_reading("original (2)"), "volume_mm3": 1.0}, _reading("original (3)")], deviation)
    v = compare([original], [split])
    assert not v.ok
    measured = measure_shapes(engine, tmp_path, [original], [split])
    assert engine.asked == [("Body1", "original (3)")] and measured == {("original", "Body1"): deviation}
    (said,) = settle_by_shape(v, measured)
    assert v.ok is ok and v.matched[0].deviation_mm == deviation and not v.matched[0].faces_equal
    assert ("same shape" in said) is ok


def test_nothing_is_inserted_when_every_pair_has_the_same_faces(tmp_path):
    engine = _Compared([], 0.0)
    assert measure_shapes(engine, tmp_path, [_reading("original")], [_reading("Body1")]) == {}
    assert engine.names == ["Body1"]
