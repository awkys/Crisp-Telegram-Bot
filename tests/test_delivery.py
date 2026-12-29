import asyncio
from unittest.mock import Mock, patch

from tests.test_apple_accounts import BotTestCase


class DeliveryTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.message.update(timestamp=1000, content="界面没有账号密码呀")
        self.session = self.handler.callbackContext.bot_data["session"]
        self.website = self.handler.client.website
        self.read = self.website.mark_messages_read_in_conversation
        profile = patch.object(self.handler, "query_user_profiles_across_sites", return_value=[self.active])
        self.lookup = profile.start()
        self.addCleanup(profile.stop)

    def event(self, number, text):
        return dict(self.message, timestamp=1000 + number, fingerprint=number, content=text)

    async def test_simultaneous_first_messages_share_one_topic_and_keep_order(self):
        self.handler.callbackContext.bot_data.clear()
        self.telegram.create_forum_topic.return_value.message_thread_id = 20
        first = self.event(1, "界面没有账号密码呀")
        second = self.event(2, "已经买了")
        third = self.event(3, "刷新了还是没有")
        await asyncio.gather(*(self.handler.messageForward(data) for data in [first, first, second, third]))
        self.telegram.create_forum_topic.assert_awaited_once()
        self.assertEqual(self.lookup.call_count, 1)
        self.assertEqual(self.telegram.send_message.await_count, 2)  # header + one complete transcript
        transcript = self.telegram.send_message.await_args.args[1]
        self.assertIn("界面没有账号密码呀\n已经买了\n刷新了还是没有", transcript)
        self.assertIn("人工跟进", transcript)
        replies = [call.args[2]["content"] for call in self.crisp.call_args_list]
        self.assertEqual(len(replies), 1)
        self.assertIn("工作人员", replies[0])
        self.read.assert_not_called()
        self.assertEqual(len(self.handler.SESSION_LOCKS), 0)

    async def test_new_message_in_another_session_not_blocked_by_slow_lookup(self):
        slow = asyncio.Event()
        release = asyncio.Event()
        original = self.telegram.edit_message_text

        async def hold(*args, **kwargs):
            if args[2] == 30:
                slow.set()
                await release.wait()
            return await original(*args, **kwargs)

        self.telegram.edit_message_text = hold
        other = dict(self.session, topicId=22, messageId=31)
        self.handler.callbackContext.bot_data["other"] = other
        task = asyncio.create_task(self.handler.messageForward(self.message))
        await asyncio.wait_for(slow.wait(), 2)
        try:
            await asyncio.wait_for(self.handler.messageForward(dict(self.message, session_id="other")), 2)
            self.assertEqual(self.crisp.call_args.args[1], "other")
            await self.handler.operatorReply(dict(self.message, **{"from": "operator"}))
        finally:
            release.set()
            await task
        self.crisp.assert_called_once()
        self.assertEqual(self.telegram.send_message.await_count, 2)

    async def test_notification_retry_does_not_repeat_crisp_response(self):
        self.telegram.send_message.side_effect = [TimeoutError(), None]
        with self.assertRaises(TimeoutError):
            await self.handler.messageForward(self.message)
        self.read.assert_not_called()
        await self.handler.messageForward(self.message)
        await self.handler.messageForward(self.message)
        self.crisp.assert_called_once()
        self.read.assert_called_once()
        self.assertEqual(self.telegram.send_message.await_count, 2)
        self.assertIn("仅补发", self.telegram.send_message.await_args.args[1])

    async def test_crisp_read_failure_cannot_swallow_a_notification(self):
        self.read.side_effect = TimeoutError()
        with self.assertLogs(level="WARNING"):
            await self.handler.messageForward(self.message)
        await self.handler.messageForward(self.message)
        self.crisp.assert_called_once()
        self.telegram.send_message.assert_awaited_once()

    @patch("requests.sessions.Session.request")
    async def test_profile_outage_preserves_tutorial_and_forwarding(self, get):
        self.website.get_conversation_metas.side_effect = TimeoutError()
        with self.assertLogs(level="WARNING"):
            await self.handler.messageForward(self.event(1, "苹果账号"))
        get.assert_not_called()
        self.crisp.assert_called_once()
        self.telegram.send_message.assert_awaited_once()
        self.assertIn("刷新教程页面", self.crisp.call_args.args[2]["content"])
        self.assertIn("每30分钟自动更新一次", self.telegram.send_message.await_args.args[1])

    async def test_image_question_uses_recent_image_without_storing_url(self):
        event = dict(self.message, type="file", content={"type": "image/png", "url": "private-url"})
        await self.handler.messageForward(event)
        await self.handler.messageForward(self.event(2, "这是怎么了？"))
        self.assertIn("已收到截图", self.crisp.call_args.args[2]["content"])
        self.assertIn("manualUntil", self.session)
        self.assertNotIn("private-url", str(self.session))
        self.assertNotIn("这是怎么了", str(self.session))

    async def test_no_model_for_thanks_and_no_renewal_after_payment(self):
        self.lookup.return_value = [dict(self.active, expired_at="2001-01-01")]
        self.handler.openai = Mock()
        self.session["enableAI"] = True
        for number, text in enumerate(["我已经续费了", "连接超时", "好的，谢谢！"]):
            await self.handler.messageForward(self.event(number, text))
        self.assertEqual(self.crisp.call_count, 2)
        self.assertIn("测试延迟", self.crisp.call_args.args[2]["content"])
        self.assertNotIn("renewalReminderSentAt", self.session)
        self.handler.openai.chat.completions.create.assert_not_called()
        self.assertEqual(self.telegram.send_message.await_count, 3)

    async def test_non_image_attachment_remains_unread(self):
        await self.handler.messageForward(dict(self.message, type="audio", content={}))
        self.assertIn("Crisp", self.telegram.send_message.await_args.args[1])
        self.read.assert_not_called()
        self.crisp.assert_not_called()

    async def test_unmatched_private_data_not_sent_to_model(self):
        self.handler.openai = Mock()
        self.session["enableAI"] = True
        for number, text in enumerate(["member@example.com", "https://example.org/private", "456123", "密码：example"]):
            await self.handler.messageForward(self.event(number, text))
        self.handler.openai.chat.completions.create.assert_not_called()
        self.assertEqual(self.telegram.send_message.await_count, 4)

    async def test_operator_request_retains_only_category_and_handles_delayed_confirmation(self):
        event = dict(self.message, content="先去示例网站注册，我给你转移套餐", **{"from": "operator"})
        await self.handler.operatorReply(event)
        self.assertEqual(self.session["staffTopic"], "人工待迁移")
        self.assertNotIn("示例网站", str(self.session))
        await self.handler.messageForward(self.event(1, "注册了"))
        self.crisp.assert_not_called()
        self.session["manualUntil"] = self.handler.time.monotonic() - 60 * 3600
        await self.handler.messageForward(self.event(2, "我注册成功了"))
        self.crisp.assert_called_once()
        self.assertIn("核对新站注册", self.crisp.call_args.args[2]["content"])
        self.assertIsNone(self.session["staffTopic"])
        self.assertIn("人工跟进", self.telegram.send_message.await_args.args[1])
        await self.handler.messageForward(self.event(3, "现在呢"))
        self.crisp.assert_called_once()

    async def test_sensitive_supplement_is_not_repeated_to_telegram_or_ai(self):
        self.session["enableAI"] = True
        self.handler.openai = Mock()
        secret = "ExampleOnly123"
        await self.handler.messageForward(self.event(1, "新密码：" + secret))
        await self.handler.operatorReply(dict(self.message, content="密码要改成什么", **{"from": "operator"}))
        await self.handler.messageForward(self.event(2, secret))
        self.session["manualUntil"] = self.handler.time.monotonic() - 3600
        await self.handler.messageForward(self.event(3, secret))
        self.assertEqual(self.telegram.send_message.await_count, 3)
        for call in self.telegram.send_message.await_args_list:
            self.assertNotIn(secret, call.args[1])
            self.assertIn("内容已隐藏", call.args[1])
        self.handler.openai.chat.completions.create.assert_not_called()
        self.crisp.assert_not_called()
        self.assertNotIn(secret, str(self.session))

    async def test_troubleshooting_clarification_keeps_the_next_step(self):
        for number, text in enumerate(("他为什么下载这么慢", "啥", "我说这个APP下载的")):
            await self.handler.messageForward(self.event(number + 1, text))
        self.assertIn("安装包下载慢", self.crisp.call_args.args[2]["content"])

    async def test_failed_handoff_acknowledgment_still_leaves_message_for_staff(self):
        self.crisp.side_effect = TimeoutError()
        with self.assertLogs(level="WARNING"):
            await self.handler.messageForward(self.event(1, "转人工"))
        self.assertIn("manualUntil", self.session)
        self.read.assert_not_called()
        self.telegram.send_message.assert_awaited_once()
