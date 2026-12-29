"""Thread: the face it is cut on and the thread the file's standard names, as written."""

import pytest
from test_cadir11 import EXTRUDE_F, _face_geometry, document, extrude, feature, fid, literal, picked

from f3d2solidcraft.mappers import Context, Unsupported
from f3d2solidcraft.mappers.thread import map_thread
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
