"""Whether a converted design answers to each of its parameters as the Fusion design does.

The reference is what `scripts/fusion_parameters.py` recorded in Fusion: each parameter changed alone,
and the bodies that gave. Here the same change is made in the converted design, and the two answers
are compared. A design whose bodies match says nothing of this: its sizes may be plain numbers, or
parameters nothing follows.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from f3d2solidcraft.engine import CommandRefused, Engine, EngineError
from f3d2solidcraft.fallback import same_body
from f3d2solidcraft.mappers.params import embedded, solidcraft_name

# What each change turned out to be, the strings of the report.
SAME = "same"
# The volume, the box and the centre of mass answer alike and the shape is split into other faces, as
# two kernels can split one shape: told apart, because nothing here measures the surfaces themselves.
SAME_SPLIT = "same_with_other_faces"
DIFFERENT = "different"
NO_EFFECT = "no_effect_in_solidcraft"
BUILD_ERROR = "rebuild_error"
FAILS_IN_BOTH = "fails_in_both"
FAILS_IN_FUSION = "fails_in_fusion_only"
# Fusion makes the change and marks a feature that lost what it stood on, and this side answers
# otherwise: what Fusion shows is then its last guess, not the design, and nothing to be held to.
MARKED = "marked_in_fusion"
INERT = "no_effect_in_either"
# The same matter elsewhere, from a dimension of a sketch that is not held in Fusion either: what moves
# is then each solver's choice.
LOOSE = "placed_otherwise_in_a_free_sketch"
ABSENT = "missing"
NOT_CHANGED = "driven_in_fusion"

# How a parameter of Fusion's is found in the converted design.
AS_PARAMETER = "parameter"  # by its own name, and a dimension or a feature follows it
AS_FORMULA = "formula"  # its expression is written where it is used, over parameters that exist
AS_NUMBER = "number"  # the right value in the right feature, tied to nothing
IDLE = "idle"  # by its own name, and nothing follows it
MISSING = "missing"

# SolidCraft's label of a feature's input, for each role Fusion gives a model parameter.
_LABELS = {
    "AlongDistance": ("Distance", "Offset", "Angle", "Height"),
    "AgainstDistance": ("Distance 2",),
    "Side1Offset": ("Start offset", "Distance", "Offset"),
    "ProfileOffset": ("Start offset",),
    "Side2Offset": ("Distance 2", "Start offset"),
    "TaperAngle": ("Taper", "Taper angle", "Angle"),
    "Side2TaperAngle": ("Taper 2", "Taper angle 2"),
    "Radius": ("Radius",),
    "ChordLen": ("Radius",),
    "Distance": ("Distance",),
    "innerThickness": ("Thickness",),
    "outerThickness": ("Thickness",),
    "AlongAngle": ("Angle",),
    "RotateAngle": ("Angle",),
    "Angle": ("Angle",),
    "TotalAngle": ("Total angle",),
    "countU": ("Quantity",),
}

# How far two answers to one change may lie apart. Each is a change from its own side's start, so what
# the two bodies differ by at the start is not counted twice.
# The floor, a share of the body's volume, is the noise of two kernels measuring one solid: the changes
# that agree do so within 5e-7 of it (measured on 231 parameters of 12 designs, 0.77.0 against Fusion).
VOLUME_FLOOR = 1e-6
# What comes on top is a share of the change itself, the one `same_body` allows a whole body: 197 of
# those 231 are within 1e-4 of Fusion's change.
VOLUME_SHARE = 1e-3
# In mm, on the box and the centre of mass, as `same_body`.
LENGTH = 0.01


@dataclass(frozen=True)
class Counterpart:
    """What to change in the converted design for one parameter of Fusion's."""

    presence: str
    name: str | None = None
    negated: bool = False
    #: Where its formula is one term of a longer expression, that term as it is written there.
    term: str = ""
    #: The other places of one parameter that is written in several (an offset, once per curve).
    also: tuple[str, ...] = ()


