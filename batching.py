"""Bounded debounce for independent conversations on a single asyncio loop."""

import asyncio
import math
from collections import deque


class _Batch:
    def __init__(self, now):
        self.started = now
        self.items = []
        self.ready = asyncio.Event()
        self.timer = None
        self.task = None

    def release(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        self.ready.set()

    def schedule(self, loop, deadline):
        if self.timer is not None:
            self.timer.cancel()
        self.timer = loop.call_at(deadline, self.release)


def _observe_completion(task):
    # A disconnected submitter may be gone before a delivery fails. Other
    # waiters still receive the exception, without logging the event contents.
    if not task.cancelled():
        task.exception()


class MessageBatcher:
    """Group arrivals until idle, a hard deadline or a size limit.

    Each submitter awaits the result of its batch. Immediate events form their
    own batch and release earlier messages in that session first.
    """

    def __init__(self, deliver, delay=2.0, max_wait=6.0, max_count=8):
        if not all(math.isfinite(v) and v >= 0 for v in (delay, max_wait)):
            raise ValueError("Batch delay and maximum wait must be finite and nonnegative")
        if not isinstance(max_count, int) or max_count < 1:
            raise ValueError("Batch size must be a positive integer")
        self._deliver = deliver
        self.delay = delay
        self.max_wait = max_wait
        self.max_count = max_count
        self._queues = {}
        self._closed = False

    def pending(self, session_id):
        """Original event references, including messages being delivered."""
        return [item for batch in self._queues.get(session_id, ()) for item in batch.items]

    def release(self, session_id):
        """Seal the open batch immediately, without waiting for its delivery."""
        queue = self._queues.get(session_id)
        if queue:
            queue[-1].release()

    async def submit(self, data, *, immediate=False):
        if self._closed:
            raise RuntimeError("Message batcher is closed")
        session_id = data["session_id"]
        queue = self._queues.setdefault(session_id, deque())
        stamp, fingerprint = data.get("timestamp"), data.get("fingerprint")
        if stamp is not None and fingerprint is not None:
            for batch in queue:
                if any((item.get("timestamp"), item.get("fingerprint")) == (stamp, fingerprint)
                       for item in batch.items):
                    if immediate:
                        batch.release()
                    return await asyncio.shield(batch.task)

        loop = asyncio.get_running_loop()
        now = loop.time()
        tail = queue[-1] if queue else None
        # Timer callbacks can be delayed when the event loop is busy.
        if tail and (immediate or tail.timer and tail.timer.when() <= now):
            tail.release()
        if tail is None or tail.ready.is_set():
            batch = _Batch(now)
            queue.append(batch)
            batch.task = loop.create_task(self._send(session_id, batch, tail.task if tail else None))
            batch.task.add_done_callback(_observe_completion)
        else:
            batch = tail
        batch.items.append(data)
        deadline = min(now + self.delay, batch.started + self.max_wait)
        if immediate or len(batch.items) >= self.max_count or deadline <= now:
            batch.release()
        else:
            batch.schedule(loop, deadline)
        return await asyncio.shield(batch.task)

    async def _send(self, session_id, batch, previous):
        try:
            if previous is not None:
                # Preserve order without propagating one batch's failure to the next.
                await asyncio.wait([previous])
            await batch.ready.wait()
            return await self._deliver(list(batch.items))
        finally:
            batch.release()
            queue = self._queues[session_id]
            queue.remove(batch)
            if not queue:
                del self._queues[session_id]

    async def _drain(self, batches):
        tasks = []
        for batch in batches:
            batch.release()
            tasks.append(batch.task)
        if tasks:
            await asyncio.wait(tasks)
            # Report errors only after all sessions in this snapshot have drained.
            for task in tasks:
                task.result()

    async def flush(self, session_id):
        """Release every batch already submitted for this conversation."""
        await self._drain(self._queues.get(session_id, ()))

    async def close(self):
        """Stop accepting events, release all timers and wait for delivery."""
        self._closed = True
        await self._drain(batch for queue in self._queues.values() for batch in queue)
