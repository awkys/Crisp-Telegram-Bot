"""Synthetic account-access conversations with no external clients or real data."""

import unittest

from support import route
from tests.test_apple_accounts import BotTestCase


class StoreContextTests(unittest.TestCase):
    rules = {"登录|错误|密码|购买": "通用回复"}

    def test_download_account_errors_after_payment(self):
        for question in ("苹果账号", "看不到下载账号"):
            first = route(question, self.rules)
            paid = route("已付费", self.rules, first.topic)
            self.assertEqual(paid.topic, "购买后查看")
            for error in ("密码错误", "提示账号或密码不正确", "显示账号被锁定了", "登录不了"):
                with self.subTest(question=question, error=error):
                    reply = route(error, self.rules, paid.topic)
                    self.assertEqual(reply.topic, "商店登录")
                    self.assertFalse(reply.check_renewal)
                    for detail in ("付费", "刷新", "iOS 教程", "每30分钟自动更新一次", "App Store"):
                        self.assertIn(detail, reply.content)
                    for forbidden in ("忘记密码", "密码：", "账号：", "@", "http"):
                        self.assertNotIn(forbidden, reply.content)
                    again = route("因此无法登录", self.rules, reply.topic)
                    self.assertEqual(again.topic, "商店复查")
                    self.assertTrue(again.handoff)
                    self.assertIn("打码", again.content)

    def test_ambiguous_login_needs_a_page_before_store_guidance(self):
        for error in ("显示账号被锁定了", "密码不对"):
            with self.subTest(error=error):
                initial = route(error, self.rules, "更新订阅")
                self.assertEqual(initial.topic, "登录排查")
                self.assertNotIn("每30分钟", initial.content)
                self.assertEqual(route("原网站登录不了", self.rules, initial.topic).topic, "网站登录")
                self.assertEqual(route("是我自己的 Apple ID", self.rules, initial.topic).topic, "个人苹果账号")
                self.assertEqual(route("是教程里面的账号", self.rules, initial.topic).topic, "商店登录")
                repeated = route("因此无法登录", self.rules, initial.topic)
                self.assertTrue(repeated.handoff)
                self.assertNotIn("每30分钟", repeated.content)

    def test_explicit_account_and_priority_override_prior_store_failure(self):
        for text, expected in (
            ("原网站密码不对", "网站密码"),
            ("网站账号被锁定了", "网站登录"),
            ("我自己的 Apple ID 登不上", "个人苹果账号"),
            ("邮箱密码不正确", "网站密码"),
            ("想退款", "退款"),
            ("不小心登录了 iCloud", "误登系统账号"),
            ("商店要求验证码", "验证码"),
        ):
            with self.subTest(text=text):
                reply = route(text, self.rules, "商店登录")
                self.assertEqual(reply.topic, expected)
                self.assertNotIn("每30分钟", reply.content)
        self.assertEqual(route("密码不对", self.rules, "网站登录").topic, "网站密码")
        self.assertTrue(route("密码：TestOnly123!", self.rules, "商店登录").silent)

    def test_explicit_download_error_before_or_after_account_instructions(self):
        for text in ("教程里的账号密码错误", "下载账号密码错了", "苹果ID被锁定了", "共享账号登不上"):
            with self.subTest(text=text):
                self.assertEqual(route(text, self.rules).topic, "商店登录")
                self.assertEqual(route(text, self.rules, "苹果账号").topic, "商店登录")
                self.assertTrue(route(text, self.rules, "商店登录").handoff)


class StoreDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {}

    async def test_repeated_login_failure_is_not_silenced_by_cooldown(self):
        await self.send("苹果账号")
        await self.send("密码不对")
        reply, staff = await self.send("因此无法登录")
        self.assertEqual(self.crisp.call_count, 3)
        self.assertIn("打码", reply)
        self.assertIn("人工跟进", staff)
