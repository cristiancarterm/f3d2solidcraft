import json
import sys
from pathlib import Path

import pytest

from f3d2solidcraft.engine import CommandRefused, Engine, EngineError, _reply


def test_engine_runs_commands_and_measures(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("solid.box", {"length": 20, "width": 30, "height": 10})
        assert eng.mutations == 1
        total = eng.measure()["total"]
        assert total["volume_mm3"] == pytest.approx(6000.0)
        eng.undo()
        assert eng.measure()["body_count"] == 0


def test_batch_is_atomic(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        results = eng.batch(
            [
                {"command": "sketch.create", "params": {"plane": "XY"}},
                {"command": "sketch.circle.center", "params": {"center": [0, 0], "radius": 5}},
            ]
        )
        assert results[1]["created"]["curves"] == ["c1"]
        assert eng.mutations == 2
        with pytest.raises(CommandRefused) as err:
            eng.batch(
                [
                    {"command": "sketch.finish", "params": {}},
                    {"command": "solid.fillet", "params": {"edges": [[99, 99, 99]], "radius": 1}},
                ]
            )
        assert err.value.command == "solid.fillet"
        assert eng.mutations == 2


def test_engine_reports_refused_command(tools):
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        with pytest.raises(CommandRefused) as err:
            eng.execute("solid.fillet", {"edges": [[0, 0, 0]], "radius": 1})
        assert err.value.command == "solid.fillet"
        assert eng.mutations == 0


def test_dead_engine_raises_engine_error(tools):
    eng = Engine(tools.solidcraft_cli)
    eng.start()
    eng._proc.kill()
    eng._proc.wait()
    with pytest.raises(EngineError):
        eng.new_design()
    with pytest.raises(EngineError, match="not running"):
        eng.new_design()
    eng.close()
    assert eng._proc is None


def test_start_failure_leaves_no_process():
    """A program that starts and exits instead of answering: `python mcp` finds no script `mcp`.

    It was `/usr/bin/true`, which Windows does not have, so there the test asked about a program that
    cannot start at all rather than one that is not an engine.
    """
    eng = Engine(Path(sys.executable), timeout=10)
    with pytest.raises(EngineError):
        eng.start()
    assert eng._proc is None


# Verbatim tool result SolidCraft 0.75.0 gave without `--structured`, captured from
# `solidcraft-cli mcp`: the advice now reads differently from 0.22.1's "Note: ... headless session",
# which is what broke every conversion on 0.70 (`'str' object has no attribute 'get'`). With
# `--structured` the reply comes as data beside the text, so no prose is ever parsed.
ADVISED = {
    "content": [
        {
            "type": "text",
            "text": '{\n  "bodies": [],\n  "name": "Untitled",\n  "undo": 3\n}'
            "This session stays headless to keep the work started here. The user cannot see it in the app.",
        }
    ],
    "structuredContent": {"result": {"bodies": [], "name": "Untitled", "undo": 3}},
}


def test_an_answer_is_read_from_its_structured_content_whatever_prose_the_text_carries():
    answer = _reply("inspect_design", ADVISED)
    assert answer == {"bodies": [], "name": "Untitled", "undo": 3}


def test_a_refusal_keeps_its_own_message():
    refusal = {
        "isError": True,
        "content": [{"type": "text", "text": "unknown command `nope.x`"}],
        "structuredContent": {"result": "unknown command `nope.x`"},
    }
    with pytest.raises(CommandRefused) as err:
        _reply("call_command", refusal)
    assert err.value.message == "unknown command `nope.x`"


def test_a_refused_batch_keeps_its_failure_readable():
    failed = {"failed": {"command": "solid.fillet", "error": "no edge", "index": 1}, "ok": False}
    with pytest.raises(CommandRefused) as err:
        _reply("batch", {"isError": True, "content": [], "structuredContent": {"result": failed}})
    assert json.loads(err.value.message) == failed


def test_an_answer_without_structured_content_is_an_engine_error():
    """An engine that does not take `--structured` is older than the floor; say so, never guess."""
    with pytest.raises(EngineError, match="structured"):
        _reply("measure", {"content": [{"type": "text", "text": "{}"}]})


def test_a_design_is_saved_and_opened_again(tools, tmp_path):
    saved = tmp_path / "box.solidcraft"
    with Engine(tools.solidcraft_cli, [tmp_path]) as eng:
        eng.new_design("box")
        eng.execute("solid.box", {"length": 20, "width": 30, "height": 10})
        eng.save(saved)
        eng.new_design()
        assert eng.body_names() == []
        eng.open(saved)
        assert eng.body_names() == ["Body1"]
        assert eng.timeline_ids() != []


def test_a_parameter_change_rebuilds_what_it_drives(tools):
    """What the exercise of the parameters (`verify.exercise_parameters`) relies on, on the engine it runs against.

    The check nudges one parameter, requires the geometry to move and reads `errors` off both
    answers. No design the suite can convert without a private sample exercises it, so the engine
    side is pinned here on a box whose height is the parameter.
    """
    with Engine(tools.solidcraft_cli) as eng:
        eng.new_design()
        eng.execute("parameters.add", {"name": "H", "expression": "10 mm"})
        eng.execute("solid.box", {"length": 20, "width": 30, "height": "H"})
        before = eng.measure()["total"]["volume_mm3"]
        nudged = eng.execute("parameters.change", {"name": "H", "expression": "(10 mm) * 1.01"})
        assert eng.measure()["total"]["volume_mm3"] == pytest.approx(before * 1.01)
        back = eng.execute("parameters.change", {"name": "H", "expression": "10 mm"})
        assert eng.measure()["total"]["volume_mm3"] == pytest.approx(before)
        assert not (nudged.get("errors") or back.get("errors"))
