"""Ways to build a feature that the file does not tell apart, tried until what follows bears one out.

A mapper that can build its feature in several ways hands them all over, the simplest first
(`offer`). The first the engine builds stands until something speaks against it: a later feature on
its bodies that the engine refuses, or, at the end, a body that is not the one the file measures.
The next way then takes its place in the timeline. When none is left the feature is refused.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from f3d2solidcraft.engine import CommandRefused
from f3d2solidcraft.model import Feature

if TYPE_CHECKING:  # pragma: no cover - typing only
    from f3d2solidcraft.mappers import Context


@dataclass
class Choice:
    feature: Feature
    entry: int  # the engine's timeline id of what was built
    command: str
    ways: list[tuple[str, dict]]  # what each is, and the parameters of the command
    at: int
    bodies: set[str]  # the file's ids of the bodies it went into


def offer(ctx: Context, feature: Feature, command: str, ways: list[tuple[str, dict]]) -> dict:
    """Build a feature the first way the engine takes, and keep the others for later.

    Every way gives the same parameters, if only to say none: `timeline.redefine` keeps what a feature
    had of one that is left out.
    """
    if any(set(params) != set(ways[0][1]) for _, params in ways):
        raise ValueError("the ways to build a feature do not give the same parameters")
    for at, (_, params) in enumerate(ways):
        try:
            out = ctx.engine.execute(command, params)
        except CommandRefused:
            if at == len(ways) - 1:
                raise
            continue
        if len(ways) > 1:
            entry = ctx.engine.timeline_ids()[-1]
            ctx.choices.append(Choice(feature, entry, command, ways, at, set(feature.outputs)))
        return out
    raise ValueError("no way to build the feature")


def _names(ctx: Context, choice: Choice) -> set[str]:
    return {ctx.body_names[b] for b in choice.bodies if b in ctx.body_names}


def standing(ctx: Context) -> list[set[str]]:
    """The bodies each choice is in, to be compared once a feature is built (`trace`)."""
    return [_names(ctx, c) for c in ctx.choices]


def trace(ctx: Context, feature: Feature, before: list[set[str]]) -> None:
    """Follow the bodies of each choice into a feature: one it used up is in what it made."""
    if not ctx.choices:
        return
    live = set(ctx.engine.body_names())
    for choice, names in zip(ctx.choices, before):
        if names - live or choice.bodies & set(feature.outputs):
            choice.bodies |= set(feature.outputs)


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif dataclasses.is_dataclass(value):
        for f in dataclasses.fields(value):
            yield from _strings(getattr(value, f.name))
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list | tuple | set | frozenset):
        for v in value:
            yield from _strings(v)


def concerned(ctx: Context, feature: Feature) -> list[Choice]:
    """The choices a feature builds on: it names one of their bodies, or it is a boolean of bodies.

    The file can leave the tools of a combine unread, so any of the design's bodies may be one.
    """
    named = set(_strings(feature))
    return [c for c in ctx.choices if feature.combine is not None or named & c.bodies]


def take(ctx: Context, choice: Choice, at: int) -> bool:
    """Put another way in the place of the one built. False where it or what is built on it fails."""
    failed = set(ctx.engine.timeline_errors())
    params = {"feature": choice.entry, "command": choice.command, "params": choice.ways[at][1]}
    try:
        ctx.engine.execute("timeline.redefine", params)
    except CommandRefused:
        return False
    choice.at = at
    return not set(ctx.engine.timeline_errors()) - failed


def next_way(ctx: Context, choice: Choice) -> bool:
    return any(take(ctx, choice, at) for at in range(choice.at + 1, len(choice.ways)))


def settle(ctx: Context, condemned: set[str]) -> dict[int, tuple[bool, str]]:
    """Hold each choice to the file's own bodies: by ordinal, whether one way gives them, and which.

    The measure is Fusion's own of each body where a sidecar gives it, else the original's, and the
    tolerance is the verification's. With neither, the way that stands was never measured, and is said
    to be so.
    """
    said = {}
    for choice in ctx.choices:
        if choice.bodies & condemned:
            continue
        truths = _truths(ctx)
        if not truths:
            said[choice.feature.ordinal] = True, f"{choice.ways[choice.at][0]}, never measured"
            continue
        fits = _fits(ctx, choice, truths)
        while not fits and next_way(ctx, choice):
            fits = _fits(ctx, choice, truths)
        tried = len(choice.ways)
        said[choice.feature.ordinal] = (
            (True, f"{choice.ways[choice.at][0]}, the first of {tried} ways that gives the file's body")
            if fits
            else (False, f"none of the {tried} ways to build it gives the body the file measures")
        )
    return said


def _truths(ctx: Context) -> list[dict]:
    by_fusion = [
        {
            "volume_mm3": b["volume"],
            "center_of_mass": b["centre"],
            "bbox": {"min": b["box"][0], "max": b["box"][1]},
        }
        for b in ctx.design.measured_by_fusion
        if b.get("volume") and b.get("centre") and b.get("box")
    ]
    return by_fusion or (ctx.oracle.measured() if ctx.oracle is not None else [])


def _fits(ctx: Context, choice: Choice, truths: list[dict]) -> bool:
    from f3d2solidcraft.fallback import same_body

    live = set(ctx.engine.body_names())
    built = ctx.engine.body_readings(sorted(_names(ctx, choice) & live))
    return bool(built) and all(any(same_body(t, b, faces=False) for t in truths) for b in built)
