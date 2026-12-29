"""Synthetic regressions for corrections, recent payments and migration follow-ups."""

import unittest

from support import context_topic, operator_topic, route
from tests.test_apple_accounts import BotTestCase


class FollowUpTests(unittest.TestCase):
    def test_explicit_website_login_wins_over_apple_context(self):
        for text, prior, expected in (
            ("网站登录不了", "苹果账号", "网站登录"),
            ("原网站还是登不上", "商店登录", "网站登录"),
            ("不是苹果账号，是网站登录不了", None, "网站登录"),
            ("官网账号登不上，小火箭已经下载了", None, "网站登录"),
            ("我忘了网站密码，不是苹果账号", "苹果账号", "网站密码"),
        ):
            with self.subTest(text=text):
                reply = route(text, {}, prior)
                self.assertEqual(reply.topic, expected)
                self.assertNotIn("每30分钟", reply.content)
                self.assertFalse(reply.check_renewal)
        for text in ("网站提供的账号登录不上", "不是网站登录不上，是苹果ID登不上", "网站登录不了苹果账号"):
            with self.subTest(text=text):
                self.assertIn("每30分钟", route(text, {}, "苹果账号").content)

    def test_current_entitlement_should_not_prompt_repurchase(self):
        for text in ("已经到账了怎么还是连不上", "昨天购买的会员全部用不了",
                     "我套餐还有一个月才过期，为什么不能用了", "我年费还剩半年，连不上"):
            with self.subTest(text=text):
                result = route(text, {})
                self.assertEqual(result.topic, "连接故障")
                self.assertFalse(result.check_renewal)
        self.assertTrue(route("套餐过期了，节点全超时", {}).check_renewal)
        self.assertTrue(route("活动还有一个月，节点超时", {}).check_renewal)
        self.assertEqual(route("付款还没到账", {}).topic, "付款未生效")

    def test_confirmed_charge_needs_a_human_after_an_order_status_reply(self):
        for text in ("已经扣款了，但是一直没到账", "钱已经扣了，会员还是没到账",
                     "我已经付款过了，还是没到账", "已付款了，怎么还没有到账"):
            with self.subTest(text=text):
                self.assertEqual(route(text, {}).topic, "付款未生效")
                result = route(text, {}, "付款未生效")
                self.assertEqual(result.topic, "到账核实")
                self.assertTrue(result.handoff)
        for text, expected in (("没有扣款", "未扣款"), ("还没到账，想退款", "退款"),
                               ("已经到账了，更新订阅怎么弄", "更新订阅")):
            self.assertEqual(route(text, {}, "付款未生效").topic, expected)

    def test_pending_transfer_survives_greeting_but_not_expiry_or_new_topic(self):
        staff = operator_topic("请先注册新站，我给你转移套餐")
        for greeting in ("问候", "在线咨询"):
            for now in (801, 2000, 100 + 72 * 3600 - 1):
                prior = context_topic(now, greeting, 800, 700, staff)
                self.assertEqual(route("注册好了", {}, prior).topic, "迁移核实")
            self.assertIsNone(context_topic(100 + 72 * 3600, greeting, 800, 700, staff))
        self.assertEqual(context_topic(801, "注册", 800, 700, staff), "注册")
        self.assertEqual(context_topic(801, "问候", 800, 700, "人工已指导"), "问候")

    def test_transfer_confirmation_precedes_generic_registration_and_transfer(self):
        rules = {"注册|转移": "generic"}
        for text in ("注册完了", "注册好了，麻烦帮我转移", "我注册好了，可以转移了",
                     "我已经在新网站注册好了，可以帮我转移套餐了嘛", "已经注册了新网站"):
            with self.subTest(text=text):
                result = route(text, rules, "人工待迁移")
                self.assertEqual(result.topic, "迁移核实")
                self.assertTrue(result.handoff)
                self.assertNotIn("已转移", result.content)
                self.assertNotEqual(route(text, rules).topic, "迁移核实")
        for text in ("还没注册", "我没有注册好，可以转移吗", "无法注册新站", "我注册好了，暂时不要转移"):
            self.assertNotEqual(route(text, rules, "人工待迁移").topic, "迁移核实")
        self.assertEqual(route("已经注册了，想退款", rules, "人工待迁移").topic, "退款")

    def test_missing_old_entitlement_on_new_site(self):
        rules = {"套餐|购买": "generic"}
        for text in ("我在老站买的套餐怎么在新网站没了", "换新网站后原来的套餐没了",
                     "我已经买过了，现在新网站没有套餐"):
            with self.subTest(text=text):
                result = route(text, rules)
                self.assertEqual(result.topic, "原套餐核实")
                self.assertTrue(result.handoff)
                self.assertFalse(result.check_renewal)
        for text in ("新网站怎么购买套餐", "新网站没有套餐可以买怎么办", "老站买的套餐新站可以用吗"):
            self.assertNotEqual(route(text, rules).topic, "原套餐核实")


class FollowUpDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {}

    async def test_repeat_cooldown_does_not_block_paid_order_handoff(self):
        await self.send("付款未到账")
        response, notice = await self.send("已经扣款了，但是一直没到账")
        self.assertIn("请勿重复支付", response)
        self.assertIn("人工跟进", notice)
        self.assertEqual(self.crisp.call_count, 2)
