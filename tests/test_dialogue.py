"""Synthetic conversations. No inbox exports or live service calls."""

import unittest

from support import context_topic, operator_topic, route
from tests.test_apple_accounts import BotTestCase


class DialogueTests(unittest.TestCase):
    rules = {"价格|购买|套餐|付款": "sales", "节点|失败|打开": "connection",
             "使用|下载|导入|安装": "tutorial", "你好": "hello"}

    def test_completed_transfer_and_pending_transfer_have_different_next_steps(self):
        for text in ("您好，转移后还是不能用啊", "之前能用，转移之后又不能用了", "迁移完成后要重新下载吗"):
            with self.subTest(text=text):
                answer = route(text, self.rules)
                self.assertEqual(answer.topic, "迁移后导入")
                self.assertIn("新站", answer.content)
                self.assertIn("不用重装", answer.content)
                self.assertFalse(answer.check_renewal)
        staff = operator_topic("已转移，看新站教程，重新导入节点")
        self.assertEqual(staff, "人工已迁移")
        self.assertIsNone(context_topic(699, None, 0, 700, staff))
        self.assertEqual(context_topic(701, "问候", 700, 700, staff), staff)
        self.assertIsNone(context_topic(86500, None, 0, 700, staff))
        for text in ("一定要重新下载软件是吗", "您好 又不行了"):
            self.assertEqual(route(text, self.rules, staff).topic, "迁移后导入")
        for text in ("还没迁移", "我刚注册了，能转移套餐吗", "转移好了吗", "请问可以转移吗"):
            self.assertNotEqual(route(text, self.rules).topic, "迁移后导入")
        self.assertEqual(route("我注册好了", self.rules, "人工待迁移").topic, "迁移核实")

    def test_follow_up_on_new_site_does_not_refer_back_to_old_site(self):
        for prior in ("人工已迁移", "迁移后导入"):
            steps = route("怎么重新导入", self.rules, prior)
            self.assertIn("新站", steps.content)
            self.assertNotIn("原网站", steps.content)
            self.assertTrue(route("新站没有套餐", self.rules, prior).handoff)
            self.assertTrue(route("我重新导入了还是不行", self.rules, prior).handoff)
            self.assertEqual(route("迁移后想退款", self.rules, prior).topic, "退款")
            self.assertEqual(route("网站登录不了", self.rules, prior).topic, "网站登录")
            self.assertEqual(route("转移后新站登录不了", self.rules, prior).topic, "网站登录")
            self.assertEqual(route("苹果账号", self.rules, prior).topic, "苹果账号")
        self.assertTrue(route("还是不行", self.rules, "迁移后导入").handoff)

    def test_no_launch_and_no_connection_are_distinct(self):
        for text in ("点一键导入没反应", "一键导入后没有跳转", "点击一键导入没有任何效果"):
            result = route(text, self.rules)
            self.assertEqual(result.topic, "导入未跳转")
            self.assertIn("已安装", result.content)
            self.assertFalse(result.check_renewal)
        for text in ("我已导入订阅，还是连接不上", "买了套餐，也成功导入客户端了，但还是用不了"):
            result = route(text, self.rules)
            self.assertEqual(result.topic, "导入后连接")
            self.assertIn("测试延迟", result.content)
            self.assertFalse(result.check_renewal)
            self.assertTrue(route("全部超时", self.rules, result.topic).handoff)
        ambiguous = route("我把数据导入客户端也不能使用是为什么", self.rules)
        self.assertEqual(ambiguous.topic, "导入状态核对")
        self.assertEqual(route("有节点了", self.rules, ambiguous.topic).topic, "导入后连接")
        for text in ("导入失败，无法连接", "没有成功导入，用不了", "无法导入配置", "节点还没导入成功"):
            self.assertNotEqual(route(text, self.rules).topic, "导入后连接")

    def test_short_answers_require_a_relevant_prior_step(self):
        prior = operator_topic("一键导入")
        for text, expected in (("我点击了", "导入操作确认"), ("没有任何效果", "导入未跳转"),
                               ("现在必须下载客户端了吗", "安装后导入")):
            result = route(text, self.rules, prior)
            self.assertEqual(result.topic, expected)
            self.assertNotEqual(route(text, self.rules, "支付失败").topic, expected)
            prior = result.topic

    def test_logout_followup_does_not_repeat_the_same_security_prompt(self):
        first = route("登录共享账号后一直弹窗", self.rules)
        self.assertEqual(first.topic, "登录提醒")
        second = route("这个账号我已经退出来了，为什么还是老是有弹窗", self.rules, first.topic)
        self.assertTrue(second.handoff)
        self.assertNotEqual(first.topic, second.topic)
        self.assertIn("不能代您移除", second.content)
        self.assertNotIn("http", second.content)
        self.assertEqual(route("我误登录了系统设置", self.rules, first.topic).topic, "误登系统账号")

    def test_download_then_install_then_launch(self):
        first = route("安卓下载不下来", self.rules)
        second = route("一下载就是这个页面", self.rules, first.topic)
        self.assertEqual(second.topic, "下载页面")
        self.assertIn("系统浏览器", second.content)
        self.assertIn("安全防护", second.content)
        self.assertTrue(route("点下载还是这个页面", self.rules, second.topic).handoff)
        self.assertEqual(route("下载后打不开，安全中心也没有报错", self.rules).topic, "启动排查")
        self.assertEqual(route("我的电脑是 Windows 7 系统，要怎么操作", self.rules).topic, "系统版本核对")
        self.assertEqual(route("微信里点下载没反应", self.rules).topic, "微信内打开")


class DialogueDeliveryTests(BotTestCase):
    async def test_staff_confirmation_then_renewal_warning_never_replaces_setup(self):
        session = self.handler.callbackContext.bot_data["session"]
        self.info["db_profiles"] = [dict(self.active, expired_at="2000-01-01")]
        await self.handler.operatorReply(dict(self.message, content="已转移", **{"from": "operator"}))
        await self.handler.sendMessage(dict(self.message, content="怎么操作"), self.info)
        self.crisp.assert_not_called()
        session["manualUntil"] = self.handler.time.monotonic() - 1
        await self.send("你好")
        setup, _ = await self.send("又不行了")
        self.assertIn("新站", setup)
        steps, _ = await self.send("怎么导入")
        self.assertIn("新站", steps)
        _, notice = await self.send("重新导入了还是不行")
        self.assertIn("人工跟进", notice)
        self.assertNotIn("renewalReminderSentAt", session)
        self.assertEqual(self.crisp.call_count, 4)
