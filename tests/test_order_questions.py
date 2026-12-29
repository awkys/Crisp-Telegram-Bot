"""Offline regressions for locating an order and understanding plan terms."""

import unittest

from support import route


class OrderQuestionsTests(unittest.TestCase):
    rules = {"价格|套餐|月付|购买|速率": "价格回复", "支付|付款|订单": "支付回复"}

    def test_existing_order_can_be_located_without_guessing_a_site(self):
        for text in ("这是我的付款截图，麻烦看一下这是哪个加速器", "忘了在哪个站买",
                     "不记得以前在哪家网站买的了", "这个订单属于哪个网站",
                     "我买了套餐但忘了原网站", "忘了购买的网站了"):
            with self.subTest(text=text):
                reply = route(text, self.rules, recent_image=True)
                self.assertEqual(reply.topic, "订单归属")
                self.assertTrue(reply.handoff)
                self.assertFalse(reply.check_renewal)
                for clue in ("订单邮件", "商户名称", "打码", "末几位", "请勿发送支付凭证"):
                    self.assertIn(clue, reply.content)
                self.assertNotIn("http", reply.content)
                self.assertNotIn("请发", reply.content)

    def test_short_site_question_requires_previous_order(self):
        for text in ("这是哪个加速器", "请问是哪个网站呢"):
            self.assertEqual(route(text, self.rules, "已购买").topic, "订单归属")
            self.assertNotEqual(route(text, self.rules).topic, "订单归属")
        for text in ("哪个站可以买套餐", "在哪个网站购买", "哪个网站买的比较划算", "忘了之前那个网址了"):
            self.assertNotEqual(route(text, self.rules).topic, "订单归属")

    def test_direct_requests_override_order_identity(self):
        for text, expected in (
            ("我忘了在哪个网站买的，要退款", "退款"),
            ("付款没到账，这笔订单属于哪个网站", "付款未生效"),
            ("忘了在哪个站买，网站密码也忘了", "网站密码"),
            ("订单属于哪个网站，能开发票吗", "订单凭证"),
        ):
            with self.subTest(text=text):
                self.assertEqual(route(text, self.rules).topic, expected)

    def test_monthly_period_is_distinct_from_traffic_reset(self):
        for text in ("买一个月的是按时间还是自然月", "月付是从购买当天开始算吗", "月卡是月底到期吗",
                     "订购一个月，是按30天算吗", "我买了一个月，按自然月清零吗"):
            with self.subTest(text=text):
                reply = route(text, self.rules)
                self.assertEqual(reply.topic, "月付周期")
                for field in ("套餐说明", "生效日", "到期日", "流量重置日"):
                    self.assertIn(field, reply.content)
                self.assertNotRegex(reply.content, r"30天|31天|每月一号")
        self.assertEqual(route("是按自然月吗", self.rules, "套餐咨询").topic, "月付周期")
        self.assertNotEqual(route("买一个月多少钱", self.rules).topic, "月付周期")
        self.assertEqual(route("月付续费后流量没重置", self.rules).topic, "续费后流量")

    def test_plan_speed_is_not_quota_price_or_latency(self):
        for text in ("中级套餐速率多少？", "会员带宽上限是多少", "月卡限速几兆", "这个套餐网速多快"):
            with self.subTest(text=text):
                reply = route(text, self.rules)
                self.assertEqual(reply.topic, "套餐速率")
                for field in ("对应网站", "套餐详情", "Mbps", "GB", "流量"):
                    self.assertIn(field, reply.content)
                self.assertNotRegex(reply.content, r"\d")
        self.assertEqual(route("速率多少", self.rules, "月付周期").topic, "套餐速率")
        for text, expected in (("中级套餐多少钱", "价格"), ("VIP版和企业版延迟一样吗", "套餐对比"),
                               ("我的套餐速度很慢", "速度与选线")):
            self.assertEqual(route(text, self.rules).topic, expected)
