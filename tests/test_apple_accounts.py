import json
import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import requests
import yaml

from apple_accounts import pick_apple_account


def share_page(records):
    return f"<script>ad='{json.dumps(records)}';render(ad);</script>"


class AppleAccountTests(unittest.TestCase):
    def test_only_complete_normal_accounts_enter_draw(self):
        records = [
            {"status": status, "username": "other", "password": "unused"}
            for status in (0, 2, 3, None, True, "不正常")
        ] + [
            {"status": 1, "username": "missing-password"},
            {"status": 1, "username": " ", "password": "unused"},
            {"status": 1, "username": "first", "password": "a"},
            {"status": "1", "username": "second", "password": "b"},
        ]
        pages = (
            share_page(records),
            f'<script type="application/json" id="payload">{json.dumps(records)}</script>',
        )
        for page in pages:
            with patch("apple_accounts.random.choice", side_effect=lambda pool: pool[-1]) as choose:
                self.assertEqual(pick_apple_account(page), ("second", "b"))
                choose.assert_called_once_with([("first", "a"), ("second", "b")])


class BotTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Use the same initialization boundary as the service without opening connections.
        bot = Mock(openai=None)
        bot.config = {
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
    @patch("apple_accounts.requests.get")
    async def test_expired_customer_only_receives_existing_renewal_reminder(self, get):
        expired = dict(self.active, expired_at=int(time.time()) - 3600, remaining_traffic=0)
        self.handler.openai = Mock()
        self.handler.callbackContext.bot_data["session"]["enableAI"] = True
        with patch.object(self.handler, "query_user_profiles_across_sites", return_value=[expired]) as lookup:
            await self.handler.messageForward(self.message)
            await self.handler.messageForward(self.message)  # reminder cooldown
            self.assertEqual(lookup.call_count, 2)
        self.crisp.assert_called_once()
        reminder = self.crisp.call_args.args[2]["content"]
        self.assertIn("套餐已过期、流量已用完", reminder)
        self.assertNotIn("sha.cx", reminder)
        self.assertNotIn("密码", reminder)
        self.assertIn("未发送苹果账号", self.telegram.send_message.await_args.args[1])
        self.handler.openai.chat.completions.create.assert_not_called()
        get.assert_not_called()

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

    @patch("apple_accounts.requests.get")
    async def test_no_verified_expiry_never_fetches_or_sends(self, get):
        for value in (None, "", 0, int(time.time()), "0000-00-00", "not a date", 10**30):
            self.info["db_profiles"] = [dict(self.active, expired_at=value)]
            await self.handler.sendMessage(self.message, self.info)
        await self.handler.sendMessage(self.message)
        await self.handler.sendMessage(self.message, dict(self.info, db_profiles=[]))
        await self.handler.sendMessage(self.message, dict(self.info, contact_email="", db_profiles=[self.active]))
        await self.handler.sendMessage(self.message, dict(self.info, db_profiles=[
            dict(self.active, email="other-" + self.email),
        ]))
        await self.handler.sendMessage(self.message, dict(self.info, db_profiles=[
            dict(self.active, site="mm", account_expired_at=None),
        ]))
        get.assert_not_called()
        self.crisp.assert_not_called()

    @patch("apple_accounts.requests.get")
    async def test_message_email_and_crisp_fields_cannot_grant_access(self, get):
        self.handler.client.website.get_conversation_metas.return_value = {
            "email": "expired@example.com", "data": {"ExpiredAt": self.active["expired_at"]},
        }
        with patch.object(self.handler, "query_user_profiles_across_sites", side_effect=[[self.active], []]) as lookup:
            await self.handler.messageForward(dict(self.message, content=f"苹果id用不了 {self.email}"))
            await self.handler.messageForward(self.message)
            self.assertEqual([call.args[0] for call in lookup.call_args_list], ["expired@example.com"] * 2)
        get.assert_not_called()
        self.crisp.assert_not_called()

    @patch("apple_accounts.requests.get")
    async def test_new_session_uses_contact_instead_of_pasted_apple_id(self, get):
        self.handler.callbackContext.bot_data.clear()
        self.telegram.create_forum_topic.return_value.message_thread_id = 20
        get.return_value.text = share_page([{"status": 1, "username": "demo", "password": "example"}])
        with patch.object(self.handler, "query_user_profiles_across_sites", return_value=[self.active]) as lookup:
            await self.handler.messageForward(dict(self.message, content="苹果id用不了 apple@example.com"))
            lookup.assert_called_once_with(self.email)
        get.assert_called_once()
        self.assertIn("账号：demo", self.crisp.call_args.args[2]["content"])

    @patch("apple_accounts.requests.get")
    async def test_fresh_lookup_allows_renewal_but_never_reuses_previous_access(self, get):
        self.handler.config["renewalReminder"]["enabled"] = False
        get.return_value.text = share_page([{"status": 1, "username": "demo", "password": "example"}])
        expired = dict(self.active, expired_at="2000-01-01")
        active = dict(self.active, email=self.email.upper(), expired_at=self.active["expired_at"] * 1000,
                      remaining_traffic=0)
        with patch.object(self.handler, "query_user_profiles_across_sites", side_effect=[
            [expired], [expired, active], [],
        ]) as lookup:
            for expected in (0, 1, 1):
                await self.handler.messageForward(self.message)
                self.assertEqual(get.call_count, expected)
                self.assertEqual(self.crisp.call_count, expected)
            self.assertEqual(lookup.call_count, 3)
        self.assertIn("账号：demo", self.crisp.call_args.args[2]["content"])

    @patch("apple_accounts.requests.get")
    async def test_expiry_during_fetch_suppresses_both_previews(self, get):
        deadline = datetime.now(timezone.utc) + timedelta(seconds=1)
        self.active["expired_at"] = deadline.isoformat()
        get.return_value.text = share_page([{"status": 1, "username": "demo", "password": "example"}])
        before = deadline.astimezone().replace(tzinfo=None) - timedelta(seconds=1)
        class Clock(datetime):
            now = Mock(side_effect=[before, before + timedelta(seconds=1)])

        with patch.object(self.handler, "datetime", Clock):
            await self.handler.sendMessage(self.message, self.info)
        get.assert_called_once()
        self.crisp.assert_not_called()
        self.assertNotIn("密码", self.telegram.send_message.await_args.args[1])

    @patch("apple_accounts.requests.get")
    @patch("apple_accounts.random.choice", side_effect=lambda pool: pool[-1])
    async def test_customer_and_telegram_get_the_same_single_account(self, choose, get):
        get.return_value.text = share_page([
            {"status": 1, "username": "other@example.com", "password": "other-password"},
            {"status": 1, "username": "test@example.com", "password": "A<&B"},
            {"status": 2, "username": "blocked@example.com", "password": "blocked-password"},
        ])
        for filename in ("config.yml", "config.yml.example"):
            self.load_rules(filename)
            customer, staff = await self.send("你们的美区id怎么都用不了")
            self.assertEqual(customer, (
                "你好，苹果最近风控严重，请仅在 App Store 登录以下苹果账号，下载小火箭后立即退出。\n\n"
                "账号：test@example.com\n密码：A<&B"
            ))
            self.assertNotIn(get.call_args.args[0], staff)
            self.assertNotIn("仅客服可见", staff)
            self.assertEqual(staff.count("test@example.com"), 1)
            self.assertIn("<code>test@example.com</code>", staff)
            self.assertIn("<code>A&lt;&amp;B</code>", staff)
            call = self.telegram.send_message.await_args
            self.assertEqual((call.args[0], call.kwargs["message_thread_id"]), (10, 20))
        self.assertEqual(get.call_count, 2)
        self.assertEqual(choose.call_count, 2)
        self.assertEqual(self.crisp.call_count, 2)

    @patch("apple_accounts.requests.get")
    async def test_existing_server_wording_and_special_characters(self, get):
        rule = self.handler.getKey("苹果账号")[1]
        rule["message"] = "你好，苹果最近风控严重，登录以下网站的苹果账号，下载小火箭后立即退出"
        get.return_value.text = share_page([
            {"status": 1, "username": "user@example.com", "password": "a&b"},
        ])
        customer, staff = await self.send("你好，苹果账号无法登录 App Store <错误>")
        self.assertNotIn("网站", customer)
        self.assertNotIn("https://", customer)
        self.assertIn("账号：user@example.com\n密码：a&b", customer)
        self.assertIn("&lt;错误&gt;", staff)

    @patch("apple_accounts.requests.get")
    async def test_failure_does_not_disclose_link_or_invalid_credentials(self, get):
        get.side_effect = [
            Mock(text=share_page([{"status": 2, "username": "blocked", "password": "unused"}])),
            Mock(text=share_page([])),
            Mock(text="not a share page"),
            requests.Timeout("timeout"),
            Mock(raise_for_status=Mock(side_effect=requests.HTTPError("bad status"))),
        ]
        for hint in ("暂无状态正常", "暂无状态正常", "读取失败", "读取失败", "读取失败"):
            customer, staff = await self.send("验证失败")
            self.assertIn("稍后再试", customer)
            self.assertNotIn("https://", customer)
            self.assertNotIn("blocked", customer)
            self.assertNotIn("密码", customer)
            self.assertNotIn(hint, customer)
            self.assertIn(hint, staff)
            self.assertNotIn("<code>", staff)

    @patch("apple_accounts.requests.get")
    async def test_other_keywords_do_not_fetch_accounts(self, get):
        for phrase in ("iPhone 怎么用小火箭", "iPhone 在 App Store 怎么安装小火箭"):
            customer, staff = await self.send(phrase)
            self.assertIn("教程", customer)
            self.assertNotIn("苹果账号", staff)
        get.assert_not_called()

    @patch("apple_accounts.requests.get")
    async def test_reported_apple_phrases_reply_for_active_subscriptions(self, get):
        phrases = (
            "我说下载软件需要的外区apple帐号被锁定了我登不上去",
            "三个账号都这样",
            "你好 那些共享号都用不了了",
            "这几个号都用不了了",
            "需要一个apple id",
            "需要苹果ID",
            "非国区的苹果ID登陆不上",
            "显示输入appleid密码",
            "提供的苹果账号密码一直登陆不上去",
            "还有别的账号吗",
            "验证失败",
            "您好，验证失败！",
            "還有別的 Ａｐｐｌｅ 帳號嗎？",
            "我登陆不了你们的商店ID",
            "ios app store账号显示异常",
            "有没有新的app store 美国账号？",
            "苹果id现在都异常了咋回事",
        )
        get.return_value.text = share_page([{"status": 1, "username": "demo", "password": "example"}])
        active_mm = dict(self.active, site="mm", expired_at="2000-01-01",
                         account_expired_at=self.active["expired_at"])
        expired_mm = dict(self.active, site="mm", account_expired_at="2000-01-01")
        self.handler.config["renewalReminder"]["enabled"] = False
        with patch.object(self.handler, "query_user_profiles_across_sites") as lookup:
            for filename in ("config.yml", "config.yml.example"):
                self.load_rules(filename)
                for phrase in phrases:
                    with self.subTest(config=filename, phrase=phrase):
                        event = dict(self.message, content=phrase)
                        self.crisp.reset_mock()
                        get.reset_mock()
                        lookup.return_value = [active_mm]
                        await self.handler.messageForward(event)
                        get.assert_called_once()
                        self.crisp.assert_called_once()
                        reply = self.crisp.call_args.args[2]["content"]
                        self.assertIn("账号：demo\n密码：example", reply)

                        self.crisp.reset_mock()
                        get.reset_mock()
                        lookup.return_value = [expired_mm]
                        await self.handler.messageForward(event)
                        get.assert_not_called()
                        self.crisp.assert_not_called()

    def test_ambiguous_old_rules_require_apple_context(self):
        rules = self.handler.config["autoreply"]
        apple_rule = self.handler.getKey("苹果账号")[1]
        rules["锁定|登不|id|被锁|中国区|禁用|失效|登陆|备用|异常"] = apple_rule
        for message in ("订单id是多少", "网站异常", "官网登不上", "支付验证失败", "邮箱验证失败",
                        "你好，邮箱验证失败", "我的网站账号都用不了了"):
            self.assertIsNot(self.handler.getKey(message)[1], apple_rule, message)
        for message in ("美区Id用不了", "验证失败", "App Store 出现未知错误", "APPLE ID 被锁"):
            self.assertIs(self.handler.getKey(message)[1], apple_rule, message)
