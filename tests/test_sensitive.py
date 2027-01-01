import unittest
from unittest.mock import AsyncMock, Mock, patch

from support import route
from tests.test_apple_accounts import BotTestCase


class SensitiveRoutingTests(unittest.TestCase):
    def test_pasted_values_and_token_links_override_keywords(self):
        for text in (
            "验证码 123 456", "验证码１２３４５６", "验证码\n123456",
            "账号 demo@example.org\n密码 TestOnly123!", "新密码TestOnly123!",
            "demo@example.org\nTestOnly123!", "Apple ID demo@example.org TestOnly123!",
            "demo@example.org\nTestOnly$123\n网站打不开",
            "demo@example.org\r\nTestOnly123!\r\n帮我看看",
            "密码=TestOnly123!", "口令：Example123", "Password: TestOnly123!",
            "订阅链接 https://example.org/sub?token=Example123",
            "https://example.org/api/sub?type=1&ACCESS_TOKEN=Example123 导入失败",
            "https://example.org/link/example123", "https://example.org/auth/reset?code=Example123",
            "clash://install-config?url=https%3A%2F%2Fexample.org%2Fsub%3Ftoken%3DExample123",
        ):
            with self.subTest(text=text):
                reply = route(text, {"密码|导入": "普通话术"})
                self.assertEqual(reply.topic, "敏感资料")
                self.assertTrue(reply.silent)
                self.assertIsNone(reply.content)
                self.assertFalse(reply.check_renewal)

    def test_plain_questions_and_non_secret_contact_details(self):
        for text, topic in (
            ("验证码收不到", "验证码"), ("验证码怎么填", "验证码"),
            ("验证码是4位还是6位", "验证码"), ("网站登录密码错误", "网站密码"),
            ("https://example.org/help?lang=zh", "资料补充"),
            ("注册邮箱是demo@example.org", "资料补充"),
            ("appleid@example.org", "资料补充"),
            ("Apple ID demo@example.org", "苹果账号"),
            ("demo@example.org 付款失败", "支付失败"),
        ):
            with self.subTest(text=text):
                self.assertEqual(route(text, {}).topic, topic)
        self.assertEqual(route("123456", {}, "验证码").topic, "敏感资料")
        self.assertEqual(route("123456", {}, "付款未生效").topic, "资料补充")


class SensitiveDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        # Deliberately exercise the no-match AI path without reading local settings.
        self.handler.config["autoreply"] = {}

    def setUp(self):
        super().setUp()
        self.sessions = self.handler.callbackContext.bot_data
        self.sessions["session"]["enableAI"] = True
        self.handler.openai = Mock()
        self.telegram.create_forum_topic.return_value.message_thread_id = 20
        self.handler.client.website.get_conversation_metas.return_value = {}
        lookup = patch.object(self.handler, "query_user_profiles_across_sites", return_value=[])
        self.lookup = lookup.start()
        self.addCleanup(lookup.stop)

    async def receive(self, text):
        await self.handler.messageForward(dict(self.message, content=text))

    def assert_hidden(self, value):
        self.assertIn("内容已隐藏", self.telegram.send_message.await_args.args[1])
        self.assertNotIn(value, str(self.telegram.mock_calls))
        self.assertNotIn(value, str(self.sessions))
        self.handler.openai.chat.completions.create.assert_not_called()
        self.crisp.assert_not_called()

    async def test_secret_not_sent_to_model_or_telegram(self):
        for text in ("验证码123456", "密码 TestOnly123!", "Password: TestOnly123!",
                     "https://example.org/sub?token=TestOnly123"):
            await self.receive(text)
            self.assert_hidden("123456" if "验证码" in text else "TestOnly123")

    async def test_pasted_address_does_not_replace_session_email_or_become_lookup(self):
        self.sessions["session"]["email"] = self.email
        for text in ("苹果账号 apple@example.org", "Apple ID apple@example.org",
                     "账号 apple@example.org\n密码TestOnly123"):
            await self.receive(text)
            self.assertEqual(self.sessions["session"]["email"], self.email)
            await self.receive("你好")
            self.assertEqual(self.lookup.call_args.args[0], self.email)
        self.assertNotIn("apple@example.org", str(self.lookup.call_args_list))

    async def test_first_message_and_conversation_preview_cannot_seed_private_email(self):
        self.sessions.clear()
        text = "账号 apple@example.org 密码 TestOnly123!"
        self.handler.client.website.get_conversation.return_value = {"last_message": {"content": text}}
        await self.receive(text)
        self.assert_hidden("TestOnly123")
        self.assertNotIn("apple@example.org", str(self.telegram.mock_calls))
        await self.receive("你好")
        self.assertNotIn("apple@example.org", str(self.lookup.call_args_list))
        self.assertFalse(self.sessions["session"]["email"])
        await self.receive("注册邮箱是member@example.org")
        self.assertEqual(self.sessions["session"]["email"], "member@example.org")
        self.assertEqual(self.lookup.call_args.args[0], "member@example.org")

    async def test_pending_operator_context_masks_first_message(self):
        self.sessions.clear()
        await self.handler.operatorReply(dict(self.message, content="密码要改成什么", **{"from": "operator"}))
        await self.receive("TestOnly123!")
        self.assert_hidden("TestOnly123!")

    async def test_operator_context_arriving_during_topic_creation(self):
        self.sessions.clear()

        async def on_create(*args, **kwargs):
            await self.handler.operatorReply(dict(self.message, content="密码要改成什么", **{"from": "operator"}))
            return Mock(message_thread_id=20)

        self.telegram.create_forum_topic = AsyncMock(side_effect=on_create)
        await self.receive("TestOnly123!")
        self.assert_hidden("TestOnly123!")
