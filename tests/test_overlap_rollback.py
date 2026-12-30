"""An extrude the overlap guard turns back is deleted even past the engine's undo cap."""

from f3d2solidcraft.mappers import Context, extrude
from f3d2solidcraft.model import Design, Extrude, Feature


class _Engine:
    """An engine whose undo stack is capped: undo moves nothing, the timeline keeps what was built."""

    def __init__(self):
        self.timeline, self.deleted = [1, 2], []

    def undo_depth(self):
        return 200

    def undo(self):
        pass

    def timeline_ids(self):
        return list(self.timeline)

    def execute(self, command, params):
        if command == "timeline.delete":
            self.deleted += params["features"]
            self.timeline = [f for f in self.timeline if f not in params["features"]]
        return {}


def test_the_first_extrude_is_gone_before_the_measured_regions_are_built(monkeypatch):
    engine = _Engine()
    built = []

    def checked(ctx, feature, params, extent, operation, overlap=True):
        engine.timeline.append(10 + len(built))
        built.append(list(params["profiles"]))
        return {"created_bodies": [f"Body{len(built)}"]}, ("overlaps Body1" if len(built) == 1 else None)

    monkeypatch.setattr(extrude, "_extrude_checked", checked)
    monkeypatch.setattr(extrude, "_measured", lambda *a: ([1], 2, []))
    monkeypatch.setattr(extrude, "engine_profiles", lambda ctx, sketch: [{"index": 0}])
    feature = Feature(
        ordinal=5,
        name="Extrude1",
        tag="Extrude",
        definition_kind="extrude",
        suppressed=False,
        outputs=("b2",),
        extrude=Extrude(
            profile_kind="sketch",
            sketch="s",
            profiles=(),
            op="new_body",
            reversed=False,
            extent_kind="one_sided",
            length_mm=3.0,
            termination="blind",
            origin_kind="profile_plane",
        ),
    )
    design = Design(source="", parameters=[], sketches={}, features=[feature], bodies=[])
    ctx = Context(engine, design, {}, {"s": "Sketch1"}, {}, {}, {}, oracle=object())
    status, _warnings = extrude.map_extrude(feature, ctx)
    assert status == "inferred"
    # the extrude the guard turned back was deleted by id, and only the measured one is left
    assert engine.deleted == [10] and engine.timeline == [1, 2, 11]
