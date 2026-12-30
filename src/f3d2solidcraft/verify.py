"""Measure the converted design against the original B-rep."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from f3d2solidcraft.engine import CommandRefused, Engine, EngineError
from f3d2solidcraft.fallback import same_body
from f3d2solidcraft.parametric import driving_names

# How far apart the surfaces of two bodies may lie, sampled both ways, and still be one shape whose
# faces are only split differently: the box tolerance bodies are paired with (`fallback.same_body`).
SHAPE_TOLERANCE = 0.01


@dataclass
class BodyMatch:
    original: str
    converted: str
    faces_equal: bool
    #: Where the face counts differ, the largest distance measured between the two surfaces, in mm
    #: (`measure_shapes`); None where it was not measured.
    deviation_mm: float | None = None

    @property
    def same_shape(self) -> bool:
        return self.faces_equal or (self.deviation_mm is not None and self.deviation_mm <= SHAPE_TOLERANCE)


@dataclass
class Exercise:
    """What became of the design when each of its parameters was changed (`exercise_parameters`)."""

    #: The parameters that move a body.
    moved: list[str] = field(default_factory=list)
    #: Those that a dimension or a feature follows, and that move nothing.
    still: list[str] = field(default_factory=list)
    #: Those nothing follows: listed in the design, and changing them can do nothing.
    idle: list[str] = field(default_factory=list)
    #: Those whose change is refused or breaks a feature, with what the engine says.
    failed: dict[str, str] = field(default_factory=dict)
    #: Those there was no time for.
    untried: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        """One line for the report. It never says proven: only a comparison with Fusion can."""
        if not self.moved and not self.still and not self.failed:
            return "NOT PROVEN: not exercised, so nothing says this design is parametric"
        tried = len(self.moved) + len(self.still) + len(self.failed)
        said = [f"not proven against Fusion: {len(self.moved)} of {tried} parameters move the design"]
        for count, what in (
            (len(self.still), "change nothing"),
            (len(self.failed), "break it"),
            (len(self.idle), "more are followed by nothing"),
            (len(self.untried), "not tried"),
        ):
            if count:
                said.append(f"{count} {what}")
        return ", ".join(said)


@dataclass
class Verification:
    matched: list[BodyMatch] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    #: Bodies the engine could not measure, on either side, left out of the pairing: nothing is
    #: claimed about them either way. Kept as two lists and not one count, because the asymmetry is
    #: the only thing a reader can still judge — the same body unmeasurable on both sides is the
    #: engine refusing one solid, while one side alone is a question this verification cannot answer
    #: (spec section 133).
    unmeasured_original: list[str] = field(default_factory=list)
    unmeasured_converted: list[str] = field(default_factory=list)
    #: Bodies that lost placements between the measurement above and the save, by name, with how
    #: many each lost. The conversion is measured before its last steps rearrange components, so
    #: `matched` describes the design *as measured*; this is what says whether the file written is
    #: still that design. A part placed N times whose bodies end up in a component placed once
    #: reads exactly the same to a measurement taken before, and the file holds N - 1 fewer copies.
    placements_lost: dict[str, int] = field(default_factory=dict)
    #: Mesh bodies of the conversion (a Fusion mesh base feature), left out of the pairing: a STEP
    #: export holds no mesh, so the original has nothing for them to match.
    meshes: list[str] = field(default_factory=list)
    #: What the saved file shows when it is opened again and the conversion did not: a feature that
    #: fails, a body gone or changed. The file is what the user gets, not the session it came from.
    reopen_errors: list[str] = field(default_factory=list)
    #: What each parameter of the design does when it is changed; None where that was not tried.
    exercise: Exercise | None = None
    #: The first parameter whose change breaks the design, and the feature it breaks (`record_exercise`).
    rebuild_error: str | None = None
    #: Why no comparison was made at all. Not the same as a comparison that found something
    #: wrong: here the original could not be read, so nothing is claimed about any body —
    #: every list above stays empty rather than calling the design's own bodies `extra`,
    #: which would say the original lacks them when that is exactly what is not known.
    unverified: str | None = None

    @property
    def ok(self) -> bool:
        """The saved design has the original's bodies. It says nothing of its parameters: `exercise` does.

        A parameter that breaks the design is not held against its shape, because it may break it in
        Fusion too (a wall as thick as the round it follows): only `parametric.check_parameters` tells.
        """
        return (
            self.unverified is None
            and not self.missing
            and not self.extra
            and not self.placements_lost
            and all(m.same_shape for m in self.matched)
            and not self.reopen_errors
        )

    def record_exercise(self, exercise: Exercise) -> None:
        self.exercise = exercise
        if exercise.failed:
            name, said = next(iter(exercise.failed.items()))
            more = f" (and {len(exercise.failed) - 1} more)" if len(exercise.failed) > 1 else ""
            self.rebuild_error = f"changing {name}: {said}{more}"


def original_bodies(engine: Engine, step: Path) -> list[dict]:
    """Open the original in the same session (no second engine process) and measure it."""
    engine.open(step)
    return engine.body_readings()


def _measurable(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """Split a reading into the bodies that can be compared and the names of those that cannot.

    The engine answers for a body it could not tessellate with an `error` and nothing else — no
    volume, no box, no face count — and `same_body` needs all three: measured on
    `corpus-09.f3z` under 0.40.0-rc.3, the body `3214j (2)` comes back as *"not supported
    yet: tessellation: face 3 (cylinder): edge 10: node 0: its pcurve is 0.46 mm off the edge"* on
    **both** sides, the original's reading and the conversion's, and `same_body` answered False
    between two readings of the same unmeasurable body. So the one body nobody could measure was
    reported as **1 `missing` and 1 `extra`** — the same name in both lists — and the file failed its
    verification for it (spec section 128 wondered about that 1 and 1; this is it, and it is not the
    split body of section 133).

    A body nobody could measure is not evidence of a mismatch. It is left out and said out loud,
    which is what this project already does for a body the engine cannot measure mid conversion.
    """
    whole = [b for b in rows if b.get("faces") is not None]
    return whole, [b["name"] for b in rows if b.get("faces") is None]


def check_reopened(engine: Engine, saved: Path, converted: list[dict]) -> list[str]:
    """Open the saved design again and say what is not as it was saved; empty when all is.

    It replaces the design in the session, so it is the last thing asked of the engine.
    """
    try:
        engine.open(saved)
    except CommandRefused as exc:
        return [f"the saved file does not open: {exc.message}"]
    said = [f"{name} fails: {error}" for name, error in engine.timeline_errors().values()]
    before, _ = _measurable(converted)
    after, _ = _measurable(engine.body_readings())
    for body in before:
        match = next((b for b in after if b["name"] == body["name"] and same_body(body, b)), None)
        if match is None:
            said.append(f"the body {body['name']!r} is not the one that was saved")
        else:
            after.remove(match)
    return said


def measure_shapes(engine: Engine, step: Path, original: list[dict], converted: list[dict]) -> dict:
    """The distance between the surfaces of each matched pair whose face counts differ, by the pair's names.

    Two kernels can split one shape into faces differently: a corner blend is one face in Fusion and
    two in SolidCraft. The volume, box and centre of mass do not prove the shape, so it is measured:
    `inspect.compare` samples each surface against the other, and the larger maximum is kept. It works
    on the design open in the session, the original inserted beside it, so it comes after everything
    that is saved. A pair it cannot measure is left out, and stays unequal.
    """
    unequal = [m for m in compare(original, converted).matched if not m.faces_equal]
    if not unequal:
        return {}
    present = set(engine.body_names())
    try:
        engine.execute("file.insert_step", {"path": str(step), "name": "original", "link": False})
    except CommandRefused:
        return {}
    by_name = {b["name"]: b for b in original}
    inserted = engine.body_readings([n for n in engine.body_names() if n not in present])
    out = {}
    for pair in unequal:
        same = [b["name"] for b in inserted if same_body(by_name[pair.original], b)]
        if not same or pair.converted not in present:
            continue
        asked = {"a": pair.converted, "b": same[0], "tolerance": SHAPE_TOLERANCE, "measure_regions": False}
        try:
            deviation = engine.query("inspect.compare", asked)["deviation"]["max_mm"]
        except CommandRefused:
            continue
        out[pair.original, pair.converted] = float(deviation)
    return out


def settle_by_shape(v: Verification, deviations: dict) -> list[str]:
    """Keep what `measure_shapes` measured on each pair it is about, and say which it settles."""
    said = []
    for match in v.matched:
        deviation = deviations.get((match.original, match.converted))
        if match.faces_equal or deviation is None:
            continue
        match.deviation_mm = deviation
        said.append(
            f"{match.converted} has another number of faces than the original; their surfaces lie within "
            f"{deviation:.4f} mm of each other, "
            + (
                f"so it is the same shape to the {SHAPE_TOLERANCE} mm asked"
                if match.same_shape
                else f"over the {SHAPE_TOLERANCE} mm asked"
            )
        )
    return said


def compare(original: list[dict], converted: list[dict]) -> Verification:
    """Pair every body of the original with one of the conversion's.

    Nothing is held back for being hidden in Fusion. `cadmpeg convert` exports **every** body:
    measured, `corpus-02` has 2 bodies with 1 hidden and its STEP holds 2, `Caja parametrica v2`
    has 10 with 7 hidden and its STEP holds 10. This used to drop the converted counterpart of a
    hidden body from the pool while its original stayed in the list, which left that original
    unmatched and reported `missing`. It stayed harmless only while no native body survived.

    A body the engine could not measure is left out of the pairing on both sides rather than
    reported as a mismatch — `_measurable` has the measurement that says why.
    """
    v = Verification()
    measurable, v.unmeasured_original = _measurable(original)
    pool, v.unmeasured_converted = _measurable(converted)
    for o in measurable:
        # faces=False: a body that matches in volume/bbox but not in face count is a match with
        # faces_equal=False, not a missing+extra pair.
        match = next((c for c in pool if same_body(o, c, faces=False)), None)
        if match is None:
            v.missing.append(o["name"])
            continue
        pool.remove(match)
        v.matched.append(BodyMatch(o["name"], match["name"], o["faces"] == match["faces"]))
    v.meshes = [c["name"] for c in pool if c.get("measured_by") == "mesh"]
    v.extra = [c["name"] for c in pool if c.get("measured_by") != "mesh"]
    return v


# How far a body's box in cadmpeg's STEP may be from Fusion's, in mm, and still be that body.
_SAME_BOX = 0.1


def settle_by_fusion(
    v: Verification, original: list[dict], converted: list[dict], measured: list[dict]
) -> list[str]:
    """Match what the STEP leaves apart by Fusion's own measure of each body, and say so.

    The reference is cadmpeg's STEP of the file, and its reading is only as good as its edges: on a
    private design they lie up to 0.04 mm off the faces of a loft, which moves the volume read by
    0.1 %. Fusion's own measure of the body (`scripts/fusion_definitions.py`) is what that stands for.
    So a converted body with no match is taken for an original one with none when both have the box of
    one body Fusion measured and the converted one its volume and centre of mass as well, to the same
    tolerances. Nothing the STEP already matches is asked again.
    """
    ours = {b["name"]: b for b in original}
    built = {b["name"]: b for b in converted}
    said = []
    for body in measured:
        if not body.get("volume") or not body.get("centre") or not body.get("box"):
            continue
        low, high = body["box"]
        truth = {
            "volume_mm3": body["volume"],
            "center_of_mass": body["centre"],
            "bbox": {"min": low, "max": high},
            "faces": body.get("faces"),
        }
        stands = [n for n in v.extra if same_body(truth, built[n], faces=False)]
        missing = [n for n in v.missing if _boxed(ours[n]["bbox"], low + high)]
        if len(stands) != 1 or len(missing) != 1:
            continue
        v.extra.remove(stands[0])
        v.missing.remove(missing[0])
        v.matched.append(BodyMatch(missing[0], stands[0], body.get("faces") == built[stands[0]]["faces"]))
        said.append(
            f"{stands[0]} is verified by Fusion's own measure of '{body.get('name')}', "
            f"{body['volume']:.3f} mm3: cadmpeg's STEP of it reads {ours[missing[0]]['volume_mm3']:.3f}"
        )
    return said


def _boxed(box: dict, corners: list[float]) -> bool:
    return all(abs(a - b) <= _SAME_BOX for a, b in zip(box["min"] + box["max"], corners))


# What the exercise adds to a parameter: a hundredth, or this much (mm, degrees) to one at zero.
_NUDGE = 0.01
_NUDGE_FROM_ZERO = 0.1
FULL_TURN = 360.0
# How long the exercise may take. What it did not get to is said, and leaves the design unproven.
EXERCISE_SECONDS = 30.0


def _nudged(parameter: dict) -> str:
    """The expression that moves this parameter a little; one more for a count."""
    value = float(parameter["value"])
    if not parameter.get("unit") and value == round(value):
        return repr(value + 1)
    if parameter.get("unit") == "deg" and abs(value) * (1 + _NUDGE) > FULL_TURN:
        return f"({parameter['expression']}) * {1 - _NUDGE}"
    return (
        f"({parameter['expression']}) * {1 + _NUDGE}" if value else f"{_NUDGE_FROM_ZERO} {parameter['unit']}"
    )


def _geometry(engine: Engine) -> dict[str, list[float]]:
    return {
        b["name"]: [
            b.get("volume_mm3") or 0.0,
            *b["bbox"]["min"],
            *b["bbox"]["max"],
            *(b.get("center_of_mass") or ()),
        ]
        for b in engine.body_readings()
        if b.get("bbox")
    }


def _changed(before: dict[str, list[float]], after: dict[str, list[float]], tol: float = 1e-6) -> bool:
    if before.keys() != after.keys():
        return True
    return any(abs(x - y) > tol for name in before for x, y in zip(before[name], after[name]))


def exercise_parameters(engine: Engine, seconds: float = EXERCISE_SECONDS) -> Exercise:
    """Change every parameter of the design, one at a time, and say what each one does.

    The user's parameters and the plain numbers of the features alike: both are what whoever opens the
    design changes. One that only restates others is not changed, as they are. Each change is undone,
    and the bodies are read again to see that it was.
    """
    out = Exercise()
    listed = engine.query("parameters.list", {"filter": "all"})["parameters"]
    drives = driving_names(listed)
    before = _geometry(engine)
    already = set(engine.timeline_errors())
    end = time.monotonic() + seconds
    for parameter in listed:
        name = parameter["name"]
        if name not in drives:
            out.idle.append(name)
            continue
        if parameter.get("uses") or parameter.get("read_only") or parameter.get("value") is None:
            continue
        if time.monotonic() > end:
            out.untried.append(name)
            continue
        try:
            engine.execute("parameters.change", {"name": name, "expression": _nudged(parameter)})
        except CommandRefused as exc:
            out.failed[name] = exc.message
            continue
        broken = [said for i, said in engine.timeline_errors().items() if i not in already]
        if broken:
            out.failed[name] = "; ".join(f"{feature}: {error}" for feature, error in broken)
        elif _changed(before, _geometry(engine)):
            out.moved.append(name)
        else:
            out.still.append(name)
        engine.undo()  # not by depth: the stack stops counting at 200 steps
        if set(engine.timeline_errors()) != already or _changed(before, _geometry(engine)):
            raise EngineError(f"the design did not come back after changing {name}")
    return out
