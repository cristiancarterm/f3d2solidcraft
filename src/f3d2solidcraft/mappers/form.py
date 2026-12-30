"""Form: a Fusion T-spline cage rebuilt as a live SolidCraft Form and measured against the file's body."""

from __future__ import annotations

import math
from dataclasses import dataclass

from f3d2solidcraft.engine import CommandRefused, Engine, repick_lost
from f3d2solidcraft.mappers import Context, Unsupported, definition, register
from f3d2solidcraft.mappers.components import placed_point
from f3d2solidcraft.mappers.outputs import name_outputs
from f3d2solidcraft.model import Feature, Vec3

# How far the Form's surface may lie from the body the file holds after the feature, sampled both ways
# by `inspect.compare`: the tolerance bodies are paired with (`fallback.same_body`), and the one the
# Form is fitted with when it is finished. In millimetres.
FORM_TOLERANCE = 0.01
# Cage points this close are one point: Fusion closes a cage on a pole with a ring of equal points.
SAME_POINT = 1e-6
# Around a pole the two programs smooth a cage differently, so the faces near it are given this many
# more control points each way, one attempt after the other, until the surface fits.
POLE_REFINEMENTS = (2, 4)
# How many rings of faces around a pole are refined, and how many of its base points may move.
REFINED_RINGS, MOVED_RINGS = 3, 1
# `form.prototype.pull` moves at most 256 points at once and refuses a solve past its work budget, so
# larger sets go in overlapping batches, in as many rounds as it takes the moves to die out.
PULL_BATCH, PULL_STEP, PULL_ROUNDS = 128, 67, 80
#: A round whose largest move is under this, in millimetres, changes nothing more.
PULL_SETTLED = 1e-3
#: The size of the one-face cage a Form starts from, before its points are put where they belong.
_SEED = [10.0, 10.0, 1.0]


@dataclass(frozen=True)
class Cage:
    """A cage of four-sided faces and, among its points, the poles where a ring of them was one point."""

    points: tuple[Vec3, ...]
    faces: tuple[tuple[int, ...], ...]
    poles: tuple[int, ...]


def quad_cage(points: tuple[Vec3, ...], faces: tuple[tuple[int, ...], ...]) -> Cage:
    """The cage with equal points made one, and the triangles that leaves at a pole paired into quads.

    A ring of equal points is a point of the surface, but a Form refuses faces with no area. Made
    one, each face of the ring has three sides, and only a cage of four-sided faces can be refined;
    two neighbours without the edge between them are one four-sided face on the same points.
    """
    kept: list[Vec3] = []
    index: list[int] = []
    for p in points:
        at = next((i for i, q in enumerate(kept) if math.dist(p, q) <= SAME_POINT), None)
        if at is None:
            at = len(kept)
            kept.append(p)
        index.append(at)
    counts = [index.count(i) for i in range(len(kept))]
    quads: list[tuple[int, ...]] = []
    fans: dict[int, dict[int, int]] = {}
    for face in faces:
        ring = [index[i] for i in face]
        ring = [p for i, p in enumerate(ring) if p != ring[i - 1]]
        if len(ring) == 4 and len(set(ring)) == 4:
            quads.append(tuple(ring))
            continue
        pole = next((p for p in ring if counts[p] > 1), None)
        if len(ring) != 3 or pole is None:
            raise Unsupported("a face of this Form's cage closes on itself otherwise than at a pole")
        at = ring.index(pole)
        fans.setdefault(pole, {})[ring[at - 2]] = ring[at - 1]
    for pole, fan in fans.items():
        ring = [next(iter(fan))]
        while fan.get(ring[-1]) is not None and fan[ring[-1]] != ring[0]:
            ring.append(fan[ring[-1]])
        if len(ring) != len(fan) or fan.get(ring[-1]) != ring[0] or len(ring) % 2:
            raise Unsupported(
                f"{len(fan)} faces of this Form's cage meet at one point, and an even closed ring is read"
            )
        ring.append(ring[0])
        quads += [(pole, ring[i], ring[i + 1], ring[i + 2]) for i in range(0, len(ring) - 1, 2)]
    return Cage(tuple(kept), tuple(quads), tuple(fans))


