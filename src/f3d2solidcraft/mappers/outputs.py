"""What a feature's result is called, shared by every mapper that builds or changes a body.

Two questions every such mapper has to answer the same way, and which `extrude.py` answered first:
what a join or a cut does when the file names no body for it, and which of the file's output ids
name the bodies that were actually built. Kept here so a second mapper cannot answer them differently — the reasons
in the comments were measured on the corpus and belong to the question, not to extrudes.
"""

from __future__ import annotations

import math

from f3d2solidcraft.mappers import JOIN_TOUCHING, Context, Unsupported
from f3d2solidcraft.model import Feature

# How near two readings of one body are, relative and in its own units: the same solid measured twice.
_SAME = 1e-9


def no_target(ctx: Context, operation: str) -> Unsupported:
    """The refusal for a join or cut whose file names no body of its own.

    With no body to name as the target, the engine reaches for whatever body it finds: measured on
    `corpus-02`, `Extruir 18` records no output at all and was reported `exact` while adding
    its 40.98 mm³ to the body of a different Fusion body. The bodies it could have changed are
    condemned with it, or refusing it would lose its material with nothing to attribute an import to
    — and only those: the ones standing in the design right now, which is what the engine had to
    choose from. `body_names` holds every body ever built, and condemning all of them took bodies
    down that this feature could not have touched any more.

    Names, not measurements: a `measure` recomputes every body's volume, area, faces and centre of
    mass and only names are wanted here. On a 74.8 MB package of the user's, 1440 bodies, that is
    **52 s** against the **0.0 s** `body_names` takes — and this runs per feature, which is where
    its 81 minutes went (spec section 92). Every name asked about is one the replay built, a
    definition in the design, so the definition listing answers it; the placements `measure` adds
    beyond it are an import's instances, which are never the replay's.
    """
    live = set(ctx.engine.body_names())
    return Unsupported(
        f"this {operation} records no body of its own, so which of the "
        f"{sum(name in live for name in ctx.body_names.values())} bodies here it changes is "
        "not known",
        bodies=tuple(key for key, name in ctx.body_names.items() if name in live),
    )


def name_outputs(feature: Feature, ctx: Context, out: dict, warnings: list[str]) -> None:
    """Give the file's output ids the names of the bodies that were built, and say what did not fit.

    A body named here is a body a later feature can find: the file's id is how the timeline refers
    to it, so an output left unnamed is a body nothing downstream can touch.
    """
    created, changed = list(out.get("created_bodies") or []), list(out.get("changed_bodies") or [])
    touched = created + changed
    # An output that already goes by a body is not given another, and a body already named is not
    # another output's: paired by position alone, a copy joined to nothing took no name and was not said
    # to be left over, and an output new here took the name of the body beside it.
    standing = set(ctx.body_names.values())
    fresh = created + [name for name in changed if name not in standing]
    unnamed = [body_id for body_id in feature.outputs if body_id not in ctx.body_names]
    ctx.body_names.update(zip(unnamed, fresh))
    # What the file has no id for. Kept so the next feature can still find it: see `orphan_bodies`.
    ctx.orphan_bodies = tuple(dict.fromkeys(touched[len(feature.outputs) :] + fresh[len(unnamed) :]))
    if len(touched) < len(feature.outputs):
        warnings.append(f"{len(feature.outputs)} output bodies in Fusion, {len(touched)} touched here")
    elif len(touched) > len(feature.outputs):
        # The other direction, which went unsaid: the file's outputs are paired with the first of what
        # was built and the rest are orphaned — no later feature can ever name them, because
        # the file has no id for them. Measured on `corpus-02`'s `Extruir 11`, which declares
        # one body and builds two (384.802 mm³ and 10240.0): the 384.802 one takes the output's name
        # and the other is left standing, untouched for the rest of the timeline.
        #
        # It is a warning and nothing else. §56 built both of the responses it suggests — routing the
        # feature to the measurement, and refusing it — and measured both to be worse: either one
        # takes away the overlap that proves the *next* extrude's index wrong, and the body that
        # reproduces the original exactly today goes to 26018.583 mm³ outside it. So this says what
        # happened and changes nothing.
        orphans = ", ".join(touched[len(feature.outputs) :])
        warnings.append(
            f"{len(touched)} bodies built here, {len(feature.outputs)} declared in Fusion: {orphans} "
            "is left with no output of the file to name it, so nothing later can touch it"
        )
    if out.get("warning"):
        warnings.append(str(out["warning"]))