@dataclass
class Outcome:
    parameter: str
    presence: str
    result: str
    detail: str = ""
    role: str | None = None
    owner: str | None = None
    owner_type: str | None = None
    #: How far the change of volume is from Fusion's, as a share of it: the most of any body it changes.
    volume_gap: float | None = None


@dataclass
class ParameterCheck:
    design: str
    outcomes: list[Outcome] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)
    sketches: list[dict] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return dict(Counter(o.result for o in self.outcomes))

    def presences(self) -> dict[str, int]:
        return dict(Counter(o.presence for o in self.outcomes))

    @property
    def proven(self) -> bool:
        """Every parameter that moves the Fusion design moves this one the same way."""
        wrong = {DIFFERENT, LOOSE, NO_EFFECT, BUILD_ERROR, ABSENT}
        counted = [o for o in self.outcomes if o.result in (SAME, SAME_SPLIT)]
        return bool(counted) and not self.unmatched and not any(o.result in wrong for o in self.outcomes)


def _plain(expression: str) -> str:
    return re.sub(r"[\s()]", "", expression)


def driving_names(listed: list[dict]) -> set[str]:
    """The parameters a dimension or a feature follows, directly or through another parameter."""
    by_name = {p["name"]: p for p in listed}
    drives = {
        p["name"]
        for p in listed
        # A sketch pattern's count has no parameter of its own in the list: the engine names the feature.
        if p.get("source") != "user" or any(u.startswith("Feature:") for u in p.get("used_by") or [])
    }
    pending = list(drives)
    while pending:
        for used in by_name.get(pending.pop(), {}).get("uses") or []:
            if used not in drives:
                drives.add(used)
                pending.append(used)
    return drives


def counterparts(
    parameters: list[dict], listed: list[dict], placed: dict[str, list[str]] | None = None
) -> dict[str, Counterpart]:
    """Each Fusion parameter's counterpart in what `parameters.list` gives of the converted design.

    `placed` is what the conversion's report says of the sketches: the engine's dimensions each parameter
    drives. Without it, dimensions of one formula are told apart by their order alone.

    A plain number is looked for under a label that can hold that role, at the value or its opposite, in
    the feature of the same name where there is one, and is taken only where a single one fits.
    """
    user = {p["name"] for p in listed if p.get("source") == "user"}
    inputs = [p for p in listed if p.get("source") != "user"]
    drives = driving_names(listed)
    names = {p["name"]: solidcraft_name(p["name"]) for p in parameters}
    word = re.compile(r"\b[A-Za-z_]\w*\b")
    taken: set[str] = set()
    out: dict[str, Counterpart] = {}

    def written(expression: str) -> str:
        """The expression as the converter writes it, its own parameters inlined in turn."""
        by_name = {p["name"]: p for p in parameters}

        def put(match: re.Match, depth: int) -> str:
            name = match.group(0)
            if name not in by_name or names[name] in user or depth > 20:
                return names.get(name, name)
            inner = by_name[name]["expression"] or ""
            return word.sub(lambda m: put(m, depth + 1), inner)

        return word.sub(lambda m: put(m, 0), expression)

    def named_as(row: dict, fits: list[dict]) -> list[dict]:
        """Those of the feature of that name, or all where none is: Fusion's own name can be lost."""
        return [p for p in fits if p.get("feature") == row.get("owner")] or fits

    def number_of(row: dict) -> Counterpart | None:
        labels = _LABELS.get(row.get("role") or "")
        value = row.get("value")
        if labels is None or value is None:
            return None
        fits = named_as(
            row,
            [
                p
                for p in inputs
                if p["name"] not in taken
                and p.get("input") in labels
                and not p.get("uses")
                and p.get("value") is not None
                and abs(abs(p["value"]) - abs(value)) <= 1e-6 * max(1.0, abs(value))
            ],
        )
        if len(fits) != 1:
            return None
        taken.add(fits[0]["name"])
        return Counterpart(AS_NUMBER, fits[0]["name"], abs(value) > 1e-9 and fits[0]["value"] * value < 0)

    for row in parameters:
        name = names[row["name"]]
        if name in user and name in drives:
            out[row["name"]] = Counterpart(AS_PARAMETER, name)
            continue
        if name not in user and (known := (placed or {}).get(row["name"])):
            now = next((p.get("value") for p in inputs if p["name"] == known[0]), None)
            negated = bool(now) and (row.get("value") or 0.0) * now < 0
            out[row["name"]] = Counterpart(AS_FORMULA, known[0], negated, also=tuple(known[1:]))
            taken |= set(known)
            continue
        if name not in user and word.search(row.get("expression") or ""):
            wanted = _plain(written(row["expression"]))
            sketched = row.get("owner_type") == "Sketch"
            labels = _LABELS.get(row.get("role") or "", ())
            same = named_as(
                row,
                [
                    p
                    for p in inputs
                    if p["name"] not in taken
                    and p.get("uses")
                    and _plain(p["expression"]) in (wanted, f"-{wanted}")
                    and (p.get("feature") is None if sketched else p.get("input") in labels)
                ],
            )
            if same:
                taken.add(same[0]["name"])
                negated = _plain(same[0]["expression"]) != wanted
                out[row["name"]] = Counterpart(AS_FORMULA, same[0]["name"], negated)
                continue
            term = embedded(written(row["expression"]))
            part = named_as(row, [p for p in inputs if p.get("input") in labels and term in p["expression"]])
            if len(part) == 1:
                out[row["name"]] = Counterpart(AS_FORMULA, part[0]["name"], term=term)
                continue
        found = number_of(row)
        if found is None:
            found = Counterpart(IDLE, name) if name in user else Counterpart(MISSING)
        out[row["name"]] = found
    return out


