import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import yaml

from apple_accounts import APPLE_REPLY
from support import route


class BotTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Use the same initialization boundary as the service without opening connections.
        bot = Mock(openai=None)
        bot.config = {
            "conversation": {"mergeDelaySeconds": 0.015},
            "bot": {"groupId": 10}, "crisp": {"website": "site"}, "openai": {"payload": ""},
            "renewalReminder": {"enabled": True},
        }
        socketio = Mock()
        socketio.AsyncClient.return_value.on.return_value = lambda callback: callback
        with patch.dict(sys.modules, {"socketio": socketio, "telegram.ext": Mock()}):
            sys.modules.pop("handler", None)
            import handler
        handler.configure(bot.config, bot.client, bot.openai, bot.changeButton)
        self.handler = handler
        self.crisp = bot.client.website.send_message_in_conversation
        self.telegram = AsyncMock()
        handler.callbackContext = SimpleNamespace(
            bot=self.telegram, bot_data={"session": {"topicId": 20, "messageId": 30, "enableAI": False}}
        )
        self.email = "member@example.com"
        self.active = {"email": self.email, "expired_at": int(time.time()) + 3600}
        self.info = {"contact_email": self.email, "db_profiles": [self.active]}
        self.message = {
            "session_id": "session", "website_id": "site", "fingerprint": 1,
            "type": "text", "content": "苹果id用不了", "user": {"nickname": "visitor"},
        }
        bot.client.website.get_conversation_metas.return_value = {"email": self.email}
        bot.client.website.get_conversation.return_value = {}
        self.load_rules("config.yml")

    def load_rules(self, filename):
        path = Path(__file__).resolve().parents[1] / filename
        self.handler.config["autoreply"] = yaml.safe_load(path.read_text(encoding="utf-8"))["autoreply"]

    async def send(self, content):
        await self.handler.sendMessage(dict(self.message, content=content), self.info)
        return self.crisp.call_args.args[2]["content"], self.telegram.send_message.await_args.args[1]


