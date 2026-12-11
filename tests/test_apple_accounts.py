import json
import sys
import unittest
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
        with patch("apple_accounts.random.choice", side_effect=lambda pool: pool[-1]) as choose:
            self.assertEqual(pick_apple_account(share_page(records)), ("second", "b"))
            choose.assert_called_once_with([("first", "a"), ("second", "b")])


class ReplyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Importing the real bot would connect to external services.
        bot = Mock(openai=None)
        bot.config = {"bot": {"groupId": 10}, "crisp": {"website": "site"}, "openai": {"payload": ""}}
        with patch.dict(sys.modules, {"bot": bot, "socketio": Mock(), "telegram.ext": Mock()}):
            import handler
        self.handler = handler
        self.crisp = bot.client.website.send_message_in_conversation
        self.telegram = AsyncMock()
        handler.callbackContext = SimpleNamespace(
            bot=self.telegram, bot_data={"session": {"topicId": 20, "enableAI": False}}
        )
        self.load_rules("config.yml")

    def load_rules(self, filename):
        path = Path(__file__).resolve().parents[1] / filename
        self.handler.config["autoreply"] = yaml.safe_load(path.read_text(encoding="utf-8"))["autoreply"]

    async def send(self, content):
        await self.handler.sendMessage({
            "session_id": "session", "fingerprint": 1, "type": "text", "content": content,
        })
        return self.crisp.call_args.args[2]["content"], self.telegram.send_message.await_args.args[1]

    @patch("apple_accounts.requests.get")
    async def test_only_telegram_topic_gets_credentials(self, get):
        get.return_value.text = share_page([
            {"status": 1, "username": "test@example.com", "password": "A<&B"},
        ])
        for filename in ("config.yml", "config.yml.example"):
            self.load_rules(filename)
            customer, staff = await self.send("你好，苹果账号无法登录 App Store <错误>")
            url = get.call_args.args[0]
            self.assertEqual(customer, f"你好，苹果最近风控严重，登录以下网站的苹果账号，下载小火箭后立即退出\n{url}")
            self.assertIn("&lt;错误&gt;", staff)
            self.assertIn("<code>test@example.com</code>", staff)
            self.assertIn("<code>A&lt;&amp;B</code>", staff)
            call = self.telegram.send_message.await_args
            self.assertEqual((call.args[0], call.kwargs["message_thread_id"]), (10, 20))
        self.assertEqual(get.call_count, 2)
        self.assertEqual(self.crisp.call_count, 2)

    @patch("apple_accounts.requests.get")
    async def test_failure_still_sends_customer_link(self, get):
        get.side_effect = [
            Mock(text=share_page([{"status": 2, "username": "blocked", "password": "unused"}])),
            Mock(text="not a share page"),
            requests.Timeout("timeout"),
        ]
        for hint in ("暂无状态正常", "读取失败", "读取失败"):
            customer, staff = await self.send("验证失败")
            self.assertIn("https://6aefv.sha.cx/", customer)
            self.assertNotIn(hint, customer)
            self.assertIn(hint, staff)
            self.assertNotIn("<code>", staff)

    @patch("apple_accounts.requests.get")
    async def test_other_keywords_do_not_fetch_accounts(self, get):
        customer, staff = await self.send("iPhone 怎么用小火箭")
        self.assertIn("教程", customer)
        self.assertNotIn("苹果账号", staff)
        get.assert_not_called()
