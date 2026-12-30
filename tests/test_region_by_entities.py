"""A region the file names by its own boundary entities is picked by them, ahead of any area."""

from types import SimpleNamespace

from f3d2solidcraft.mappers.extrude import _by_entities
from f3d2solidcraft.model import BoundaryUse, RegionPick

# Three regions of one sketch: a hexagon and two slivers that share its edge l6.
PROFILES = [
    {"curves": ["l1", "l2", "l3", "l4", "l5", "l6"], "holes": []},
    {"curves": ["a1", "l7", "l8", "l6"], "holes": []},
    {"curves": ["a2", "l9", "l10", "l6"], "holes": []},
]
CTX = SimpleNamespace(
    curve_ids={f"e{i}": (f"l{i}",) for i in range(1, 11)} | {"f1": ("a1",)},
    design=SimpleNamespace(sketches={}),
)


def _pick(*entities, holes=(), fragment=None) -> RegionPick:
    ring = tuple(BoundaryUse(e, fragment_index=fragment) for e in entities)
    return RegionPick(sketch="s", outer=ring, holes=tuple(tuple(BoundaryUse(e) for e in h) for h in holes))


def _extrude(*picks):
    return SimpleNamespace(region_picks=picks, sketch="s")


def test_the_region_whose_curves_are_the_named_entities_is_picked_by_them():
    hexagon = _pick("e1", "e2", "e3", "e4", "e5", "e6")
    assert _by_entities(CTX, _extrude(hexagon), PROFILES) == [0]


def test_a_ring_and_the_region_inside_it_are_both_picked():
    """Read on a private design: a ring and its core, which the file's chord polygons put 3% off the
    engine's areas, so the area check refused them and the measurement kept only one."""
    profiles = [
        {"curves": ["l1", "l2", "l3", "l4"], "holes": [["l6", "l7", "l8", "a1"]]},
        {"curves": ["l6", "l7", "l8", "a1"], "holes": []},
    ]
    ring = _pick("e1", "e2", "e3", "e4", holes=[("e6", "e7", "e8", "f1")])
    core = _pick("e6", "e7", "e8", "f1")
    assert _by_entities(CTX, _extrude(ring, core), profiles) == [0, 1]


def test_a_region_named_by_fragments_unknown_entities_or_not_at_all_is_not_picked():
    assert _by_entities(CTX, _extrude(), PROFILES) is None
    fragments = _pick("e1", "e2", "e3", "e4", "e5", "e6", fragment=0)
    assert _by_entities(CTX, _extrude(fragments), PROFILES) is None
    assert _by_entities(CTX, _extrude(_pick("e1", "e2", "e3")), PROFILES) is None


def test_a_ring_another_curve_splits_is_the_regions_inside_it():
    """Read on a private design: a rounded square pocket whose bottom side a rectangle drawn later
    crosses, so the engine splits the ring in two. The state after the cut has the whole pocket's
    faces (19, from 10), and the measurement had taken the 6 x 2 sliver alone."""
    from f3d2solidcraft.model import Sketch, SketchEntity

    def line(name, a, b):
        return SketchEntity(
            name, "line", False, {"kind": "line", "start": dict(zip("uv", a)), "end": dict(zip("uv", b))}
        )

    corners = [(0, 0), (10, 0), (10, 10), (0, 10)]
    square = tuple(line(f"e{i + 1}", corners[i], corners[(i + 1) % 4]) for i in range(4))
    # A rectangle from y -3 to y 2 across the bottom side: its top, its sides, and its bottom,
    # the last wholly outside the square.
    rectangle = (
        line("e9", (2, 2), (8, 2)),
        line("e10", (2, -3), (2, 2)),
        line("e11", (2, -3), (8, -3)),
        line("e12", (8, -3), (8, 2)),
    )
    sketch = Sketch(id="s", frame=None, entities=square + rectangle, profiles=(), constraints=())
    curve_ids = {f"e{i}": (f"l{i}",) for i in range(1, 13)}
    ctx = SimpleNamespace(curve_ids=curve_ids, design=SimpleNamespace(sketches={"s": sketch}))
    above = {
        "curves": ["l1", "l2", "l3", "l4", "l9", "l10", "l12"],
        "area_mm2": 88.0,
        "centroid_sketch": [5.0, 6.0],
    }
    sliver = {"curves": ["l1", "l9", "l10", "l12"], "area_mm2": 12.0, "centroid_sketch": [5.0, 1.0]}
    below = {"curves": ["l1", "l10", "l11", "l12"], "area_mm2": 18.0, "centroid_sketch": [5.0, -1.5]}
    ring = SimpleNamespace(region_picks=(_pick("e1", "e2", "e3", "e4"),), sketch="s")
    assert _by_entities(ctx, ring, [above, sliver, below]) == [0, 1]
    # Pieces that do not make up the ring's area are not taken for it.
    assert _by_entities(ctx, ring, [above, below]) is None


def test_a_circle_drawn_right_over_another_is_one_boundary():
    """Read on a private design: a circle projected onto one the sketch has. The file names the ring
    after one of the two, its core after the other, and the engine does as it likes."""
    from f3d2solidcraft.model import Sketch, SketchEntity

    def circle(name, radius, u=0.0):
        geometry = {"kind": "circle", "center": {"u": u, "v": 0.0}, "radius": radius}
        return SketchEntity(name, "circle", False, geometry)

    def picked(over, profiles):
        entities = (circle("e1", 9.0), circle("e2", 4.0), over)
        sketch = Sketch(id="s", frame=None, entities=entities, profiles=(), constraints=())
        ctx = SimpleNamespace(curve_ids=CTX.curve_ids, design=SimpleNamespace(sketches={"s": sketch}))
        return _by_entities(ctx, _extrude(_pick("e1", holes=[("e3",)]), _pick("e2")), profiles)

    after_first = [{"curves": ["l1"], "holes": [["l2"]]}, {"curves": ["l2"], "holes": []}]
    mixed = [{"curves": ["l1"], "holes": [["l3"]]}, {"curves": ["l3"], "holes": []}]
    assert picked(circle("e3", 4.0), after_first) == [0, 1]
    assert picked(circle("e3", 4.0), mixed) == [0, 1]
    # A circle beside it or of another size is a curve of its own.
    assert picked(circle("e3", 4.0, 0.01), after_first) is None
    assert picked(circle("e3", 4.01), after_first) is None
