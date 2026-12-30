"""Thread: the face it is cut on and the thread the file's standard names, as written."""

import math
from types import SimpleNamespace

import pytest
from test_cadir11 import EXTRUDE_F, _face_geometry, document, extrude, feature, fid, literal, picked

from f3d2solidcraft.engine import CommandRefused, Engine
from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.thread import _cut, _unlettered, map_thread
from f3d2solidcraft.model import Design, Feature, Thread
from f3d2solidcraft.reader.cadir import parse_cadir

THREAD_F = fid("Thread", 1, 95)


def _thread_doc(length: dict) -> dict:
    thread = {
        "face": picked("face", "f9"),
        "spec": {
            "standard": {"standard": "ISO Metric profile", "size": literal("M8x1"), "class": "6g"},
            "major_diameter": literal(7.974),
            "pitch": literal(1.0),
            "hand": "left",
            "length": length,
            "modeled": literal(True),
        },
    }
    doc = document(
        [
            feature(EXTRUDE_F, "Extrude1", "extrude", extrude([])),
            feature(THREAD_F, "Thread1", "thread", thread),
        ],
        geometry=_face_geometry(),
    )
    doc["design"]["scopes"][0]["current"] = [
        {"at": {"kind": "after", "value": {"kind": "feature", "value": EXTRUDE_F}}}
    ]
    return doc


def test_a_thread_reads_its_face_its_size_and_class_as_written_its_hand_and_its_length():
    t = parse_cadir(_thread_doc({"kind": "blind", "value": literal(12.0)})).features[1]
    assert t.definition_kind == "thread"
    th = t.thread
    assert (th.size, th.thread_class, th.hand, th.extent, th.length_mm, th.modeled) == (
        "M8x1",
        "6g",
        "left",
        "blind",
        12.0,
        True,
    )
    assert (th.face_surfaces[0]["kind"], th.face_bodies, th.starts_at_pick) == (
        "plane",
        ("f3d:brep:entity#1",),
        False,
    )


def test_a_full_length_thread_has_no_length():
    th = parse_cadir(_thread_doc({"kind": "full"})).features[1].thread
    assert (th.extent, th.length_mm) == ("full", None)


