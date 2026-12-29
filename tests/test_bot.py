import unittest
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch


@unittest.skipUnless(all(find_spec(name) for name in ("telegram", "crisp_api", "socketio", "openai")),
                     "运行 SDK 集成测试需要安装 requirements.txt")
class BotControlsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import bot
        self.bot = bot
        self.config = {
            "bot": {"groupId": 10},
            "crisp": {"id": "offline", "key": "offline", "website": "site"},
        }
        self.crisp = Mock()
        self.session = {"topicId": 20, "messageId": 30, "enableAI": False}
        self.context = SimpleNamespace(bot_data={"session": self.session})
        self.msg = SimpleNamespace(chat_id=10, message_thread_id=20, message_id=30, text="已收到您的问题")
        self.update = SimpleNamespace(effective_message=self.msg)
        with patch.object(bot, "Crisp", return_value=self.crisp):
            bot.initialize(self.config)

    async def click(self, action):
        query = AsyncMock(message=self.msg, data=f"session,{action}")
        await self.bot.onChange(SimpleNamespace(callback_query=query), self.context)
        return query

    async def test_manual_controls_work_without_a_model_key(self):
        markup = self.bot.changeButton("session", False)
        self.assertEqual([button.callback_data for row in markup.inline_keyboard for button in row],
                         ["session,pause", "session,resume"])
        await self.click("pause")
        self.assertIn("manualUntil", self.session)
        await self.click("resume")
        self.assertNotIn("manualUntil", self.session)
        self.assertFalse(self.session["enableAI"])
        self.crisp.website.send_message_in_conversation.assert_not_called()

    async def test_invalid_or_stale_click_is_ignored(self):
        with patch.object(self.bot, "openai", Mock()):
            await self.click("not-a-boolean")
            self.msg.chat_id = 11
            await self.click("pause")
            self.msg.chat_id = 10
            self.msg.message_id = 29
            await self.click("False")
            self.assertNotIn("manualUntil", self.session)
            self.assertFalse(self.session["enableAI"])

    async def test_text_reply_enters_manual_mode_for_this_thread(self):
        await self.bot.onReply(self.update, self.context)
        send = self.crisp.website.send_message_in_conversation
        send.assert_called_once()
        self.assertEqual(send.call_args.args[:2], ("site", "session"))
        self.assertEqual(send.call_args.args[2]["user"]["nickname"], "人工客服")
        self.assertIn("manualUntil", self.session)

    async def test_resuming_clears_operator_question(self):
        self.msg.text = "请先在新站注册，我给你转移套餐"
        await self.bot.onReply(self.update, self.context)
        self.assertEqual(self.session["staffTopic"], "人工待迁移")
        await self.click("resume")
        self.assertNotIn("staffTopic", self.session)
        self.assertNotIn("manualUntil", self.session)

    async def test_unconfirmed_delivery_does_not_create_a_transfer_request(self):
        self.msg.text = "去新站注册，我给你转移"
        self.msg.reply_text = AsyncMock()
        with patch.object(self.bot, "send_text_to_client", side_effect=TimeoutError()):
            await self.bot.onReply(self.update, self.context)
        self.msg.reply_text.assert_awaited_once()
        self.assertIsNone(self.session["staffTopic"])
        self.assertIn("manualUntil", self.session)

    async def test_password_redaction_stays_on_during_staff_send(self):
        observed = []
        def during_send(*args):
            observed.append(self.bot.handler.decide_reply("TestOnly123!", self.session).topic)
        with patch.object(self.bot, "send_text_to_client", side_effect=during_send):
            for text in ("密码要改成什么", "好的"):
                self.msg.text = text
                await self.bot.onReply(self.update, self.context)
        self.assertEqual(observed, ["敏感资料", "敏感资料"])

    async def test_real_clients_construct_without_external_calls(self):
        # Catch incompatible HTTP clients using the installed packages.
        from openai.resources.models import Models
        from telegram.ext import Application
        from crisp_api import Crisp
        offline = dict(self.config, openai={"apiKey": "offline-test"})
        with patch.object(Crisp, "get", return_value={}), patch.object(Models, "list") as check:
            self.bot.initialize(offline)
            check.assert_called_once()
        self.assertIsNotNone(self.bot.openai)
        self.addCleanup(self.bot.openai.close)
        self.assertIs(self.bot.handler.client, self.bot.client)
        self.assertIsNotNone(Application.builder().token("000:offline").build().job_queue)
        await self.click("False")
        await self.click("False")
        self.assertTrue(self.session["enableAI"])
        await self.click("True")
        self.assertFalse(self.session["enableAI"])
