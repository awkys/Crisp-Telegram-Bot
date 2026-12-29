"""Synthetic variants of situations found in the Chrome inbox review."""

import unittest
from unittest.mock import Mock, patch

from support import context_topic, operator_topic, route
from tests.test_apple_accounts import BotTestCase


class InboxRulesTests(unittest.TestCase):
    rules = {"价格|套餐|续费|购买": "price", "苹果|小火箭|ios": "ios",
             "节点|失败|打不开": "generic", "注册|登录": "generic"}

    def test_installed_client_after_renewal_is_not_a_sales_question(self):
        for text, prior in (
            ("我续费成功了 之前下载过小火箭", None),
            ("以前装过 Shadowrocket，今天续费成功", None),
            ("小火箭还在，续费后怎么操作", None),
            ("请问续费后要重新下载吗", None),
            ("我已经付款了，电脑安装过Clash", None),
            ("之前下载过小火箭", "已购买"),
            ("已经有客户端了", "已购买"),
            ("怎么重新导入节点", None),
        ):
            with self.subTest(text=text):
                result = route(text, self.rules, prior)
                self.assertEqual(result.topic, "更新订阅")
                self.assertIn("最后一步", result.content)
                self.assertIn("重新导入", result.content)
                self.assertNotIn("订单号", result.content)
                self.assertFalse(result.check_renewal)

    def test_keep_order_security_and_faults_ahead_of_installation_advice(self):
        for text, expected in (
            ("续费了还是提示过期，之前下载过小火箭", "付款未生效"),
            ("续费成功但没到账，我以前装过客户端", "付款未生效"),
            ("之前装过小火箭，我想退款", "退款"),
            ("我想续费，之前下载过小火箭", "价格"),
            ("刚续费，小火箭卸载了，之前下载过", "恢复客户端"),
            ("之前下载过小火箭，续费成功后导入失败", "导入失败"),
            ("续费成功了，之前安装过客户端，现在连不上", "连接故障"),
            ("我刚续费，之前下载过小火箭，苹果账号呢", "苹果账号"),
            ("付款了，但是流量仍然没有恢复", "续费后流量"),
            ("我续费了，重置密码邮件打不开", "网站密码"),
        ):
            with self.subTest(text=text):
                result = route(text, self.rules)
                self.assertEqual(result.topic, expected)
                self.assertFalse(result.check_renewal)
        self.assertNotEqual(route("之前下载过小火箭", self.rules).topic, "更新订阅")
        self.assertFalse(route("导入失败", self.rules, "更新订阅").check_renewal)

    def test_in_app_browser_and_account_boundaries(self):
        for text, topic in (
            ("微信里打开网站登录不了", "微信内打开"),
            ("在微信里面注册失败", "微信内打开"),
            ("微信里面点下载没反应", "微信内打开"),
            ("微信支付失败", "支付失败"),
            ("微信里付款没到账", "付款未生效"),
            ("微信里打开，收不到验证码", "验证码"),
            ("能不能加微信", "联系方式"),
            ("原网站登录不了", "网站登录"),
            ("我可以用手机号注册吗", "手机注册"),
            ("请问注册一定要手机号吗", "手机注册"),
            ("苹果ID需要手机号注册吗", "苹果账号"),
            ("要先购买套餐才可以导入订阅吗", "开通与导入"),
            ("买了套餐但是导入失败", "导入失败"),
        ):
            with self.subTest(text=text):
                self.assertEqual(route(text, self.rules).topic, topic)
        prior = operator_topic("不要在微信内登录网站")
        self.assertEqual(prior, "人工浏览器排查")
        self.assertTrue(route("我换了浏览器还是打不开", self.rules, prior).handoff)

    def test_screenshots_require_actual_image_or_relevant_topic(self):
        staff = operator_topic("请打开客户端截图看看")
        prior = context_topic(810, None, 0, 700, staff)
        self.assertEqual(prior, "人工待客户端截图")
        for text in ("发哪个界面", "怎么截图", "要截哪里"):
            with self.subTest(text=text):
                result = route(text, self.rules, prior)
                self.assertEqual(result.topic, "客户端截图")
                self.assertIn("遮挡", result.content)
                self.assertIn("二维码", result.content)
        self.assertEqual(route("怎么截图", self.rules).topic, "截图范围")
        for text in ("是这个吗", "这张吗", "截图发了", "看得到图吗"):
            with self.subTest(text=text):
                self.assertNotEqual(route(text, self.rules, prior).topic, "截图核实")
                result = route(text, self.rules, prior, recent_image=True)
                self.assertEqual(result.topic, "截图核实")
                self.assertTrue(result.handoff)

    def test_network_results_without_repeating_steps(self):
        for text in ("重启了手机还是连接不上", "重新导入了也还是不能用", "重启手机后还是没有网络",
                     "重装后仍然无法访问", "换了热点也没用"):
            with self.subTest(text=text):
                result = route(text, self.rules, "连接故障")
                self.assertTrue(result.handoff)
                self.assertFalse(result.check_renewal)
        for text, topic in (("能连接上但是没用", "已连接无法访问"), ("节点没有数字", "节点测速"),
                            ("我现在用的热点来弄了", "网络对照结果"), ("我用的是移动", "网络信息补充")):
            with self.subTest(text=text):
                self.assertEqual(route(text, self.rules, "人工网络排查").topic, topic)
        self.assertIsNone(route("我用的是移动", {}).content)
        self.assertEqual(route("节点测速失败，全部超时", {}).topic, "连接故障")

    def test_pasted_password_after_human_request_is_suppressed(self):
        topic = operator_topic("密码要改成什么")
        for text in ("请帮我改成Example123!", "设成Demo4567吧", "用这个：Fake0012", "把密码改为Demo1234"):
            with self.subTest(text=text):
                decision = route(text, self.rules, topic)
                self.assertTrue(decision.silent)
                self.assertEqual(decision.topic, "敏感资料")
        self.assertEqual(route("我要怎么修改密码", self.rules, topic).topic, "网站密码")