class ReplyTests(BotTestCase):
    async def test_any_site_with_unexpired_account_suppresses_renewal_reminders(self):
        expired = dict(self.active, site="old", expired_at="2000-01-01", remaining_traffic=0)
        active = dict(self.active, site="mm", email=self.email.upper(), remaining_traffic=0)
        event = dict(self.message, content="麻烦帮我看一下")
        with patch.object(self.handler, "query_user_profiles_across_sites", return_value=[expired, active]):
            await self.handler.messageForward(event)
            await self.handler.sessionDataForward(event)
        self.crisp.assert_not_called()
        self.assertNotIn("renewalReminderSentAt", self.handler.callbackContext.bot_data["session"])

        unrelated = dict(active, email="other-" + self.email)
        with patch.object(self.handler, "query_user_profiles_across_sites", return_value=[expired, unrelated]):
            await self.handler.messageForward(event)
        self.crisp.assert_called_once()
        self.assertIn("套餐已过期", self.crisp.call_args.args[2]["content"])

    async def test_sspanel_renewal_reminder_uses_account_expiry(self):
        cursor = Mock()
        cursor.fetchone.return_value = {
            "email": self.email,
            "expired_at": datetime.now() - timedelta(days=7),
            "account_expired_at": datetime.now() + timedelta(days=24),
        }
        cols = dict.fromkeys(("email", "class_expire", "expire_in"))
        with patch.object(self.handler, "get_table_columns", return_value=cols):
            profile = self.handler.query_metron_user(cursor, {"name": "mm"}, self.email)
        sql = cursor.execute.call_args.args[0]
        self.assertIn("`class_expire` AS `expired_at`", sql)
        self.assertIn("`expire_in` AS `account_expired_at`", sql)

        event = dict(self.message, content="麻烦帮我看一下")
        with patch.object(self.handler, "query_user_profiles_across_sites", return_value=[profile]):
            await self.handler.messageForward(event)
            self.crisp.assert_not_called()

            expired_at = datetime.now().replace(microsecond=0) - timedelta(days=1)
            profile["account_expired_at"] = expired_at
            self.handler.config["renewalReminder"]["message"] = "{site} {reason} {expired_at}"
            await self.handler.messageForward(event)
        self.crisp.assert_called_once()
        self.assertEqual(self.crisp.call_args.args[2]["content"], f"mm 套餐已过期 {expired_at}")

    async def test_missing_sspanel_account_expiry_does_not_use_class_expiry(self):
        profile = dict(self.active, site="mm", expired_at="2000-01-01", remaining_traffic="94.83 GB")
        event = dict(self.message, content="麻烦帮我看一下")
        with patch.object(self.handler, "query_user_profiles_across_sites", return_value=[profile]):
            for value in (None, "", 0, "0000-00-00 00:00:00", "invalid"):
                with self.subTest(account_expiry=value):
                    profile["account_expired_at"] = value
                    await self.handler.messageForward(event)
                    self.crisp.assert_not_called()

    async def test_reminder_prefers_contact_email_over_pasted_email(self):
        wrong_profile = dict(self.active, email="other@example.com", site="mm", expired_at="2000-01-01")
        event = dict(self.message, content="请帮我看一下 other@example.com")
        with patch.object(self.handler, "query_user_profiles_across_sites") as lookup:
            lookup.side_effect = lambda email: [self.active] if email == self.email else [wrong_profile]
            await self.handler.messageForward(event)
            await self.handler.sessionDataForward(event)
            self.assertEqual([call.args[0] for call in lookup.call_args_list], [self.email, self.email])
        self.crisp.assert_not_called()

    def assert_tutorial(self, reply):
        self.assertIsInstance(reply, str)
        for detail in ("付费", "教程", "刷新", "每30分钟自动更新一次"):
            self.assertIn(detail, reply)
        for secret in ("账号：", "密码：", "http://", "https://", "@", "套餐已过期"):
            self.assertNotIn(secret, reply)

    def test_account_requests_work_without_any_legacy_configuration(self):
        phrases = (
            "苹果账号", "我说下载软件需要的外区apple帐号被锁定了我登不上去",
            "三个账号都这样", "你好 那些共享号都用不了了", "这几个号都用不了了",
            "需要一个apple id", "需要苹果ID", "非国区的苹果ID登陆不上", "显示输入appleid密码",
            "提供的苹果账号密码一直登陆不上去", "还有别的账号吗", "還有別的 Ａｐｐｌｅ 帳號嗎？",
            "我登陆不了你们的商店ID", "ios app store账号显示异常", "有没有新的app store 美国账号？",
            "苹果id现在都异常了咋回事", "你们的美区id怎么都用不了", "共享账号",
            "界面没有账号密码呀", "已付费，苹果账号没更新", "有其他账号吗", "苹果账号多久更新",
        )
        for settings in (None, "config.yml", "config.yml.example"):
            if settings:
                self.load_rules(settings)
            rules = self.handler.config["autoreply"] if settings else {}
            self.assertFalse(any(isinstance(rule, dict) for rule in rules.values()))
            for phrase in phrases:
                with self.subTest(settings=settings, phrase=phrase):
                    decision = route(phrase, rules)
                    self.assert_tutorial(decision.content)
                    self.assertFalse(decision.check_renewal)

    @patch("requests.sessions.Session.request")
    async def test_legacy_mapping_never_fetches_or_leaks_in_either_channel(self, request):
        self.handler.config["autoreply"] = {
            "苹果账号|美区ID|Apple ID|登不上|未知错误": {
                "appleShareUrl": "https://example.invalid/private-share",
                "message": "do-not-send",
            },
        }
        self.handler.openai = Mock()
        self.handler.callbackContext.bot_data["session"]["enableAI"] = True
        customer, staff = await self.send("苹果账号")
        self.assertEqual(customer, APPLE_REPLY)
        self.assert_tutorial(customer)
        self.assertIn(customer, staff)
        self.assertNotIn("do-not-send", staff)
        self.assertNotIn("private-share", staff)
        self.assertNotIn("<code>", staff)
        self.assertEqual(self.handler.getKey("苹果账号"), (True, APPLE_REPLY))
        self.handler.openai.chat.completions.create.assert_not_called()
        request.assert_not_called()

    @patch("requests.sessions.Session.request")
    async def test_eligibility_never_replaces_tutorial_with_payment_or_credentials(self, request):
        expired = dict(self.active, expired_at="2000-01-01", remaining_traffic=0, site="old")
        for profiles in ([self.active], [expired], [], [dict(self.active, expired_at=None)]):
            session = self.handler.callbackContext.bot_data["session"]
            session.pop("lastAutoReply", None)
            self.crisp.reset_mock()
            with patch.object(self.handler, "query_user_profiles_across_sites", return_value=profiles):
                await self.handler.messageForward(dict(self.message, content="苹果账号"))
            self.crisp.assert_called_once()
            self.assert_tutorial(self.crisp.call_args.args[2]["content"])
            self.assertNotIn("renewalReminderSentAt", session)
        request.assert_not_called()

    @patch("requests.sessions.Session.request")
    async def test_missing_profile_and_pasted_account_still_get_plain_text(self, request):
        self.handler.callbackContext.bot_data.clear()
        self.telegram.create_forum_topic.return_value.message_thread_id = 20
        with patch.object(self.handler, "query_user_profiles_across_sites", return_value=[]) as lookup:
            await self.handler.messageForward(dict(self.message, content="苹果id用不了 apple@example.org"))
            lookup.assert_called_once_with(self.email)
        self.assert_tutorial(self.crisp.call_args.args[2]["content"])
        request.assert_not_called()

    async def test_same_topic_cooldown_and_paid_follow_up(self):
        await self.send("苹果账号")
        await self.send("Apple ID")
        self.crisp.assert_called_once()
        self.assertIn("未重复发送", self.telegram.send_message.await_args.args[1])
        customer, _ = await self.send("我已经付费了")
        self.assert_tutorial(customer)
        self.assertIn("无需重复购买", customer)
        customer, _ = await self.send("多久更新一次？")
        self.assert_tutorial(customer)
        customer, staff = await self.send("刷新了还是没有")
        self.assertIn("人工跟进", staff)
        self.assertIn("打码", customer)

    def test_specific_requests_and_unrelated_terms_do_not_get_apple_guidance(self):
        for text in ("苹果账号退出不了", "苹果账号需要验证码", "苹果ID登录请求", "买了苹果账号要退款",
                     "订单id是多少", "网站异常", "官网登不上", "支付验证失败", "邮箱验证失败",
                     "我的网站账号都用不了了", "iPhone 怎么用小火箭", "Windows客户端无法安装"):
            with self.subTest(text=text):
                self.assertNotIn("每30分钟", self.handler.getKey(text)[1] or "")