def truth(body: dict) -> dict:
    """A body as Fusion measured it, in the shape the engine's own readings have."""
    low, high = body.get("box") or ([0.0] * 3, [0.0] * 3)
    return {
        "name": body["name"],
        "volume_mm3": body.get("volume"),
        "center_of_mass": body.get("centre"),
        "bbox": {"min": low, "max": high},
        "faces": body.get("faces"),
    }


def pair(fusion: list[dict], converted: list[dict]) -> tuple[list[tuple[int, int]], list[str]]:
    """Which body is which, by position in each list, and the names of Fusion's with no match."""
    left = list(range(len(converted)))
    pairs, unmatched = [], []
    for i, body in enumerate(fusion):
        match = next((j for j in left if same_body(body, converted[j], faces=False)), None)
        if match is None:
            unmatched.append(body["name"])
        else:
            left.remove(match)
            pairs.append((i, match))
    return pairs, unmatched


def _shift(before: dict, after: dict) -> dict:
    """What one change did to a body."""
    corners = [
        b - a
        for a, b in zip(
            before["bbox"]["min"] + before["bbox"]["max"], after["bbox"]["min"] + after["bbox"]["max"]
        )
    ]
    here, there = before.get("center_of_mass") or [0.0] * 3, after.get("center_of_mass") or [0.0] * 3
    return {
        "volume": (after.get("volume_mm3") or 0.0) - (before.get("volume_mm3") or 0.0),
        "box": corners,
        "centre": [b - a for a, b in zip(here, there)],
        "faces": (after.get("faces") or 0) - (before.get("faces") or 0),
    }


def _still(shift: dict, volume: float) -> bool:
    return (
        abs(shift["volume"]) <= VOLUME_FLOOR * max(1.0, volume)
        and max(map(abs, shift["box"] + shift["centre"])) <= LENGTH / 10
        and shift["faces"] == 0
    )


