import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

from support import pause_automation, route
from tests.test_apple_accounts import BotTestCase


class RoutingTests(unittest.TestCase):
    def test_specific_question_before_greeting_device_or_order_keywords(self):
        cases = [
            ("你好，界面没有账号密码呀", "下载账号入口"),
            ("购买以后才能看到共享账号吗", "下载账号入口"),
            ("买完套餐看不到 Apple ID", "下载账号入口"),
            ("看不到账户登录下载小火箭", "下载账号入口"),
            ("登录苹果账号后一直弹登录请求", "登录提醒"),
            ("苹果ID退出不了", "登录提醒"),
            ("App Store 登录要验证码", "验证码"),
            ("网站验证码收不到", "验证码"),
            ("你好，修改密码的邮件链接打不开", "网站密码"),
            ("密码忘记了如何重置", "网站密码"),
            ("你好，能转人工吗", "人工"),
            ("苹果设备用不了能退款吗", "退款"),
            ("支付宝付不了款", "支付失败"),
            ("付款页面显示二维码失效", "支付失败"),
            ("续费后套餐没有生效", "付款未生效"),
            ("订单已扣款但没到账", "付款未生效"),
            ("我买了套餐，但还是用不了", "连接故障"),
            ("已经购买了", "已购买"),
            ("请帮我重置一下流量", "流量核对"),
            ("我的套餐能同时登录几个设备", "设备限制"),
            ("电脑客户端下载成功但打不开", "下载安装"),
            ("你好，Windows 客户端导入不了", "导入失败"),
            ("导入后没有弹窗", "导入失败"),
            ("一键导入进去后页面空白", "导入失败"),
            ("更新订阅也连接不上，节点全超时", "连接故障"),
            ("安卓手机打不开这个网址", "网站入口"),
            ("续费后要重新导入吗", "更新订阅"),
            ("套餐转移到新站", "套餐迁移"),
            ("套餐能开发票吗", "订单凭证"),
            ("你好！", "问候"),
        ]
        for filename in ("config.yml", "config.yml.example"):
            path = Path(__file__).resolve().parents[1] / filename
            rules = yaml.safe_load(path.read_text(encoding="utf-8"))["autoreply"]
            for message, topic in cases:
                with self.subTest(filename=filename, message=message):
                    decision = route(message, rules)
                    self.assertEqual(decision.topic, topic)
                    self.assertIsInstance(decision.content, str)
                    self.assertNotIn("http", decision.content)

    def test_custom_keywords_and_short_follow_up(self):
        rules = {"你好|您好": "greeting", "HelpDesk|帮助中心": "help", "卡|慢": "slow"}
        self.assertEqual(route("你好，HELPDESK", rules).content, "help")
        self.assertIsNone(route("没插电话卡", rules).content)
        self.assertIsNone(route("好的，谢谢", rules).content)
        self.assertIsNone(route("还是不行", rules).content)
        self.assertTrue(route("还是不行", rules, "连接故障").handoff)

    def test_follow_up_uses_answer_to_last_question(self):
        cases = [
            ("支付失败", "已扣款", "到账核实", True),
            ("支付失败", "未扣款", "未扣款", False),
            ("登录排查", "网站", "网站登录", False),
            ("验证码", "App Store", "商店验证", False),
            ("商店验证", "验证失败", "验证跟进", True),
            ("连接故障", "换过热点也超时", "排查后仍失败", True),
            ("下载账号入口", "还没买", "开通前查看", False),
        ]
        for previous, text, topic, handoff in cases:
            with self.subTest(previous=previous, text=text):
                decision = route(text, {}, previous)
                self.assertEqual((decision.topic, decision.handoff), (topic, handoff))
                self.assertFalse(decision.check_renewal)


class SupportFlowTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.session = self.handler.callbackContext.bot_data["session"]
        self.expired = dict(self.active, expired_at="2000-01-01", site="old", remaining_traffic=0)
        lookup = patch.object(self.handler, "query_user_profiles_across_sites", return_value=[self.expired])
        self.lookup = lookup.start()
        self.addCleanup(lookup.stop)

    async def receive(self, text):
        await self.handler.messageForward(dict(self.message, content=text))

    @patch("requests.sessions.Session.request")
    async def test_missing_download_credentials_is_guidance_only(self, get):
        for profiles in ([self.expired], [self.active], []):
            self.session.clear()
            self.session.update(topicId=20, messageId=30, enableAI=False)
            self.crisp.reset_mock()
            self.lookup.return_value = profiles
            await self.receive("界面没有账号密码呀")
            await self.handler.sessionEmailForward(self.message)
            await self.handler.sessionDataForward(self.message)
            self.crisp.assert_called_once()
            answer = self.crisp.call_args.args[2]["content"]
            self.assertIn("刷新首页", answer)
            self.assertIn("使用教程", answer)
            self.assertIn("无需重复购买", answer)
            self.assertNotIn("套餐已过期", answer)
            self.assertNotIn("密码：", answer)
        get.assert_not_called()

    @patch("requests.sessions.Session.request")
    async def test_verification_follow_up_does_not_trigger_account_delivery(self, get):
        self.lookup.return_value = [self.active]
        await self.receive("共享苹果账号无法退出")
        await self.receive("验证失败")
        self.assertIn("人工核实", self.crisp.call_args.args[2]["content"])
        get.assert_not_called()

    async def test_no_reminder_for_image_metadata_or_paid_customer(self):
        await self.handler.sessionDataForward(self.message)
        await self.handler.sessionVerifyForward(self.message)
        await self.handler.messageForward(dict(self.message, type="file", content={"type": "image/png", "url": "image"}))
        self.telegram.send_photo.assert_awaited_once()
        self.crisp.assert_not_called()
        await self.receive("我已经续费了，Windows也连接不上")
        self.crisp.assert_called_once()
        self.assertIn("测试延迟", self.crisp.call_args.args[2]["content"])

    async def test_one_reminder_instead_of_two_replies(self):
        await self.receive("你好，节点超时")
        self.crisp.assert_called_once()
        self.assertIn("套餐已过期", self.crisp.call_args.args[2]["content"])
        self.assertIn("续费提醒", self.telegram.send_message.await_args.args[1])
        self.assertIn("renewalReminderSentAt", self.session)

    async def test_empty_quota_is_not_reported_as_used_up(self):
        self.lookup.return_value = [dict(self.expired, total_traffic=0, used_traffic=0)]
        await self.receive("连接超时")
        response = self.crisp.call_args.args[2]["content"]
        self.assertIn("套餐已过期", response)
        self.assertNotIn("流量已用完", response)

    async def test_ambiguous_site_or_pasted_email_cannot_select_payment_site(self):
        self.lookup.return_value = [self.expired, dict(self.expired, site="other")]
        await self.receive("节点超时")
        self.assertIn("测试延迟", self.crisp.call_args.args[2]["content"])
        self.handler.client.website.get_conversation_metas.return_value = {}
        self.lookup.return_value = [self.expired]
        await self.receive(f"{self.email} 订阅导入失败")
        self.assertEqual(self.crisp.call_count, 2)
        self.assertNotIn("renewalReminderSentAt", self.session)

    @patch("requests.sessions.Session.request")
    async def test_handoff_suppresses_automation_but_preserves_telegram(self, get):
        await self.receive("你好，转人工")
        await self.receive("节点超时")
        self.lookup.return_value = [self.active]
        await self.receive("苹果id用不了")
        self.crisp.assert_called_once()
        self.assertEqual(self.telegram.send_message.await_count, 3)
        self.assertIn("人工跟进中", self.telegram.send_message.await_args.args[1])
        get.assert_not_called()
        self.session["manualUntil"] = 0
        await self.receive("密码忘记了")
        self.assertEqual(self.crisp.call_count, 2)

    async def test_dedup_then_follow_up_routes_to_staff(self):
        self.lookup.return_value = [self.active]
        await self.receive("windows 导入不了")
        await self.receive("导入失败")
        self.crisp.assert_called_once()
        self.assertIn("未重复发送", self.telegram.send_message.await_args.args[1])
        await self.receive("还是不行啊")
        self.assertEqual(self.crisp.call_count, 2)
        self.assertIn("人工跟进", self.telegram.send_message.await_args.args[1])
        self.assertNotIn("windows", str(self.session))

    async def test_crisp_human_reply_only_pauses_the_corresponding_conversation(self):
        event = dict(self.message, **{"from": "operator"})
        for ignored in (dict(event, user={"nickname": "智能客服"}), dict(event, website_id="other"),
                        dict(event, type="note"), self.message):
            await self.handler.operatorReply(ignored)
        self.assertNotIn("manualUntil", self.session)
        await self.handler.operatorReply(event)
        await self.receive("用不了")
        self.crisp.assert_not_called()
        self.telegram.send_message.assert_awaited_once()

    async def test_crisp_handoff_before_first_telegram_topic(self):
        self.handler.callbackContext.bot_data.clear()
        self.telegram.create_forum_topic.return_value.message_thread_id = 20
        await self.handler.operatorReply(dict(self.message, **{"from": "operator"}))
        await self.receive("用不了")
        self.crisp.assert_not_called()
        self.assertNotIn("session", self.handler.PENDING_HANDOFFS)

    async def test_ai_failure_does_not_swallow_message_or_reserve_a_cooldown(self):
        self.handler.openai = Mock()
        self.handler.openai.chat.completions.create.side_effect = TimeoutError()
        self.session["enableAI"] = True
        with self.assertLogs(level="WARNING"):
            await self.receive("另外想咨询个事")
        self.crisp.assert_not_called()
        self.assertIn("另外想咨询个事", self.telegram.send_message.await_args.args[1])
        self.assertNotIn("lastAutoReply", self.session)
        self.crisp.side_effect = RuntimeError()
        with self.assertLogs(level="WARNING"):
            await self.receive("连接超时")
        self.assertNotIn("renewalReminderSentAt", self.session)

    async def test_manual_reply_while_remote_request_in_flight_wins(self):
        self.handler.openai = Mock()
        self.session["enableAI"] = True

        def complete(**kwargs):
            pause_automation(self.session)
            return Mock(choices=[Mock(message=Mock(content="迟到的回复"))])

        self.handler.openai.chat.completions.create.side_effect = complete
        await self.receive("另外想咨询个事")
        self.handler.openai.chat.completions.create.assert_called_once()
        self.crisp.assert_not_called()
        self.telegram.send_message.assert_awaited_once()

    def test_follow_up_expires_without_carrying_conversation_text(self):
        session = {"lastImageAt": 100, "lastAutoReply": ("下载账号入口", 100)}
        with patch.object(self.handler.time, "monotonic", return_value=280):
            self.assertNotEqual(self.handler.decide_reply("这是怎么了", session).topic, "截图核实")
            self.assertEqual(self.handler.decide_reply("已购买", session).topic, "购买后查看")
        with patch.object(self.handler.time, "monotonic", return_value=700):
            self.assertEqual(self.handler.decide_reply("已购买", session).topic, "已购买")