class _Editor:
    """The Form being edited, with its points found by where they are: every edit renumbers them."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def state(self) -> dict:
        return self.engine.query("form.prototype.inspect")

    def run(self, command: str, params: dict) -> dict:
        return self.engine.query(f"form.prototype.{command}", params)

    def at(self, point: Vec3) -> int:
        points = self.state()["points"]
        nearest = min(range(len(points)), key=lambda i: math.dist(points[i], point))
        if math.dist(points[nearest], point) > SAME_POINT:
            raise Unsupported("a point of this Form's cage is not where it was put")
        return nearest

    def put(self, moves: dict[int, Vec3]) -> None:
        self.run("set_vertices", {"vertices": list(moves), "positions": [list(p) for p in moves.values()]})


def _build(form: _Editor, cage: Cage) -> None:
    """Draw the cage face by face: each new one grown from an edge already there, or closed on its points."""
    seed, *left = cage.faces
    form.run("create", {"primitive": "face", "dimensions": _SEED, "segments": [1, 1, 1], "result": "surface"})
    corners = form.state()["faces"][0]
    form.put({corner: cage.points[p] for corner, p in zip(corners, seed)})
    placed = set(seed)
    edges = {frozenset((seed[i - 1], seed[i])) for i in range(4)}
    while left:
        # A face whose points all stand comes first: it only closes, and grows nothing to join after.
        ready = [f for f in left if any(frozenset((f[i - 1], f[i])) in edges for i in range(4))]
        if not ready:
            raise Unsupported("this Form's cage is in several pieces, and one is read")
        face = max(ready, key=lambda f: sum(p in placed for p in f))
        left.remove(face)
        if placed.issuperset(face):
            form.run("topology", {"tool": "add_face", "vertices": [form.at(cage.points[p]) for p in face]})
        else:
            _grow(form, cage, face, placed, edges)
        placed.update(face)
        edges |= {frozenset((face[i - 1], face[i])) for i in range(4)}


def _grow(form: _Editor, cage: Cage, face: tuple[int, ...], placed: set[int], edges: set[frozenset]) -> None:
    """One face from an edge the cage has: its two far points are new, and join one that stands already."""
    i = next(i for i in range(4) if frozenset((face[i - 1], face[i])) in edges)
    a, b, c, d = (face[(i - 1 + k) % 4] for k in range(4))
    near = [form.at(cage.points[a]), form.at(cage.points[b])]
    before = form.state()["points"]
    away = [q + s for q, s in zip(cage.points[c], _SEED)]
    step = [q - p for p, q in zip(cage.points[b], away)]
    form.run("topology", {"tool": "extrude_edges", "edges": [near], "displacement": step})
    grown = form.state()
    first, second = form.at(cage.points[a]), form.at(cage.points[b])
    ring = next(
        f for f in grown["faces"] if first in f and second in f and any(_new(grown, before, p) for p in f)
    )
    beside = {p: ring[ring.index(p) - 1] for p in ring}
    after = {p: ring[(ring.index(p) + 1) % 4] for p in ring}
    far_c = after[second] if beside[second] == first else beside[second]
    far_d = beside[first] if after[first] == second else after[first]
    form.put({far_c: cage.points[c], far_d: cage.points[d]})
    for new, p in ((far_c, c), (far_d, d)):
        if p in placed:
            points = form.state()["points"]
            twins = [k for k, q in enumerate(points) if math.dist(q, cage.points[p]) <= SAME_POINT]
            if new not in twins or len(twins) < 2:
                raise Unsupported("a face of this Form's cage did not meet the one beside it")
            form.run("topology", {"tool": "weld", "vertices": twins})


def _new(grown: dict, before: list, point: int) -> bool:
    return all(math.dist(grown["points"][point], q) > SAME_POINT for q in before)


def _rings(faces: list, start: set[int], count: int) -> set[int]:
    """The points within `count` rings of faces of these."""
    for _ in range(count):
        start = {p for f in faces if start & set(f) for p in f}
    return start


def _fit_poles(form: _Editor, cage: Cage, reference: str, refinement: int) -> int:
    """Pull the surface near each pole onto the file's body, with more control points there; how many moved."""
    state = form.state()
    base = len(state["points"])
    poles = {form.at(cage.points[p]) for p in cage.poles}
    first = _rings(state["faces"], poles, 1)
    pull = {"body": reference, "points": "surface", "clearance": False}
    form.run("pull", {**pull, "vertices": sorted(first)})
    near = _rings(state["faces"], first, REFINED_RINGS)
    refined = [i for i, f in enumerate(state["faces"]) if near.issuperset(f)]
    form.run("refine", {"faces": refined, "counts": [refinement, refinement]})
    # A refined cage lists points no face uses: they are its own bookkeeping, and cannot be moved.
    used = {p for f in form.state()["faces"] for p in f}
    movable = _rings(state["faces"], first, MOVED_RINGS)
    moved = sorted(p for p in used if p >= base or p in movable)
    calm = 0
    for k in range(PULL_ROUNDS):
        batch = (
            moved if len(moved) <= PULL_BATCH else (moved * 2)[(k * PULL_STEP) % len(moved) :][:PULL_BATCH]
        )
        out = form.run("pull", {**pull, "vertices": batch})
        calm = calm + len(batch) if out["pull"]["largest_move"] < PULL_SETTLED else 0
        if calm >= 2 * len(moved):
            break  # every point twice over, with none that moved
    return len(moved)


