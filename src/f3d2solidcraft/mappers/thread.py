"""Thread: cut the thread the file's standard names on the cylindrical face it picks."""

from __future__ import annotations

import math

from f3d2solidcraft.engine import CommandRefused
from f3d2solidcraft.mappers import Context, Unsupported, definition, register
from f3d2solidcraft.mappers.faces import found_faces
from f3d2solidcraft.mappers.outputs import name_outputs
from f3d2solidcraft.model import Feature, Thread

#: The words the engine's refusal starts its reason with when its catalogue names no such size.
UNKNOWN_SIZE = "unknown thread"
#: What its refusal of a class says of a side whose standard has one tolerance and no letter for it, in
#: 0.77.0's words and in those that name the class, and the class that side then takes.
ONE_TOLERANCE = ("takes no tolerance class", "takes class internal", "takes class external")
UNLETTERED = {"in a hole": "internal", "on a shaft": "external"}
#: Millimetres in an inch, to read a size's threads per inch against the file's pitch.
INCH_MM = 25.4
#: The flank angles the engine cuts a custom symmetric V thread at (ISO 68-1's construction).
CUSTOM_V_DEGREES = (20.0, 90.0)


def _without_tpi(size: str, pitch_mm: float | None) -> str | None:
    """The size without a trailing `-N` that only restates the file's pitch as N threads per inch.

    Fusion writes some sizes with their threads per inch after them (a BSP pipe thread `G 1-11`),
    where the engine's catalogue names the size alone (`G 1`). Taken off only when N is the pitch's
    own count, so a number that belongs to the size is never dropped.
    """
    head, dash, tail = size.rpartition("-")
    if not dash or not head or not tail.isdigit() or not pitch_mm:
        return None
    return head.strip() if abs(INCH_MM / pitch_mm - int(tail)) <= 1e-6 * int(tail) else None


def _unlettered(refusal: str) -> str | None:
    """The class of a side whose standard gives it one tolerance with no letter, or None.

    ISO 228-1 gives a pipe thread's hole one tolerance, where Fusion writes a class letter all the same.
    """
    if not any(words in refusal for words in ONE_TOLERANCE):
        return None
    return next((name for side, name in UNLETTERED.items() if side in refusal), None)


def _cut(ctx: Context, params: dict) -> tuple[dict, list[str]]:
    """Cut a thread, with its side's only class where the engine takes no letter for it."""
    try:
        return ctx.engine.execute("solid.thread", params), []
    except CommandRefused as exc:
        only = _unlettered(exc.message) if "class" in params else None
        if only is None:
            raise
        try:
            out = ctx.engine.execute("solid.thread", {**params, "class": only})
        except CommandRefused as again:
            # A taper thread takes no class at all: what was refused is the file's own.
            raise (exc if _unlettered(again.message) else again) from None
        said = f"the standard gives this side one tolerance and no letter: {params['class']!r} is cut as {only!r}"
        return out, [said]


def _custom(thread: Thread) -> str | None:
    """A custom symmetric V thread of the file's major diameter, pitch and flank angle, or None."""
    if thread.major_diameter_mm is None or thread.pitch_mm is None or thread.flank_angle_rad is None:
        return None
    degrees = math.degrees(thread.flank_angle_rad)
    if not CUSTOM_V_DEGREES[0] <= degrees <= CUSTOM_V_DEGREES[1]:
        return None
    return f"Custom {thread.major_diameter_mm:.10g}x{thread.pitch_mm:.10g}x{degrees:.10g}"


@register("Thread")
@definition("thread")
def map_thread(feature: Feature, ctx: Context) -> list[str]:
    """One `solid.thread` on the face found by its surface, with the size and class as the file writes them.

    The thread catalogue reads a standard's own size names (`1/4-20 UNC`, `M8x1`, `G 1/2`). A size it
    does not name is tried without a threads-per-inch suffix that restates the pitch, then cut as a
    custom V thread of the file's own major diameter, pitch and flank angle, which the report says.
    A full-length thread starts at the face's free end, as the engine does by default; a blind one
    is read only where the file does not name the end it starts at.
    """
    thread = feature.thread
    if thread is None:
        raise Unsupported(f"cadmpeg decoded this thread as {feature.definition_kind!r}")
    if not thread.size:
        raise Unsupported("the file names no standard size for this thread")
    if len(thread.face_surfaces) != 1:
        raise Unsupported("the file does not resolve the one face this thread is cut on in its input state")
    if thread.extent not in ("full", "blind") or (thread.extent == "blind" and thread.length_mm is None):
        raise Unsupported(f"this thread runs {thread.extent!r}, and a full or blind length is read")
    if thread.extent == "blind" and thread.starts_at_pick:
        raise Unsupported("this blind thread starts at an end the file picks, which is not read")
    body, (point,), _count = found_faces(
        ctx, thread.face_surfaces, thread.face_bodies, "thread is cut on", "solid.thread"
    )
    # The face with its body: a point alone may land on another body standing at the same place.
    common: dict = {"faces": [{"body": body, "point": point}], "modeled": thread.modeled is True}
    if thread.hand in ("right", "left"):
        common["hand"] = thread.hand
    if thread.extent == "blind":
        common.update(extent="length", length=f"{thread.length_mm:.10g} mm")
    common["name"] = feature.name
    named = {"designation": thread.size, **({"class": thread.thread_class} if thread.thread_class else {})}
    tries = [(named, [])]
    shorter = _without_tpi(thread.size, thread.pitch_mm)
    if shorter is not None:
        tries.append(({**named, "designation": shorter}, [f"the size {thread.size!r} is cut as {shorter!r}"]))
    custom = _custom(thread)
    if custom is not None:
        said = (
            f"the catalogue names no size {thread.size!r}: cut as {custom!r}, a symmetric V of the file's "
            "major diameter, pitch and flank angle, with no class"
        )
        tries.append(({"designation": custom, "series": "custom"}, [said]))
    out, warnings = None, []
    for size, said in tries:
        try:
            out, classed = _cut(ctx, {**common, **size})
            warnings = [*said, *classed]
            break
        except CommandRefused as exc:
            # Only a size the catalogue does not name moves on; the last one's refusal is the report.
            if UNKNOWN_SIZE not in exc.message or (size, said) == tries[-1]:
                raise
    name_outputs(feature, ctx, out, warnings)
    return warnings
