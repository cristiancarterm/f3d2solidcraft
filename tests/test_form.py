"""A Form: its T-spline cage read from the file, made a cage of quads, and rebuilt in the Form editor."""

import dataclasses
import math

import pytest
from test_cadir11 import _xyz, body, document, literal

from f3d2solidcraft.engine import CommandRefused, Engine
from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers import form as forms
from f3d2solidcraft.mappers.form import map_form, quad_cage
from f3d2solidcraft.model import Design, Feature, Form, FrozenPiece
from f3d2solidcraft.reader.cadir import parse_cadir

FORM_F = "f3d:design:timeline-item#52:stream:68992"
SHEET = "f3d:brep:entity#11"
CAGE = "f3d:tspline:body#1"
#: Two quads side by side, sharing the edge from point 1 to point 4.
STRIP = [(0, 0, 0), (10, 0, 0), (20, 0, 0), (20, 10, 0), (10, 10, 0), (0, 10, 0)]


def _subd(**over) -> dict:
    ends = [(0, 1), (1, 4), (4, 5), (5, 0), (1, 2), (2, 3), (3, 4)]
    side = lambda edge, back=False: {"edges": [{"edge": edge, "reversed": back}]}
    cage = {
        "vertices": [{"point": _xyz(*p), "tag": "crease"} for p in STRIP],
        "edges": [
            {
                "vertices": list(e),
                "sharpness": [0.0, 0.0],
                "knot_interval": 1.0,
                "tag": "smooth" if e == (1, 4) else "crease",
            }
            for e in ends
        ],
        "faces": [
            {"sides": [side(0), side(1), side(2), side(3)]},
            {"sides": [side(4), side(5), side(6), side(1, True)]},
        ],
    }
    return {"id": "subd#1", "scheme": "t_spline", "cage": {**cage, **over}}


def _form_doc(subd: dict, *others: dict) -> dict:
    form = {
        "id": FORM_F,
        "suppressed": literal(False),
        "definition": {"operation": {"kind": "unresolved", "value": {"family": "form"}}},
    }
    geometry = {
        "bodies": [{**body(11), "kind": "sheet"}, {"id": CAGE, "kind": "sheet"}, {"id": "w", "kind": "wire"}],
        "regions": [{"id": "r1", "body": SHEET}, {"id": "r2", "body": CAGE}],
        "shells": [
            {"id": "s1", "region": "r1", "members": []},
            {"id": "s2", "region": "r2", "members": [{"kind": "subd", "id": "subd#1"}]},
        ],
        "faces": [{"id": "f1", "shell": "s1", "surface": "u1", "loops": {}}],
        "subds": [subd],
    }
    doc = document([form, *others], geometry=geometry)
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": FORM_F}}}
    ]
    return doc


def test_an_unnamed_form_has_a_row_of_its_own_with_its_cage_and_the_body_after_it():
    parts = parse_cadir(_form_doc(_subd()))
    (form,) = parts.features
    assert (form.name, form.tag, form.definition_kind) == ("Form (unnamed in the file)", "Form", "form")
    assert form.form.points == tuple(tuple(map(float, p)) for p in STRIP)
    assert form.form.faces == ((0, 1, 4, 5), (1, 2, 3, 4)) and form.form.unread == ""
    assert [(p.of, p.faces) for p in form.frozen] == [(SHEET, 1)]
    # neither the cage nor a wire Fusion keeps aside is a body of the design
    assert [b.id for b in parts.bodies] == [SHEET] and parts.not_features == ()


@pytest.mark.parametrize(
    ("over", "said"),
    [
        (
            {"edges": [{**e, "knot_interval": i + 1.0} for i, e in enumerate(_subd()["cage"]["edges"])]},
            "spans",
        ),
        ({"edges": [{**e, "sharpness": [2.0, 2.0]} for e in _subd()["cage"]["edges"]]}, "sharp edges"),
        ({"edges": [{**e, "tag": "crease"} for e in _subd()["cage"]["edges"]]}, "a crease inside"),
        ({"vertices": [{"point": _xyz(*p), "weight": 2.0} for p in STRIP]}, "weighted points"),
        ({"faces": [{"sides": _subd()["cage"]["faces"][0]["sides"][:3]}]}, "a face with 3 sides"),
    ],
)
def test_what_a_plain_cage_cannot_hold_is_named(over, said):
    assert said in parse_cadir(_form_doc(_subd(**over))).features[0].form.unread


def test_two_forms_leave_the_cage_unassigned():
    second = {**_form_doc(_subd())["design"]["features"][0], "id": FORM_F.replace("68992", "70000")}
    assert [f.form for f in parse_cadir(_form_doc(_subd(), second)).features] == [None, None]


def _cup(around: int = 8, rings: int = 3) -> Form:
    """A cup: a pole at the origin, drawn as a ring of equal points, then rings that widen as they rise."""
    points = []
    for r in range(rings + 1):
        for k in range(around):
            turn = 2 * math.pi * k / around
            points.append((10.0 * r * math.cos(turn), 10.0 * r * math.sin(turn), 3.0 * r * r))
    points = [(0.0, 0.0, 0.0)] * around + points[around:]
    faces = [
        (
            r * around + k,
            r * around + (k + 1) % around,
            (r + 1) * around + (k + 1) % around,
            (r + 1) * around + k,
        )
        for r in range(rings)
        for k in range(around)
    ]
    return Form(tuple(points), tuple(faces), "")