def _finish(form: _Editor, name: str, reference: str) -> tuple[dict, float]:
    """Finish the Form into a body, and how far that body lies from the file's."""
    out = form.engine.execute("form.prototype.commit", {"name": name, "tolerance": FORM_TOLERANCE})
    (body,) = out.get("created_bodies") or [None]
    asked = {"a": body, "b": reference, "tolerance": FORM_TOLERANCE, "measure_regions": False}
    return out, float(form.engine.query("inspect.compare", asked)["deviation"]["max_mm"])


@register("Form")
@definition("form")
def map_form(feature: Feature, ctx: Context) -> tuple[str, list[str]] | list[str]:
    """Rebuild a Form from its cage in SolidCraft's Form editor, and measure the body it makes.

    The cage is Fusion's own: its control points and faces, as cadmpeg reads them off the file. Away
    from a pole both programs smooth it into the same surface. At a pole they do not, so there the
    surface is pulled onto the body the file holds after the feature, with more control points; that
    body is only a reference, taken out of the design again. Whatever was done, the body is measured
    against it, and one farther than `FORM_TOLERANCE` is refused with the distance.
    """
    if feature.form is None:
        raise Unsupported(f"cadmpeg decoded this Form as {feature.definition_kind!r}")
    if feature.form.unread:
        raise Unsupported(f"this Form's cage holds what a SolidCraft Form does not: {feature.form.unread}")
    if len(feature.outputs) != 1 or len(feature.frozen) != 1 or feature.frozen[0].step is None:
        raise Unsupported("the file does not give one body after this Form to check it against")
    engine = ctx.engine
    cage = quad_cage(tuple(placed_point(ctx, p) for p in feature.form.points), feature.form.faces)
    inserted = engine.execute(
        "file.insert_step", {"path": str(feature.frozen[0].step), "name": "form reference", "link": False}
    )
    names = list(inserted.get("created_bodies") or [])
    if len(names) != 1:
        raise Unsupported(f"the file's body after this Form came in as {len(names)} bodies")
    form = _Editor(engine)
    distances = []
    for refinement in POLE_REFINEMENTS if cage.poles else (1,):
        try:
            _build(form, cage)
            moved = _fit_poles(form, cage, names[0], refinement) if cage.poles else 0
            out, distance = _finish(form, feature.name, names[0])
        except (CommandRefused, Unsupported):
            form.run("close", {})  # an open Form would refuse every command after this one
            raise
        distances.append(distance)
        if distance <= FORM_TOLERANCE:
            break
        engine.execute("timeline.delete", {"features": [out["feature"]]})
    else:
        raise Unsupported(
            f"the Form its cage makes lies {min(distances):.4f} mm from the body the file has, over the "
            f"{FORM_TOLERANCE} mm asked"
        )
    engine.execute("component.delete", {"component": inserted["component"]})
    repick_lost(engine)
    said = (
        f"rebuilt from its cage of {len(feature.form.points)} control points and "
        f"{len(feature.form.faces)} faces; its surface lies within {distance:.4f} mm of the body the file "
        f"has after it, {FORM_TOLERANCE} mm asked"
    )
    warnings = [said]
    name_outputs(feature, ctx, out, warnings)
    if not cage.poles:
        return warnings
    warnings.append(
        f"near its {len(cage.poles)} pole(s) SolidCraft smooths the cage otherwise than Fusion, so {moved} "
        "control points there were added or moved to fit that body; the others are Fusion's own"
    )
    return "inferred", warnings
