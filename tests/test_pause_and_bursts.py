"""Anonymous, offline comparisons of customer bursts and staff interventions."""

import asyncio
import unittest
from collections import Counter
from unittest.mock import Mock, patch

import support
from audit_conversations import review_session
from replay import replay_session
from tests.test_apple_accounts import BotTestCase
from tests.test_replay import staff, user


def operator(ms, text, fingerprint):
    return dict(staff(ms, text), fingerprint=fingerprint)


class BurstAndPauseTests(unittest.TestCase):
    def test_first_burst_is_not_a_failed_reply(self):
        for first, again, topic in (
            ("节点超时", "还是不行", "连接故障"),
            ("导入失败", "还是不行", "导入失败"),
            ("登不上", "还是登不上", "登录排查"),
            ("无法登录", "还是登录不上", "登录排查"),
            ("网络很卡，打不开网页", "还是很卡打不开网页", "网页访问排查"),
        ):
            with self.subTest(first=first):
                row, = replay_session([user(0, first), user(500, again)], {})
                self.assertEqual((row["topic"], row["outcome"]), (topic, "answered"))
                rows = replay_session([user(0, first), user(5000, again)], {})
                self.assertTrue(rows[-1]["handoff"])

    def test_real_attempts_and_urgent_messages_still_escalate(self):
        for attempt in ("重启了", "换过热点", "更新过订阅", "更新订阅了", "我按你说的操作了"):
            with self.subTest(attempt=attempt):
                row, = replay_session([user(0, "节点超时"), user(300, attempt), user(500, "还是不行")], {})
                self.assertTrue(row["handoff"])
        for request in ("转人工", "转人工，验证码123456"):
            before, urgent = replay_session([user(0, "节点超时"), user(300, "还是不行"), user(500, request)], {})
            self.assertEqual((before["outcome"], urgent["outcome"]), ("paused", "handoff"))
            self.assertNotIn("123456", str(urgent))

    def test_resolution_during_pause_closes_only_the_current_issue(self):
        items = [staff(0, "请切换手机热点试试"), user(5000, "问题已解决，谢谢"),
                 user(9000, "苹果账号"), user(610000, "还是不行")]
        rows = replay_session(items, {})
        self.assertEqual([r["outcome"] for r in rows], ["paused", "paused", "pending"])
        self.assertEqual(rows[-1]["summary"], "")
        items[1] = user(5000, "谢谢")
        self.assertTrue(replay_session(items, {})[-1]["handoff"])
        items[1:2] = [user(5000, "好了，谢谢"), staff(6000, "已转移")]
        items[-1] = user(610000, "怎么导入")
        self.assertIn("新站", replay_session(items, {})[-1]["reply"])

    def test_resolution_before_takeover_does_not_cancel_later_instructions(self):
        rows = replay_session([user(0, "问题解决了"), staff(500, "已转移"), user(610000, "怎么导入")], {})
        self.assertIn("新站", rows[-1]["reply"])
        rows = replay_session([staff(0, "密码要改成什么"), user(5000, "已经解决了"),
                               user(610000, "TestOnly123!")], {})
        self.assertEqual(rows[-1]["topic"], "敏感资料")
        self.assertNotIn("TestOnly123", str(rows))

    def test_staff_redelivery_at_same_timestamp_does_not_override_new_instruction(self):
        first = operator(0, "切换热点试试", 1)
        items = [first, operator(0, "已转移", 2), first, user(0, "你好", fingerprint=1), user(610000, "怎么导入")]
        paused, reply = replay_session(items, {})
        self.assertEqual(paused["indices"], [3])
        self.assertIn("新站", reply["reply"])
        counts, context = Counter(), Counter()
        review_session(items, {}, counts, Counter(), context)
        self.assertEqual(counts["记录"], 4)
        self.assertEqual(context["人工暂停期内的文字"], 1)


class LivePauseTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {}

    def setUp(self):
        super().setUp()
        self.clock = Mock()
        self.clock.monotonic.return_value = 0
        self.session = self.handler.callbackContext.bot_data["session"]
        for stub in (patch.object(self.handler, "time", self.clock),
                     patch.object(support, "time", self.clock),
                     patch.object(self.handler, "build_session_info", return_value={"message": "offline"})):
            stub.start()
            self.addCleanup(stub.stop)

    def event(self, ms, text, fingerprint):
        return dict(self.message, **operator(ms, text, fingerprint))

    async def test_staff_retry_does_not_restart_pause_or_suppress_new_user_batch(self):
        first = self.event(0, "切换手机热点试试", 1)
        await self.handler.operatorReply(first)
        self.clock.monotonic.return_value = 300
        await self.handler.operatorReply(self.event(300000, "已转移", 2))
        self.clock.monotonic.return_value = 590
        await self.handler.operatorReply(first)
        self.assertEqual(self.session["manualUntil"], 900)
        self.assertEqual(self.session["staffTopic"], "人工已迁移")
        self.clock.monotonic.return_value = 902
        task = asyncio.create_task(self.handler.messageForward(dict(self.message, **user(902000, "怎么导入"))))
        await asyncio.sleep(0)
        await self.handler.operatorReply(first)
        await task
        self.crisp.assert_called_once()
        self.assertIn("新站", self.crisp.call_args.args[2]["content"])

    async def test_staff_events_before_topic_creation_and_session_isolation(self):
        event = self.event(0, "切换手机热点试试", 1)
        other = dict(event, session_id="other")
        await self.handler.operatorReply(other)
        await self.handler.operatorReply(event)
        self.assertEqual(self.session["manualUntil"], 600)
        self.clock.monotonic.return_value = 300
        await self.handler.operatorReply(other)
        self.assertEqual(self.handler.PENDING_HANDOFFS["other"]["manualUntil"], 600)
        await self.handler.createSession(dict(self.message, session_id="other", content="你好"))
        await self.handler.operatorReply(other)
        self.assertEqual(self.handler.callbackContext.bot_data["other"]["manualUntil"], 600)

    async def test_live_preemption_and_resolution_use_customer_arrival_order(self):
        task = asyncio.create_task(self.handler.messageForward(dict(self.message, **user(0, "已经解决了"))))
        await asyncio.sleep(0)
        await self.handler.operatorReply(self.event(100, "切换手机热点试试", 1))
        await task
        self.assertEqual(self.session["staffTopic"], "人工网络排查")
        self.clock.monotonic.return_value = 5
        await self.handler.messageForward(dict(self.message, **user(5000, "已经解决了")))
        self.assertEqual(self.session["manualUntil"], 600)
        self.clock.monotonic.return_value = 610
        await self.handler.messageForward(dict(self.message, **user(610000, "还是不行")))
        self.crisp.assert_not_called()
        self.assertEqual(self.session["manualUntil"], 600)
