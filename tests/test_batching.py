"""Isolated debounce, ordering and failure checks with no external clients."""

import asyncio
import unittest
from unittest.mock import patch

from batching import MessageBatcher


def event(number, session="one", **extra):
    return dict({"session_id": session, "timestamp": 100 + number, "fingerprint": number,
                 "type": "text", "content": "sample"}, **extra)


class BatchingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.sent = []

    async def deliver(self, items):
        self.sent.append(items)
        return len(items)

    async def test_idle_timer_restarts_but_fixed_deadline_is_preserved(self):
        # Observe the actual scheduled deadlines without wall-clock sleeps.
        batcher = MessageBatcher(self.deliver, delay=0.12, max_wait=0.18)
        loop = asyncio.get_running_loop()
        start = loop.time()
        tasks = []
        for i, offset in enumerate((0, 0.035, 0.075, 0.115)):
            with patch.object(loop, "time", return_value=start + offset), \
                    patch.object(loop, "call_at", wraps=loop.call_at) as schedule:
                tasks.append(asyncio.create_task(batcher.submit(event(i))))
                await asyncio.sleep(0)
                self.assertAlmostEqual(schedule.call_args.args[0], start + min(offset + 0.12, 0.18))
        self.assertFalse(self.sent)
        await batcher.flush("one")
        self.assertEqual(await asyncio.gather(*tasks), [4] * 4)
        self.assertEqual(self.sent, [[event(i) for i in range(4)]])
        self.assertEqual(batcher.pending("one"), [])

    async def test_idle_and_maximum_wait_each_release_on_their_own(self):
        for delay, maximum in ((0.01, 60), (60, 0.01)):
            batcher = MessageBatcher(self.deliver, delay=delay, max_wait=maximum)
            self.assertEqual(await asyncio.wait_for(batcher.submit(event(0)), 1), 1)
        self.assertEqual(len(self.sent), 2)

    async def test_limit_and_event_identity_do_not_discard_missing_fingerprints(self):
        batcher = MessageBatcher(self.deliver, delay=60, max_wait=60, max_count=3)
        first = event(0, timestamp=0)
        extra = event(1, fingerprint=None)
        tasks = [asyncio.create_task(batcher.submit(data))
                 for data in (first, dict(first), extra, dict(extra))]
        self.assertEqual(await asyncio.wait_for(asyncio.gather(*tasks), 1), [3] * 4)
        self.assertEqual(self.sent, [[first, extra, extra]])
        # Completed batches do not retain event keys.
        await batcher.submit(first, immediate=True)
        self.assertEqual(self.sent[-1], [first])

    async def test_release_seals_only_the_current_tail_before_a_quick_resume(self):
        batcher = MessageBatcher(self.deliver, delay=60, max_wait=60)
        old = asyncio.create_task(batcher.submit(event(1)))
        other = asyncio.create_task(batcher.submit(event(1, "two")))
        await asyncio.sleep(0)
        batcher.pending("one")[0]["_hold"] = True
        batcher.release("one")
        batcher.release("one")
        # A resumed session can receive another message before delivery starts.
        new = asyncio.create_task(batcher.submit(event(2)))
        await asyncio.wait_for(old, 1)
        self.assertEqual(self.sent, [[event(1, _hold=True)]])
        self.assertEqual(batcher.pending("one"), [event(2)])
        self.assertEqual(batcher.pending("two"), [event(1, "two")])
        await batcher.close()
        await asyncio.gather(new, other)
        batcher.release("one")
        self.assertCountEqual(self.sent[1:], [[event(2)], [event(1, "two")]])

    async def test_immediate_event_is_a_barrier_and_pending_retains_references(self):
        batcher = MessageBatcher(self.deliver, delay=60, max_wait=60)
        first, second, photo, later = event(1), event(2), event(3, type="file"), event(4)
        tasks = [asyncio.create_task(batcher.submit(data)) for data in (first, second)]
        await asyncio.sleep(0)
        pending = batcher.pending("one")
        self.assertIs(pending[0], first)
        pending[1]["manual"] = True
        pending.clear()
        urgent = asyncio.create_task(batcher.submit(photo, immediate=True))
        trailing = asyncio.create_task(batcher.submit(later))
        await asyncio.wait_for(urgent, 1)
        self.assertEqual(self.sent, [[first, second], [photo]])
        self.assertTrue(self.sent[0][1]["manual"])
        self.assertEqual(batcher.pending("one"), [later])
        await batcher.close()
        await asyncio.gather(*tasks, trailing)
        self.assertEqual(self.sent[-1], [later])
        await batcher.close()
        with self.assertRaises(RuntimeError):
            await batcher.submit(first)

    async def test_slow_delivery_only_blocks_its_own_conversation(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def slow(items):
            if items[0] == event(1):
                started.set()
                await release.wait()
            return await self.deliver(items)

        batcher = MessageBatcher(slow, delay=0)
        first = asyncio.create_task(batcher.submit(event(1)))
        await asyncio.wait_for(started.wait(), 1)
        duplicate = asyncio.create_task(batcher.submit(event(1)))
        queued = asyncio.create_task(batcher.submit(event(2), immediate=True))
        try:
            await asyncio.wait_for(batcher.submit(event(1, "two")), 1)
            self.assertEqual(self.sent, [[event(1, "two")]])
            self.assertEqual(batcher.pending("one"), [event(1), event(2)])
            self.assertEqual(batcher.pending("two"), [])
        finally:
            release.set()
            await asyncio.gather(first, duplicate, queued)
        self.assertEqual(self.sent[1:], [[event(1)], [event(2)]])

    async def test_cancelling_one_waiter_preserves_accepted_events(self):
        batcher = MessageBatcher(self.deliver, delay=60, max_wait=60)
        first = asyncio.create_task(batcher.submit(event(1)))
        second = asyncio.create_task(batcher.submit(event(2)))
        await asyncio.sleep(0)
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        await batcher.flush("one")
        self.assertEqual(await second, 2)
        self.assertEqual(self.sent, [[event(1), event(2)]])

    async def test_failed_batch_notifies_its_waiters_and_does_not_block_shutdown(self):
        async def failing(items):
            if items[0] == event(1):
                raise TimeoutError
            return await self.deliver(items)

        batcher = MessageBatcher(failing, delay=60, max_wait=60)
        tasks = [asyncio.create_task(batcher.submit(event(number), immediate=number == 3))
                 for number in (1, 2, 3, 4)]
        await asyncio.sleep(0)
        with self.assertRaises(TimeoutError):
            await batcher.close()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        self.assertTrue(all(isinstance(error, TimeoutError) for error in results[:2]))
        self.assertEqual(results[2:], [1, 1])
        self.assertEqual(self.sent, [[event(3)], [event(4)]])
        self.assertEqual(batcher.pending("one"), [])

    def test_invalid_bounds_are_rejected(self):
        for settings in ({"max_count": 0}, {"delay": -1}, {"max_wait": float("nan")}):
            with self.assertRaises(ValueError):
                MessageBatcher(self.deliver, **settings)
