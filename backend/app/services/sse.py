"""Server-sent events: run a function on a worker thread and send what it emits to the browser as it happens."""
from __future__ import annotations

import json
import logging
import queue
import threading
from collections.abc import Callable

from fastapi.responses import StreamingResponse

log = logging.getLogger("readvibe.sse")
_END = object()
KEEP_ALIVE_SECONDS = 15  # proxies close a connection that stays silent for long


def stream(work: Callable[[Callable[[dict], None]], None]) -> StreamingResponse:
    """`work(emit)` may call `emit({"type": ...})` any number of times. An exception becomes one final `error` event.

    `work` must open its own database session: the request's session is closed as soon as the response starts."""
    events: queue.Queue = queue.Queue()

    def run() -> None:
        try:
            work(events.put)
        except Exception:  # noqa: BLE001 - the response has started, so the failure has to travel inside it
            log.exception("streamed request failed")
            events.put({"type": "error", "message": "Something went wrong while answering. Please try again."})
        finally:
            events.put(_END)

    def body():
        threading.Thread(target=run, daemon=True, name="sse").start()
        while True:
            try:
                event = events.get(timeout=KEEP_ALIVE_SECONDS)
            except queue.Empty:
                yield ": keep-alive\n\n"
                continue
            if event is _END:
                return
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(body(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})
