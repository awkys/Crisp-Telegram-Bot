"""Silent escalation tests with synthetic messages and offline transports."""

import asyncio
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from audit_conversations import audit
from replay import replay_session
from support import route
from tests.test_apple_accounts import BotTestCase
from tests.test_audit import page
from tests.test_replay import user
from turns import plan_turn


class PrivateHandoffTests(unittest.TestCase):
    def test_hidden_details_can_request_staff_without_a_reply(self):
        for text in ("转人工，验证码123456", "验证码123456，请转接到真人客服", "人工客服，密码=Example123!",
                     "请找人工 https://example.org/link/example123"):
            with self.subTest(text=text):
                result = route(text, {"人工": "应被阻止的话术"})
                self.assertEqual(result.topic, "敏感资料")
                self.assertTrue(result.silent)
                self.assertTrue(result.handoff)
                self.assertIsNone(result.content)
        for parts in (["验证码", "123456", "转人工"], ["转人工", "验证码123456"],
                      ["苹果账号 demo@example.org", "Example123!", "请找人工"]):
            decision = plan_turn(parts, {}, {}, 0)
            self.assertEqual(decision.topic, "敏感资料")
            self.assertTrue(decision.silent and decision.handoff)

    def test_negative_requests_and_plain_mentions_stay_pending(self):
        for text in ("不要转人工，验证码123456", "验证码123456，不需要真人客服", "不要转给人工，回复一下，验证码123456",
                     "不用再帮我转人工，验证码123456", "验证码123456是人工发的吗",
                     "验证码123456，需要人工审核吗", "验证码123456"):
            with self.subTest(text=text):
                rows = replay_session([user(0, text), user(5000, "节点超时")], {})
                self.assertEqual([r["outcome"] for r in rows], ["pending", "answered"])
                self.assertEqual(rows[0]["topic"], "敏感资料")
                self.assertNotIn("123456", str(rows))

    def test_immediate_pause_does_not_create_a_fake_reply_or_extend_the_pause(self):
        rows = replay_session([
            user(0, "节点超时"), user(300, "转人工，验证码123456"),
            user(5000, "节点超时"), user(10000, "转人工，验证码123456"),
            user(600300, "节点超时"),
        ], {})
        self.assertEqual([r["outcome"] for r in rows], ["paused", "handoff", "paused", "paused", "answered"])
        self.assertEqual(rows[1]["timestamp"], 300)
        self.assertTrue(rows[1]["handoff"])
        self.assertTrue(all(r["reply"] is None for r in rows[:-1]))
        self.assertNotIn("123456", str(rows))

    def test_audit_distinguishes_silent_handoff_from_sending_a_prompt(self):
        client = Mock()
        client.get.side_effect = [
            page([{"session_id": "one"}]),
            page([user(1000, "转人工，验证码123456", fingerprint=1), user(8000, "节点超时", fingerprint=2)]),
        ]
        report = audit(client, {"crisp": {"website": "site"}},
                       datetime.fromtimestamp(0, timezone.utc), datetime.fromtimestamp(10, timezone.utc))
        batches = report["按会话合并回放"]
        self.assertEqual(batches["转人工"], 1)
        self.assertEqual(batches["静默转人工"], 1)
        self.assertEqual(batches["拟发送答复（含转人工）"], 0)
        self.assertEqual(batches["暂停"], 1)
        individual = report["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(individual["静默转人工"], 1)
        self.assertEqual(individual["规则转人工后暂停"], 1)
        self.assertNotIn("123456", str(report))


class PrivateDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {"人工": "自动回复示例"}

    def setUp(self):
        super().setUp()
        self.session = self.handler.callbackContext.bot_data["session"]
        self.handler.openai = Mock()
        self.session["enableAI"] = True
        self.read = self.handler.client.website.mark_messages_read_in_conversation
        lookup = patch.object(self.handler, "query_user_profiles_across_sites", return_value=[])
        lookup.start()
        self.addCleanup(lookup.stop)

    def event(self, number, content):
        return dict(self.message, content=content, timestamp=number * 100, fingerprint=number)

    def assert_paused_and_hidden(self):
        self.assertIn("manualUntil", self.session)
        self.assertNotIn("123456", str(self.telegram.mock_calls))
        self.assertNotIn("123456", str(self.session))
        self.assertNotIn("lastAutoReply", self.session)
        self.crisp.assert_not_called()
        self.read.assert_not_called()
        self.handler.openai.chat.completions.create.assert_not_called()

    async def test_one_staff_notification_then_no_automatic_reply(self):
        event = self.event(1, "转人工，验证码123456")
        await self.handler.messageForward(event)
        await self.handler.messageForward(event)
        self.telegram.send_message.assert_awaited_once()
        notice = self.telegram.send_message.await_args.args[1]
        self.assertIn("内容已隐藏", notice)
        self.assertIn("客户请求人工", notice)
        await self.handler.messageForward(self.event(2, "节点超时"))
        self.assert_paused_and_hidden()

    async def test_urgent_split_cannot_expose_the_code_or_send_a_response(self):
        events = [self.event(1, "验证码"), self.event(2, "123456，转人工")]
        await asyncio.gather(*(self.handler.messageForward(event) for event in events))
        self.assert_paused_and_hidden()
        for call in self.telegram.send_message.await_args_list:
            self.assertIn("内容已隐藏", call.args[1])

    async def test_notification_retry_cannot_replay_the_handoff(self):
        event = self.event(1, "转人工，验证码123456")
        self.telegram.send_message.side_effect = [TimeoutError(), None]
        with self.assertRaises(TimeoutError):
            await self.handler.messageForward(event)
        original_deadline = self.session["manualUntil"]
        await self.handler.messageForward(event)
        self.assertEqual(self.session["manualUntil"], original_deadline)
        self.assert_paused_and_hidden()