def _volume(rows: list[dict]) -> float:
    return sum(b.get("volume_mm3") or 0.0 for b in rows)


def _together(rows: list[dict]) -> dict:
    """Several bodies measured as one."""
    volume = _volume(rows)
    centres = [(b.get("volume_mm3") or 0.0, b.get("center_of_mass") or [0.0] * 3) for b in rows]
    return {
        "volume_mm3": volume,
        "center_of_mass": [sum(v * c[i] for v, c in centres) / (volume or 1.0) for i in range(3)],
        "bbox": {
            "min": [min(b["bbox"]["min"][i] for b in rows) for i in range(3)],
            "max": [max(b["bbox"]["max"][i] for b in rows) for i in range(3)],
        },
        "faces": sum(b.get("faces") or 0 for b in rows),
    }


def _apart(fusion: dict, ours: dict, volume: float, any_faces: bool = False) -> list[str]:
    """How two answers to one change differ, one phrase each; empty when they are the same."""
    said = []
    allowed = VOLUME_FLOOR * max(1.0, volume) + VOLUME_SHARE * abs(fusion["volume"])
    if abs(fusion["volume"] - ours["volume"]) > allowed:
        said.append(f"volume {ours['volume']:+.4g} for {fusion['volume']:+.4g}")
    for what in ("box", "centre"):
        gap = max(abs(a - b) for a, b in zip(fusion[what], ours[what]))
        if gap > LENGTH:
            said.append(f"{what} off by {gap:.3g}")
    if fusion["faces"] != ours["faces"] and not any_faces:
        said.append(f"faces {ours['faces']:+d} for {fusion['faces']:+d}")
    return said


def volume_gap(
    fusion: tuple[list[dict], list[dict]],
    ours: tuple[list[dict], list[dict]],
    pairs: list[tuple[int, int]],
) -> float | None:
    """How far one change of volume is from Fusion's, as a share of it, or None where none can be told."""
    (f0, f1), (c0, c1) = fusion, ours
    if len(f1) != len(f0) or len(c1) != len(c0):
        there, here = _volume(f1) - _volume(f0), _volume(c1) - _volume(c0)
        return abs(here - there) / abs(there) if there else None
    gaps = []
    for i, j in pairs:
        there, here = _shift(f0[i], f1[i])["volume"], _shift(c0[j], c1[j])["volume"]
        if abs(there) > VOLUME_FLOOR * max(1.0, f0[i].get("volume_mm3") or 0.0):
            gaps.append(abs(here - there) / abs(there))
    return max(gaps, default=None)


def judge(
    fusion: tuple[list[dict], list[dict] | None],
    ours: tuple[list[dict], list[dict] | None],
    pairs: list[tuple[int, int]],
) -> tuple[str, str]:
    """The result of one change: (before, after) on each side, `after` None where it does not build."""
    (f0, f1), (c0, c1) = fusion, ours
    if f1 is None:
        return (FAILS_IN_BOTH if c1 is None else FAILS_IN_FUSION), ""
    if c1 is None:
        return BUILD_ERROR, ""
    if not f1 or not c1:
        return (SAME if len(f1) == len(c1) else DIFFERENT), f"bodies {len(c1)} for {len(f1)}"
    if len(f1) != len(f0) or len(c1) != len(c0):
        gained = (len(f1) - len(f0), len(c1) - len(c0))
        if gained[0] == gained[1] and not pair(f1, c1)[1]:
            return SAME, ""
        if gained[1] == 0 and all(
            _still(_shift(c0[j], c1[j]), c0[j].get("volume_mm3") or 0) for _, j in pairs
        ):
            return NO_EFFECT, f"bodies +0 for {gained[0]:+d}"
        # Pieces that come apart are bodies of their own in Fusion and can stay one here: the matter is
        # what is compared then, all bodies together.
        there, here = (_shift(_together(a), _together(b)) for a, b in ((f0, f1), (c0, c1)))
        apart = _apart(there, here, _volume(f0), any_faces=True)
        count = f"bodies {gained[1]:+d} for {gained[0]:+d}"
        return (DIFFERENT, f"{count}; {'; '.join(apart)}") if apart else (SAME, count)
    moved_there = moved_here = False
    said: list[str] = []
    for i, j in pairs:
        there, here = _shift(f0[i], f1[i]), _shift(c0[j], c1[j])
        volume = f0[i].get("volume_mm3") or 0.0
        moved_there |= not _still(there, volume)
        moved_here |= not _still(here, volume)
        said += [f"{c0[j]['name']}: {phrase}" for phrase in _apart(there, here, volume)]
    if not said:
        return (SAME if moved_there and moved_here else INERT if not moved_there else NO_EFFECT), ""
    if all(": faces " in phrase for phrase in said):
        # No matter moves on either side where only Fusion splits its faces anew.
        return (SAME_SPLIT if moved_here else INERT), "; ".join(said[:4])
    return (DIFFERENT if moved_here else NO_EFFECT), "; ".join(said[:4])