SHAFT = {"kind": "cylinder", "origin": (0.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 3.0}
FACE = {
    "index": 1,
    "point": [10.0, 3.0, 0.0],
    "surface_type": "cylinder",
    "cylinder": {"origin": [0.0, 0.0, 0.0], "axis": [1.0, 0.0, 0.0], "radius": 3.0},
}


class _Engine:
    def __init__(self):
        self.calls = []

    def query(self, command, params):
        return {"faces": [FACE]}

    def execute(self, command, params):
        self.calls.append((command, params))
        return {"changed_bodies": ["Body1"]}


def _run(engine, **change):
    fields = {
        "face_surfaces": (SHAFT,),
        "face_bodies": ("b1",),
        "size": "1/4-20 UNC",
        "thread_class": "1A",
        "hand": "right",
        "extent": "full",
        "length_mm": None,
        "modeled": True,
        "starts_at_pick": False,
    }
    fields.update(change)
    feature = Feature(
        ordinal=4,
        name="Thread1",
        tag="Thread",
        definition_kind="thread",
        suppressed=False,
        outputs=("b1",),
        thread=Thread(**fields),
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    return map_thread(feature, Context(engine, design, {}, {}, {}, {"b1": "Body1"}, {}))


def test_a_full_thread_is_cut_on_the_face_found_by_its_surface_with_the_size_and_class_written():
    engine = _Engine()
    assert _run(engine) == []
    assert engine.calls == [
        (
            "solid.thread",
            {
                "faces": [{"body": "Body1", "point": [10.0, 3.0, 0.0]}],
                "designation": "1/4-20 UNC",
                "modeled": True,
                "class": "1A",
                "hand": "right",
                "name": "Thread1",
            },
        )
    ]


def test_a_blind_thread_runs_its_length():
    engine = _Engine()
    _run(engine, extent="blind", length_mm=8.5, thread_class=None)
    params = engine.calls[0][1]
    assert (params["extent"], params["length"], "class" in params) == ("length", "8.5 mm", False)


@pytest.mark.parametrize(
    "change, said",
    [
        ({"extent": "to_element"}, "full or blind"),
        ({"extent": "blind", "length_mm": 4.0, "starts_at_pick": True}, "starts at an end"),
        ({"size": None}, "no standard size"),
    ],
)
def test_what_is_not_read_is_refused_before_any_command(change, said):
    engine = _Engine()
    with pytest.raises(Unsupported, match=said):
        _run(engine, **change)
    assert engine.calls == []


class _Catalogue(_Engine):
    """An engine whose catalogue names only some sizes, as SolidCraft's refuses the others."""

    def __init__(self, names):
        super().__init__()
        self.names = names

    def execute(self, command, params):
        self.calls.append((command, params))
        if params["designation"] not in self.names:
            raise CommandRefused(command, f"invalid parameters: unknown thread `{params['designation']}`")
        return {"changed_bodies": ["Body1"]}


FORM = {"major_diameter_mm": 33.249, "pitch_mm": 25.4 / 11, "flank_angle_rad": math.radians(55)}


def test_a_size_whose_suffix_restates_the_pitch_in_threads_per_inch_is_cut_without_it():
    engine = _Catalogue({"G 1"})
    warnings = _run(engine, size="G 1-11", thread_class="A", **FORM)
    assert [p["designation"] for _, p in engine.calls] == ["G 1-11", "G 1"]
    assert engine.calls[-1][1]["class"] == "A" and warnings == ["the size 'G 1-11' is cut as 'G 1'"]


def test_a_suffix_that_is_not_the_pitch_s_count_stays_and_a_size_not_named_is_cut_as_a_custom_v():
    engine = _Catalogue({"Custom 7.798x0.79375x60"})
    form = {"major_diameter_mm": 7.798, "pitch_mm": 0.79375, "flank_angle_rad": math.radians(60)}
    warnings = _run(engine, size="0-48", thread_class="2B", **form)
    assert [p["designation"] for _, p in engine.calls] == ["0-48", "Custom 7.798x0.79375x60"]
    last = engine.calls[-1][1]
    assert (last["series"], "class" in last) == ("custom", False)
    assert "symmetric V of the file's major diameter, pitch and flank angle" in warnings[0]


def test_when_no_size_is_named_the_last_refusal_is_the_report():
    engine = _Catalogue(set())
    with pytest.raises(CommandRefused, match="Custom 33.249"):
        _run(engine, size="G 1-11", **FORM)
    assert len(engine.calls) == 3


def test_a_refusal_for_another_reason_is_not_retried():
    class _Thin(_Engine):
        def execute(self, command, params):
            self.calls.append((command, params))
            raise CommandRefused(command, "this 30 mm shaft is too thin for a modelled G 1 thread")

    engine = _Thin()
    with pytest.raises(CommandRefused, match="too thin"):
        _run(engine, size="G 1-11", **FORM)
    assert len(engine.calls) == 1


@pytest.mark.parametrize(
    ("size", "radius", "thread_class", "cut"),
    [("G 1", 15.2, "A", "internal"), ("Rc 1", 15.2, "A", None), ("M8", 3.5, "9Z", None)],
)
def test_a_hole_with_one_unlettered_tolerance_is_cut_in_it(tools, tmp_path, size, radius, thread_class, cut):
    """Fusion writes a class for a G hole too; its standard has one tolerance there, without a letter."""
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design()
        eng.execute("solid.box", {"length": 60, "width": 60, "height": 20, "corner": [-30, -30, 0]})
        eng.execute(
            "solid.cylinder", {"base": [0, 0, -1], "radius": radius, "height": 22, "operation": "cut"}
        )
        ctx = SimpleNamespace(engine=eng)
        params = {"face": [radius, 0, 7], "designation": size, "modeled": True}
        if cut is None:
            with pytest.raises(CommandRefused, match=size):
                _cut(ctx, {**params, "class": thread_class})
            return
        _, said = _cut(ctx, {**params, "class": thread_class})
        made = eng.measure()["bodies"][0]["volume_mm3"]
        eng.undo()
        eng.execute("solid.thread", {**params, "class": cut})
        assert made == pytest.approx(eng.measure()["bodies"][0]["volume_mm3"])
    assert repr(thread_class) in said[0] and repr(cut) in said[0]


def test_a_class_of_a_side_that_has_one_tolerance_is_told_from_both_wordings():
    assert _unlettered("`G 1` in a hole takes no tolerance class") == "internal"
    assert _unlettered("`G 1` in a hole takes class internal, not A: its standard gives one") == "internal"
    assert _unlettered("`M8` in a hole takes class 6G or 6H, not 9Z") is None


def test_a_thread_reads_its_form_in_numbers_for_a_size_the_catalogue_may_not_name():
    doc = _thread_doc({"kind": "full"})
    doc["design"]["features"][1]["definition"]["operation"]["value"]["native_options"] = {
        "f3d:flank_angle": {"kind": "angle", "value": literal(math.radians(60))}
    }
    th = parse_cadir(doc).features[1].thread
    assert (th.major_diameter_mm, th.pitch_mm) == (7.974, 1.0)
    assert th.flank_angle_rad == pytest.approx(math.radians(60))
