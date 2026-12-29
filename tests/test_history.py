"""Synthetic regressions for patterns seen during the three-month review."""

import unittest
from unittest.mock import Mock, patch

from support import context_topic, operator_topic, route
from tests.test_apple_accounts import BotTestCase


class HistoryRoutingTests(unittest.TestCase):
    rules = {"价格|套餐|付款|续费": "price", "苹果|小火箭": "ios", "节点|失败": "network"}

    def test_renewal_quota_and_order_are_distinct(self):
        for text, topic in (
            ("我刚续费，但是流量剩余没有刷新", "续费后流量"),
            ("开通了，流量剩余没变，还是上个月的", "续费后流量"),
            ("充值后显示100GB用完了", "续费后流量"),
            ("续费之后到期时间没有更新", "付款未生效"),
            ("到现在还没有到账", "付款未生效"),
            ("续费了没到账，想退款", "退款"),
            ("我不想退款，我想升级套餐", "续费与升级"),
            ("支付已经到账了，怎么更新订阅", "更新订阅"),
            ("我的套餐速度很慢，怎么解决", "速度与选线"),
            ("余额不足，能补差价升到企业套餐吗", "续费与升级"),
            ("高级套餐介绍没了", "套餐对比"),
            ("有没有不限流量的套餐", "套餐对比"),
            ("有没有更快的套餐", "套餐对比"),
            ("我邀请的好友购买套餐后返现金额怎么查", "邀请返佣"),
            ("重新注册原来的年卡信息还在吗", "原套餐核实"),
            ("价格", "价格"),
        ):
            with self.subTest(text=text):
                reply = route(text, self.rules)
                self.assertEqual(reply.topic, topic)
                self.assertFalse(reply.check_renewal)
                if topic == "续费后流量":
                    self.assertIn("重置日", reply.content)
                    self.assertIn("到期日", reply.content)

    def test_specific_follow_up_precedes_cooldown_without_swallowing_other_requests(self):
        for prior, text, expected in (
            ("付款未生效", "还是没到账", "到账核实"),
            ("付款未生效", "付款了还是没到账", "到账核实"),
            ("付款未生效", "支付成功，等了20分钟，还是没到账", "到账核实"),
            ("支付失败", "已扣款了", "到账核实"),
            ("付款未生效", "到现在还没有到账", "到账核实"),
            ("续费后流量", "已过重置日，流量还是没恢复", "用量核实"),
            ("下载账号入口", "刷新后还是没有苹果账号", "账号入口核实"),
            ("苹果账号", "几个苹果ID都试了，全都显示这个", "商店复查"),
            ("商店登录", "还是验证失败，发生未知错误", "商店复查"),
            ("导入失败", "更新订阅了还是不行", "排查后仍失败"),
            ("连接故障", "换热点后还是连接不上", "排查后仍失败"),
            ("连接故障", "重新导入订阅了还是所有节点超时", "排查后仍失败"),
            ("连接故障", "但是我看不是还有四天吗", "到期争议"),
            ("套餐迁移", "在", "进度核实"),
            ("人工跟进", "发了呀", "进度核实"),
            ("订单凭证", "我问你到底能不能开发票", "开票核实"),
        ):
            with self.subTest(prior=prior, text=text):
                reply = route(text, self.rules, prior)
                self.assertEqual(reply.topic, expected)
                self.assertTrue(reply.handoff)
                self.assertFalse(reply.check_renewal)
        for prior, text, expected in (
            ("付款未生效", "还是没到账要退款", "退款"),
            ("支付失败", "还没有扣款", "未扣款"),
            ("苹果账号", "验证码收不到", "验证码"),
            ("苹果账号", "是充值后才可以看到吗", "开通前查看"),
            ("连接故障", "账号锁定登不上了", "登录排查"),
        ):
            with self.subTest(prior=prior, text=text):
                self.assertEqual(route(text, self.rules, prior).topic, expected)

    def test_prevent_renewal_when_evidence_points_elsewhere(self):
        for text in ("登录密码过期了", "订单已过期了", "重置邮件链接过期了", "证书无效",
                     "昨天付款成功了，现在全都连不上", "购买之后一直没办法连上", "续费以后新的URL粘贴失败",
                     "手机流量可以，Wi-Fi 用不了", "我手机能正常使用，但是电脑客户端无法使用",
                     "我在校园网环境下，所有节点测速全部超时", "我的会员应该下周到期为什么不能用了"):
            with self.subTest(text=text):
                self.assertFalse(route(text, self.rules).check_renewal)
        self.assertTrue(route("突然节点超时", self.rules).check_renewal)

    def test_apple_personal_account_and_wrong_login_location(self):
        for text, topic in (
            ("我自己的 Apple ID 怎么重置密码", "个人苹果账号"),
            ("我的 Apple ID 密码忘了", "个人苹果账号"),
            ("我的网站账号密码在哪里看", "网站账号核对"),
            ("购买后显示账号不存在", "网站账号核对"),
            ("我不小心登录到苹果设置ID账户，现在没有办法退出", "误登系统账号"),
            ("系统设置登录了共享苹果账号", "误登系统账号"),
            ("账户登录完没及时退出锁定了怎么办", "误登系统账号"),
        ):
            with self.subTest(text=text):
                reply = route(text, self.rules)
                self.assertEqual(reply.topic, topic)
                self.assertNotIn("付费开通", reply.content)
                self.assertNotIn("每30分钟", reply.content)
                if topic == "误登系统账号":
                    self.assertTrue(reply.handoff)
        self.assertIn("每30分钟", route("有没有提供国外ID", self.rules).content)
        self.assertEqual(route("没有ID怎么办", self.rules).topic, "账号确认")

    def test_network_app_and_short_followups(self):
        self.assertTrue(route("热点和校园网还有普通WiFi都试过了", self.rules).handoff)
        self.assertTrue(route("校园网和热点都试过了还是连不上", self.rules).handoff)
        self.assertEqual(route("那如果用 Claude 呢", {}, "应用访问").topic, "应用对比")
        self.assertEqual(route("你好，为什么GPT登不上？", self.rules).topic, "应用访问")
        self.assertEqual(route("HY2可以，其他的都不行", self.rules).topic, "部分线路异常")
        self.assertEqual(route("过一段时间就这样", {}, recent_image=True).topic, "截图核实")
        self.assertEqual(route("过一段时间就这样", {}).topic, "问题复发")
        prior = operator_topic("目前没有优惠码")
        self.assertEqual(route("不是有这个吗", {}, prior).topic, "优惠与邀请")
        self.assertEqual(route("不是有这个吗", {}).topic, "未匹配")
        self.assertIsNone(context_topic(90000, None, 0, 700, "人工网络排查"))
        for text in ("还是不行", "在", "发了呀"):
            self.assertIsNone(route(text, {}).content)
        self.assertTrue(route("xxx xxx", self.rules).silent)
        self.assertFalse(route("xxx 账号登录不上", self.rules).silent)