def _expression(value: float, unit: str) -> str:
    shown = "deg" if unit in ("deg", "rad", "grad") else "mm"
    return f"{value!r} {shown}" if unit else repr(value)


def _answer(engine: Engine, changes: dict[str, str], healthy: set[int]) -> tuple[list[dict] | None, str]:
    """The bodies once a parameter is changed, or None and what the engine says when it does not build."""
    try:
        engine.execute("parameters.change", {"changes": changes})
    except CommandRefused as exc:
        return None, exc.message[:300]
    failed = {i: said for i, said in engine.timeline_errors().items() if i in healthy}
    if failed:
        return None, "; ".join(f"{feature}: {error}" for feature, error in failed.values())[:300]
    return engine.body_readings(), ""


def fusion_answer(before: list[dict], change: dict, pairs: list[tuple[int, int]]) -> list[dict] | None:
    """The bodies Fusion gave for a change, or None where it could not make it.

    Fusion keeps the last good result of a sketch it can no longer solve, under a warning only. So a
    change that marks something and moves nothing is one it did not make.
    """
    if "refused" in change or any(u["state"] == 2 for u in change["unhealthy"]):
        return None
    after = [truth(b) for b in change["bodies"]]
    moved = judge((before, after), (before, after), [(i, i) for i, _ in pairs])[0] != INERT
    return after if moved or not change["unhealthy"] else None


def _solids(rows: list[dict]) -> list[dict]:
    return [b for b in rows if b.get("measured_by") != "mesh" and b.get("faces") is not None]


def compare_sketches(reference: dict, ours: list[dict]) -> list[dict]:
    """Each sketch of Fusion's beside the converted one: what still moves, and what holds it.

    Paired by name, then in the order of the timeline. `freer` is a defect: free here, held in Fusion.
    """
    left = list(ours)
    out = []
    for sketch in reference["sketches"]:
        match = next((s for s in left if s["name"] == sketch["name"]), None)
        match = match or next((s for s in left if s["curves"] >= sketch["curves"]["count"]), None)
        if match is None:
            out.append({"sketch": sketch["name"], "converted": None})
            continue
        left.remove(match)
        out.append(
            {
                "sketch": sketch["name"],
                "converted": match["name"],
                "held_in_fusion": sketch["fully_constrained"],
                "free_points_in_fusion": sketch["points"]["free"],
                "dof": match["dof"],
                "freer": bool(sketch["fully_constrained"]) and match["dof"] > 0,
                "constraints": [sum(sketch["constraints"].values()), match["constraints"]],
                "dimensions": [
                    sum(d["driving"] is not False for d in sketch["dimensions"]),
                    match["dimensions"],
                ],
                "fixed_points": [sketch["points"]["fixed"], match["fixed"]],
                "projected_in_fusion": sketch["curves"]["projected"],
            }
        )
    return out