class InboxDeliveryTests(BotTestCase):
    @patch("requests.sessions.Session.request")
    async def test_real_settings_never_redirect_installed_customer_to_checkout(self, network):
        self.handler.openai = Mock()
        session = self.handler.callbackContext.bot_data["session"]
        session["enableAI"] = True
        self.info["db_profiles"] = [dict(self.active, expired_at="2000-01-01", remaining_traffic=0)]
        for settings in ("config.yml", "config.yml.example"):
            with self.subTest(settings=settings):
                self.load_rules(settings)
                session.pop("lastAutoReply", None)
                answer, _ = await self.send("我续费成功了 之前下载过小火箭")
                self.assertIn("教程最后一步", answer)
                self.assertIn("导入订阅", answer)
                answer, _ = await self.send("一键导入失败")
                self.assertNotIn("套餐已过期", answer)
                self.assertNotIn("renewalReminderSentAt", session)
        self.handler.openai.chat.completions.create.assert_not_called()
        network.assert_not_called()

    async def test_renewal_and_download_split_into_two_messages(self):
        await self.send("我续费成功了")
        reply, _ = await self.send("之前下载过小火箭")
        self.assertIn("重新导入", reply)
        _, notice = await self.send("重新导入了还是不能用")
        self.assertIn("人工跟进", notice)
        self.assertEqual(self.crisp.call_count, 3)

    async def test_renewal_follow_up_does_not_hit_the_same_reply_cooldown(self):
        await self.send("我续费了，之前下载过小火箭")
        location, _ = await self.send("找不到教程最后一步")
        self.assertIn("下拉首页", location)
        steps, _ = await self.send("那怎么导入节点")
        self.assertIn("剪贴板", steps)
        self.assertIn("请勿", steps)
        _, notice = await self.send("导入以后还是用不了")
        self.assertIn("人工跟进", notice)
        self.assertEqual(self.crisp.call_count, 4)