class HistoryDeliveryTests(BotTestCase):
    async def test_fragment_without_valid_context_is_forwarded_without_guessing(self):
        self.handler.openai = Mock()
        self.handler.callbackContext.bot_data["session"]["enableAI"] = True
        for fragment in ("也不行。。", "还是不行", "123", "你好我的密码没"):
            await self.handler.sendMessage(dict(self.message, content=fragment), self.info)
            self.assertIn("已跳过模型", self.telegram.send_message.await_args.args[1])
        self.handler.openai.chat.completions.create.assert_not_called()
        self.crisp.assert_not_called()
        self.assertEqual(self.telegram.send_message.await_count, 4)

    async def test_receipt_followup_escalates_even_during_repeat_cooldown(self):
        await self.send("付款失败")
        response, notification = await self.send("已扣款了")
        self.assertIn("请勿重复支付", response)
        self.assertIn("人工跟进", notification)
        await self.send("还是没到账")
        self.assertEqual(self.crisp.call_count, 2)
        self.assertEqual(self.telegram.send_message.await_count, 3)

    @patch("requests.sessions.Session.request")
    async def test_failed_apple_refresh_never_fetches_a_password(self, network):
        first, _ = await self.send("教程里面找不到苹果账号")
        self.assertIn("每30分钟", first)
        response, notice = await self.send("刷新后还是没有苹果账号")
        self.assertIn("打码", response)
        self.assertIn("人工跟进", notice)
        self.assertNotIn("密码：", response)
        network.assert_not_called()
