"""The host side of `scripts/fusion_definitions.py`: what it sends Fusion and what it reads back."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fusion_definitions.py"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("fusion_definitions", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_request_travels_in_the_source_fusion_runs(script):
    request = {"do": "export", "design": 'a "quoted" \u00e9', "out": "C:\\x"}
    scope = {"__name__": "fusion", "__file__": "x"}
    exec(compile(script.source_for(request), "sent", "exec"), scope)  # noqa: S102  (what Fusion does)
    assert scope["REQUEST"] == request and callable(scope["run"])


def test_the_answer_is_the_last_line_the_script_printed(script):
    def reply(**told):
        return json.dumps({"result": {"content": [{"type": "text", "text": json.dumps(told)}]}})

    assert script.answer_of(reply(success=True, message='noise\n{"written": "x"}\n')) == {"written": "x"}
    with pytest.raises(RuntimeError, match="boom"):
        script.answer_of(reply(success=False, error="boom"))


def test_it_waits_while_a_design_it_is_asked_for_is_open(script, monkeypatch):
    listings = iter([["Part v3", "Untitled"], ["Untitled"]])
    monkeypatch.setattr(script, "ask", lambda request, timeout: {"documents": next(listings)})
    monkeypatch.setattr(script.time, "sleep", lambda seconds: None)
    script.wait_until_closed(["Part"], 1.0, 60.0)
    assert next(listings, None) is None


def test_a_property_fusion_raises_on_is_null_and_costs_nothing_else(script):
    class Text:
        text, fontName, height, textStyle = "A", "Arial", 1.0, 1
        definition = None

        @property
        def angle(self):
            raise RuntimeError("2 : InternalValidationError : fusionText")

    read = script._text(Text())
    assert (read["text"], read["height"], read["angle"], read["box"]) == ("A", 10.0, None, None)


def test_every_item_of_a_timeline_is_listed_once_groups_opened(script):
    class List(list):
        count = property(len)
        item = list.__getitem__

    def one(index):
        return SimpleNamespace(index=index, isGroup=False)

    group = List([one(1), one(2)])
    group.isGroup = True
    assert [i.index for i in script._items(List([one(0), group, one(3), one(2)]))] == [0, 1, 2, 3]


def test_a_design_is_named_with_its_place_among_its_namesakes(script):
    assert script.split_name("Part") == ("Part", None)
    assert script.split_name("Part#2") == ("Part", 2)
    # A number sign of the name's own is no place.
    assert script.split_name("Part #A") == ("Part #A", None)