def read_sketches(engine: Engine) -> list[dict]:
    """Every sketch of the open design: its freedom, and how much of it is drawn, held and fixed."""
    out = []
    for row in engine.call("inspect_design", {"measure": False, "sketches": True}).get("sketches") or []:
        told = engine.query("sketch.inspect", {"sketch": row["id"]})
        held = told.get("constraints") or []
        out.append(
            {
                "name": row["name"],
                "dof": row["dof"],
                "curves": len(told.get("curves") or []),
                "constraints": sum(1 for c in held if not c.get("param")),
                "dimensions": sum(1 for c in held if c.get("param")),
                "fixed": sum(1 for p in told.get("points") or [] if p.get("fixed")),
            }
        )
    return out


def check_parameters(
    engine: Engine, saved: Path, reference: dict, placed: dict[str, list[str]] | None = None
) -> ParameterCheck:
    """Change every parameter of the reference in the saved design, one at a time from its start."""
    out = ParameterCheck(saved.stem)
    engine.open(saved)
    failing = engine.timeline_errors()
    healthy = set(engine.timeline_ids()) - set(failing)
    start = _solids(engine.body_readings())
    before = [truth(b) for b in reference["bodies"]]
    pairs, out.unmatched = pair(before, start)
    listed = engine.query("parameters.list", {"filter": "all"})["parameters"]
    found = counterparts(reference["parameters"], listed, placed)
    shown = {p["name"]: p["expression"] for p in listed}
    out.sketches = compare_sketches(reference, read_sketches(engine))
    free = {s["name"] for s in reference["sketches"] if s["fully_constrained"] is False}
    for row in reference["parameters"]:
        change, there = reference["changes"][row["name"]], found[row["name"]]
        said = Outcome(
            row["name"],
            there.presence,
            NOT_CHANGED,
            "",
            row.get("role"),
            row.get("owner"),
            row.get("owner_type"),
        )
        out.outcomes.append(said)
        if "skipped" in change:
            continue
        after = fusion_answer(before, change, pairs)
        if there.name is None:
            moved = after is None or judge((before, after), (start, start), pairs)[0] != INERT
            said.result = ABSENT if moved else INERT
            continue
        value = -change["value"] if there.negated else change["value"]
        try:
            asked = _expression(value, row["unit"])
            if there.term:
                asked = shown[there.name].replace(there.term, f"({asked})", 1)
            places = (there.name, *there.also)
            rows, error = _answer(engine, dict.fromkeys(places, asked), healthy)
            ours = None if rows is None else _solids(rows)
            said.result, said.detail = judge((before, after), (start, ours), pairs)
            said.detail = said.detail or error
            gap = None
            if after is not None and ours is not None:
                gap = said.volume_gap = volume_gap((before, after), (start, ours), pairs)
            if change.get("unhealthy") and said.result in (DIFFERENT, NO_EFFECT, BUILD_ERROR):
                said.result = MARKED
            elif said.result == DIFFERENT and row.get("owner") in free and (gap or 0.0) <= VOLUME_SHARE:
                said.result = LOOSE
            engine.execute("parameters.change", {"changes": {name: shown[name] for name in places}})
            clean = ours is not None and set(engine.timeline_errors()) == set(failing)
        except EngineError as exc:
            said.result, said.detail, clean = BUILD_ERROR, str(exc)[:300], False
            engine.close()  # a call without an answer leaves the session out of step
            engine.start()
        # A change that broke something is not undone by putting the value back: a lost pick stays lost.
        if not clean or not _as_before(start, _solids(engine.body_readings())):
            engine.open(saved)
    return out


def _as_before(start: list[dict], now: list[dict]) -> bool:
    return len(start) == len(now) and all(
        _still(_shift(a, b), a.get("volume_mm3") or 0.0) for a, b in zip(start, now)
    )