def whole_outputs(feature: Feature, ctx: Context, spare: tuple[str, ...]) -> list[str]:
    """Hold each body the feature left to every piece the file gives it, or refuse the feature.

    `spare` are the bodies this feature built that no output names. The file's state lists every body
    after the feature, so one it has no id for is a piece of a body it has: a mirror whose copy stands
    beside its seed is one body in Fusion and two here. Left apart, every later feature worked on one of
    them and was reported exact. It is joined into the feature's body where there is one only, and that
    body must then be made of as many pieces as the file's: the state counts its shells and so does the
    engine. A body short of a piece, or with one the file has not (a stray piece, a cavity), is refused
    too, whatever the feature.

    Two pieces that meet along an edge only are one shell in Fusion, which keeps the edge once, and two
    in SolidCraft's kernel, which keeps it for each: read on a private design, two tubes end to end on
    one circle. The engine gives both counts of the edges, so what it counts twice is known, and each
    such edge may make two of its shells one of the file's.

    And a body the file gives other faces after the feature must not be the one that stood here before
    it: a cut that ran the wrong way takes nothing, and that is no error to the engine.
    """
    wanted = {
        ctx.body_names[body]: shells
        for body, shells in zip(feature.outputs, feature.output_shells)
        if shells is not None and body in ctx.body_names
    }
    named = set(ctx.body_names.values())
    pieces = [name for name in spare if name not in named]
    if not wanted:
        return []
    said = []
    if pieces:
        if len(wanted) > 1:
            raise Unsupported(
                f"it leaves {', '.join(pieces)}, which the file has no body for, and changes {len(wanted)} "
                "bodies: which of them it is a piece of is not known"
            )
        (name,) = wanted
        ctx.engine.execute(
            "solid.combine",
            {"target": name, "tools": pieces, "operation": "join", "touching": JOIN_TOUCHING},
        )
        ctx.orphan_bodies = ()
        said.append(
            f"the file keeps {name!r} and {', '.join(pieces)} as one body: joined into one, which adds a "
            "combine to the timeline"
        )
    other = {ctx.body_names.get(b) for b, new in zip(feature.outputs, feature.outputs_changed) if new}
    for row in ctx.engine.body_readings(list(wanted)):
        stood, ctx.readings[row["name"]] = ctx.readings.get(row["name"]), row
        if row["name"] in other and stood is not None and _unmoved(stood, row):
            raise Unsupported(
                f"the file changes the faces of {row['name']!r} here, and nothing of it changed"
            )
        kernel, file = row.get("kernel") or {}, wanted[row["name"]]
        if (shells := kernel.get("shells")) is None:
            continue
        twice = (kernel.get("edges") or 0) - (row.get("edges") or 0)
        if not max(1, shells - twice) <= file <= shells:
            raise Unsupported(
                f"the file's body has {file} shells (separate pieces and cavities) after this feature and "
                f"{row['name']!r} has {shells}"
            )
    return said


def _unmoved(before: dict, now: dict) -> bool:
    """Whether two readings are of one body in one place."""

    def numbers(row: dict) -> list[float]:
        box = row.get("bbox") or {}
        sizes = [row.get("volume_mm3") or 0.0, row.get("area_mm2") or 0.0]
        return sizes + [*(row.get("center_of_mass") or ()), *(box.get("min") or ()), *(box.get("max") or ())]

    if (before.get("faces"), before.get("edges")) != (now.get("faces"), now.get("edges")):
        return False
    was, are = numbers(before), numbers(now)
    return len(was) == len(are) and all(
        math.isclose(a, b, rel_tol=_SAME, abs_tol=_SAME) for a, b in zip(was, are)
    )
