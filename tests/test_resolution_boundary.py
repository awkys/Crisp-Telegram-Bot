"""An explicit resolution can close one issue and open another in a single burst."""

import unittest
from unittest.mock import AsyncMock, Mock, patch

from dialogue import context_summary
from replay import replay_session
from tests.test_apple_accounts import BotTestCase
from tests.test_replay import user


class ResolutionReplayTests(unittest.TestCase):
    def test_resolved_issue_cannot_suppress_or_escalate_the_new_question(self):
        for question in ("电脑连接不上", "电脑还是连不上"):
            with self.subTest(question=question):
                rows = replay_session([
                    user(0, "节点超时"), user(5000, "苹果手机"), user(10000, "已经重启了"),
                    user(15000, "好了谢谢"), user(15200, question), user(20000, question),
                ], {})
                new = rows[3]
                self.assertEqual(new["indices"], [3, 4])
                self.assertEqual(new["outcome"], "answered")
                self.assertFalse(new["repeat"])
                self.assertEqual(new["summary"], "当前步骤 连接故障")
                self.assertEqual(new["reply"], rows[0]["reply"])
                self.assertEqual(rows[4]["outcome"], "handoff" if "还是" in question else "handled")

    def test_last_resolution_separates_the_attempts_in_a_handoff(self):
        parts = ["苹果手机", "换了热点", "好了谢谢", "安卓手机", "已重启了", "恢复正常了",
                 "Windows 节点超时", "更新了订阅", "还是不行"]
        row, = replay_session([user(i * 200, part) for i, part in enumerate(parts)], {}, max_count=10)
        self.assertTrue(row["handoff"])
        self.assertIn("设备 Windows", row["summary"])
        self.assertIn("更新订阅", row["summary"])
        self.assertNotIn("重启", row["summary"])
        self.assertNotIn("换网", row["summary"])

    def test_resolution_stops_consecutive_misses_but_plain_thanks_does_not(self):
        for boundary, expected in (("好了谢谢", "pending"), ("谢谢", "handoff")):
            with self.subTest(boundary=boundary):
                rows = replay_session([
                    user(0, "想咨询一件特殊的事"), user(5000, boundary), user(5200, "另外想咨询个事"),
                ], {})
                self.assertEqual(rows[-1]["outcome"], expected)


class ResolutionDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {}

    def setUp(self):
        super().setUp()
        self.session = self.handler.callbackContext.bot_data["session"]
        self.read = self.handler.client.website.mark_messages_read_in_conversation
        lookup = patch.object(self.handler, "query_user_profiles_across_sites", return_value=[self.active])
        lookup.start()
        self.addCleanup(lookup.stop)

    async def batch(self, first, *texts):
        events = [dict(self.message, timestamp=i * 200, fingerprint=i, content=text)
                  for i, text in enumerate(texts, start=first)]
        await self.handler.deliver_batch(events)

    async def test_full_notification_and_new_cooldown_survive_retries(self):
        await self.batch(1, "节点超时")
        await self.batch(2, "苹果手机")
        await self.batch(3, "已经重启了")
        await self.batch(4, "好了谢谢", "电脑连接不上")
        self.assertEqual(self.crisp.call_count, 4)
        self.assertEqual(context_summary(self.session, self.handler.time.monotonic()), "当前步骤 连接故障")
        self.assertIn("好了谢谢\n电脑连接不上", self.telegram.send_message.await_args.args[1])
        self.assertEqual(self.read.call_args.args[2]["fingerprints"], [4, 5])
        await self.batch(4, "好了谢谢", "电脑连接不上")
        await self.batch(6, "电脑连接不上")
        self.assertEqual(self.crisp.call_count, 4)
        self.assertIn("未重复发送", self.telegram.send_message.await_args.args[1])

    async def test_only_the_active_question_reaches_the_model(self):
        await self.batch(1, "苹果手机节点超时")
        self.handler.openai = Mock()
        self.session["enableAI"] = True
        with patch.object(self.handler, "_ask_model", new=AsyncMock(return_value="请说明出现提示的页面。")) as ask:
            await self.batch(2, "移动", "已经重启了", "好了谢谢", "想咨询一件特殊的事")
            ask.assert_awaited_once_with("想咨询一件特殊的事", "")

    async def test_sensitive_prefix_masks_the_whole_batch_and_blocks_delivery(self):
        await self.batch(1, "验证码", "123456", "好了谢谢", "电脑连接不上")
        self.assertIn("内容已隐藏", self.telegram.send_message.await_args.args[1])
        self.assertNotIn("123456", str(self.telegram.mock_calls))
        self.crisp.assert_not_called()
        self.read.assert_not_called()

    async def test_a_cancelled_batch_cannot_clear_an_existing_issue(self):
        await self.batch(1, "苹果手机节点超时")
        previous = self.session["dialogue"]
        events = [dict(self.message, timestamp=i, fingerprint=i, content=text, _hold=True)
                  for i, text in enumerate(("好了谢谢", "电脑连接不上"), start=2)]
        await self.handler.deliver_batch(events)
        self.assertEqual(self.session["dialogue"], previous)
        self.crisp.assert_called_once()
        self.read.assert_called_once()