def test_a_ring_of_equal_points_becomes_a_pole_of_paired_faces():
    cup = _cup()
    cage = quad_cage(cup.points, cup.faces)
    assert len(cage.points) == 25 and len(cage.poles) == 1 and cage.points[cage.poles[0]] == (0.0, 0.0, 0.0)
    assert len(cage.faces) == 4 + 16 and all(len(set(f)) == 4 for f in cage.faces)
    assert sum(cage.poles[0] in f for f in cage.faces) == 4


def test_a_cage_without_a_pole_is_kept_as_it_is():
    points, faces = tuple(tuple(map(float, p)) for p in STRIP), ((0, 1, 4, 5), (1, 2, 3, 4))
    cage = quad_cage(points, faces)
    assert (cage.points, cage.faces, cage.poles) == (points, faces, ())


def test_a_pole_of_an_odd_number_of_faces_is_refused():
    cup = _cup(around=5)
    with pytest.raises(Unsupported, match="5 faces of this Form's cage meet at one point"):
        quad_cage(cup.points, cup.faces)


def _feature(form: Form | None, step=None, **over) -> Feature:
    row = Feature(
        ordinal=0,
        name="Form (unnamed in the file)",
        tag="Form",
        definition_kind="form",
        suppressed=False,
        outputs=(SHEET,),
        form=form,
        frozen=(FrozenPiece(SHEET, SHEET, 1, step=step),),
    )
    return dataclasses.replace(row, **over)


def _context(engine) -> Context:
    design = Design(source="", parameters=[], sketches={}, features=[], bodies=[])
    return Context(engine, design, {}, {}, {}, {}, {})


@pytest.mark.parametrize(
    ("row", "said"),
    [
        (_feature(dataclasses.replace(_cup(), unread="weighted points")), "weighted points"),
        (_feature(_cup()), "one body after this Form"),
        (_feature(_cup(), step="x", outputs=(SHEET, "other")), "one body after this Form"),
        (_feature(None), "cadmpeg decoded this Form as"),
    ],
)
def test_a_form_the_file_does_not_settle_is_refused_before_the_engine(row, said):
    with pytest.raises(Unsupported, match=said):
        map_form(row, _context(None))


def _sheet_step(engine: Engine, form: Form, path) -> None:
    """The body a Form of this cage makes, as STEP: the reference the mapper is then measured against."""
    engine.new_design("reference")
    editor = forms._Editor(engine)
    forms._build(editor, quad_cage(form.points, form.faces))
    engine.execute("form.prototype.commit", {"tolerance": 0.001})
    engine.query("file.export_step", {"path": str(path)})


def _tube(around: int = 6, rings: int = 2) -> Form:
    points = [
        (20 * math.cos(2 * math.pi * k / around), 20 * math.sin(2 * math.pi * k / around), 15.0 * r)
        for r in range(rings + 1)
        for k in range(around)
    ]
    faces = [
        (
            r * around + k,
            r * around + (k + 1) % around,
            (r + 1) * around + (k + 1) % around,
            (r + 1) * around + k,
        )
        for r in range(rings)
        for k in range(around)
    ]
    return Form(tuple(points), tuple(faces), "")


def test_a_closed_tube_is_rebuilt_point_for_point_and_stays_a_form(tools, tmp_path):
    """On the engine: every point of the cage where the file has it, and nothing left of the reference."""
    tube, step = _tube(), tmp_path / "tube.step"
    with Engine(tools.solidcraft_cli, [tmp_path]) as engine:
        _sheet_step(engine, tube, step)
        engine.new_design("rebuilt")
        ctx = _context(engine)
        warnings = map_form(_feature(tube, step), ctx)
        assert "18 control points and 12 faces" in warnings[0]
        assert engine.body_names() == [ctx.body_names[SHEET]]
        (made,) = engine.timeline_ids()
        engine.query("form.edit", {"feature": made})
        points = engine.query("form.prototype.inspect")["points"]
        assert len(points) == 18
        assert all(min(math.dist(p, q) for q in points) < 1e-9 for p in tube.points)
        engine.query("form.prototype.close")


def test_a_form_that_lies_elsewhere_is_refused_with_the_distance(tools, tmp_path):
    tube, step = _tube(), tmp_path / "tube.step"
    moved = dataclasses.replace(tube, points=((25.0, 0.0, 0.0), *tube.points[1:]))
    with Engine(tools.solidcraft_cli, [tmp_path]) as engine:
        _sheet_step(engine, tube, step)
        engine.new_design("rebuilt")
        with pytest.raises(Unsupported, match=r"lies \d+\.\d+ mm from the body the file has"):
            map_form(_feature(moved, step), _context(engine))


def test_a_refused_edit_closes_the_editor():
    class _Refusing:
        def __init__(self):
            self.closed = False

        def execute(self, command, params):
            return {"created_bodies": ["reference"], "component": 1}

        def query(self, command, params=None):
            if command == "form.prototype.close":
                self.closed = True
                return {}
            raise CommandRefused(command, "no")

    engine = _Refusing()
    with pytest.raises(CommandRefused):
        map_form(_feature(_tube(), "tube.step"), _context(engine))
    assert engine.closed
