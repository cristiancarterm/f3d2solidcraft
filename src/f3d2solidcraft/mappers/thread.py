"""Thread: cut the thread the file's standard names on the cylindrical face it picks."""

from __future__ import annotations

from f3d2solidcraft.mappers import Context, Unsupported, definition, register
from f3d2solidcraft.mappers.faces import found_faces
from f3d2solidcraft.mappers.outputs import name_outputs
from f3d2solidcraft.model import Feature


@register("Thread")
@definition("thread")
def map_thread(feature: Feature, ctx: Context) -> list[str]:
    """One `solid.thread` on the face found by its surface, with the size and class as the file writes them.

    The thread catalogue reads a standard's own size names (`1/4-20 UNC`, `M8x1`, `G 1/2`); a size
    it does not read is the engine's refusal, reported as such. A full-length thread starts at the
    face's free end, as the engine does by default; a blind one is read only where the file does not
    name the end it starts at.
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
    params: dict = {
        "faces": [{"body": body, "point": point}],
        "designation": thread.size,
        "modeled": thread.modeled is True,
    }
    if thread.thread_class:
        params["class"] = thread.thread_class
    if thread.hand in ("right", "left"):
        params["hand"] = thread.hand
    if thread.extent == "blind":
        params.update(extent="length", length=f"{thread.length_mm:.10g} mm")
    params["name"] = feature.name
    warnings: list[str] = []
    name_outputs(feature, ctx, ctx.engine.execute("solid.thread", params), warnings)
    return warnings
