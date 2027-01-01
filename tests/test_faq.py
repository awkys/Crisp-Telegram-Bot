import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import yaml

from support import FAQ, context_topic, load_faq, operator_topic, route
from tests.test_apple_accounts import BotTestCase


class SupplementalRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.rules = yaml.safe_load((root / "config.yml").read_text(encoding="utf-8"))["autoreply"]

    def test_supplemental_topics_are_text_only(self):
        examples = {
            "到期争议": "我明年才到期啊",
            "套餐补时": "能延长一下时间吗",
            "流量与周期": "这个包月的是从今天开始算的吗",
            "旧站权益": "之前买的怎么算",
            "账户绑定": "多账号怎么绑定",
            "注册网址": "点注册没反应",
            "微信内打开": "在微信里打开网站注册没反应",
            "手机注册": "手机号可以注册吗",
            "开通与导入": "需要先买套餐才能导入吗",
            "已连接无法访问": "能连接上但是没用",
            "节点测速": "节点没有数字",
            "截图范围": "要截哪里",
            "注册邮箱": "没有收到邮件",
            "网站找回": "忘了之前那个网址了",
            "下载受阻": "电脑浏览器屏蔽网页没办法下载电脑版",
            "商店下载费用": "下载需要22嘛",
            "商店退出": "怎么退出登录",
            "商店验证提示": "每个共享账号都需要验证",
            "账号切换": "有其他账号吗",
            "密码查询": "密码是啥呀",
            "登录异常": "登录界面一直转圈",
            "客户端选择": "纯血鸿蒙能用吗",
            "下载后操作": "我现在 App 下载完了",
            "VPN授权": "VPN 需要手动添加",
            "订阅操作": "怎么导入啊？",
            "登录确认": "怎么看我是不是登录成功了",
            "线路标记": "HY2 是什么意思",
            "连接确认": "这样就是连上了吗",
            "网络中断": "这样连接后，我的软件老是断网",
            "网络切换": "用流量可以 Wi-Fi 不行",
            "校园网络": "会不会是校园网的问题",
            "部分线路异常": "HY2可以，其他的都不行",
            "应用访问": "那如果用 Claude 呢？",
            "续费与升级": "能补差价升级到企业套餐吗",
            "套餐对比": "VIP版和企业版延迟一样吗",
            "原套餐核实": "重新注册我原来的年卡怎么办",
            "服务方式": "你们是 VPN 还是机场",
            "线路可用性": "有住宅 IP 吗",
            "联系方式": "有微信客服吗",
            "催办": "没有客服吗",
            "邀请链接": "这个是我的邀请链接",
            "套餐规格": "这个多少兆的",
            "应用版本": "别人下载的是不带 Business 的",
            "配置入口": "能不能给我一个服务商信息",
            "代理设置": "一直都是选的系统代理",
            "更新后故障": "客户端升级后才出现这个",
            "网页要求登录": "现在可以打开了，但是他要登录",
            "消息找回": "怎么看不见你发的信息",
            "多设备登录": "如何多设备登录",
            "手机支持": "支持手机端吗",
            "订单问题": "我的订单",
            "邮箱选择": "用什么邮箱",
            "查找教程": "哪里有教",
            "配置选项": "我这里没有看见VPN的选项，是为什么呢",
            "问题复发": "又不行了",
            "请求重发": "重新发我一份",
            "多次尝试失败": "选了也不行",
            "请求跟进": "您好，可以解决一下吗",
            "使用保证": "包能用吗",
            "管理范围": "现在还管理严格么",
            "客户不满": "真是无语了你们",
            "页面提示": "小飞象怎么回事",
            "重置结果": "重置点了显示这个",
            "站点区别": "现在云猫跟兔子不一样了吗",
            "数值异常": "这个好像所有都掉了",
        }
        self.assertEqual(set(FAQ), set(examples))
        for topic, text in examples.items():
            with self.subTest(topic=topic):
                result = route(text, self.rules)
                self.assertEqual(result.topic, topic)
                self.assertIsInstance(result.content, str)
                self.assertFalse(result.check_renewal)
                self.assertEqual(result.handoff, topic in {"到期争议", "套餐补时", "催办", "多次尝试失败", "请求跟进", "原套餐核实", "客户不满"})

    def test_preserve_specific_requests_and_site_rules(self):
        for text, topic in (
            ("我套餐没过期，给的账号登录不了", "商店登录"),
            ("我的教程为什么点不进去，我套餐没到期", "网站入口"),
            ("没有过期为什么用不了", "到期争议"),
            ("共享账号需要验证", "验证码"),
            ("界面没有账号密码呀", "下载账号入口"),
            ("我申请退款，怎么不回复", "退款"),
            ("要人工，处理好了吗", "人工"),
        ):
            with self.subTest(text=text):
                result = route(text, self.rules)
                self.assertEqual(result.topic, topic)
                self.assertFalse(result.check_renewal)
        self.assertEqual(route("怎么导入啊", {"怎么导入": "自定义"}).content, "自定义")

    def test_do_not_infer_account_billing_or_escalation_from_fragments(self):
        for text in ("有没有手机号", "有没有订单号", "下载需要20分钟", "someone@example.org",
                     "https://example.org", "还是不行", "我在福建", "密码：example123"):
            with self.subTest(text=text):
                self.assertIsNone(route(text, self.rules).content)
        for text in ("已经修改成功了", "VPN 已经可以了", "好的，感谢", "OK了"):
            self.assertTrue(route(text, self.rules).silent)
        self.assertNotEqual(route("没到期可以续吗", self.rules).topic, "到期争议")
        self.assertNotEqual(route("登录链接怎么过期了", self.rules).topic, "到期争议")

    def test_follow_up_depends_on_the_last_step(self):
        for text, prior, topic in (
            ("怎么办", None, "问题澄清"),
            ("怎么办", "网络中断", "客户端澄清"),
            ("怎么办", "支付失败", "订单澄清"),
            ("打不开", "下载后操作", "安装后打不开"),
            ("网站", "密码查询", "网站登录"),
            ("商店", "账号确认", "商店验证"),
            ("还有19天", None, "剩余时间"),
            ("还有19天", "续费提醒", "到期争议"),
            ("你好三个都不行", None, "列表确认"),
            ("连热点还是不行", None, "排查后核实"),
            ("请问这种情况怎么解决呢", "下载安装", "客户端澄清"),
            ("但是我手机能用", "网络中断", "设备对比"),
            ("一点都不快", "速度与选线", "速度核实"),
            ("可能是账号绑定了我的手机号", "验证码", "登录安全核实"),
            ("我充的会员咋办", "旧站权益", "权益核实"),
        ):
            with self.subTest(text=text, prior=prior):
                self.assertEqual(route(text, self.rules, prior).topic, topic)
        for previous in ("账号切换", "商店验证提示", "登录异常", "密码查询", "注册邮箱"):
            result = route("验证失败", self.rules, previous)
            self.assertEqual(result.topic, "验证跟进")
            self.assertTrue(result.handoff)
        self.assertEqual(route("怎么办", self.rules, recent_image=True).topic, "截图核实")
        self.assertTrue(route("还是不行", self.rules, recent_image=True).handoff)

    def test_sensitive_details_do_not_start_a_new_support_topic(self):
        for text in ("只是说我还有时间", "我的手机号", "我用另一个邮箱", "活动还有两天"):
            self.assertIsNone(route(text, self.rules).content)
        self.assertFalse(route("还有19天", self.rules, "问候").handoff)
        self.assertTrue(route("这样显示的", self.rules, recent_image=True).handoff)

    def test_short_follow_up_after_manual_pause_has_a_time_limit(self):
        for now, expected in ((999, None), (1000, "人工跟进"), (4599, "人工跟进"), (4600, None)):
            topic = context_topic(now, None, 0, 1000)
            self.assertEqual(topic, expected)
            self.assertEqual(route("还是不行", self.rules, topic).handoff, bool(expected))
        self.assertEqual(context_topic(1600, "订阅操作", 1590, 1000), "订阅操作")
        self.assertIsNone(context_topic(100, None, 0, None))

    def test_invalid_faq_fails_at_load_time(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "faq.yml"
            for invalid in ("[]", "x: {pattern: a, reply: {}}", "x: {pattern: a, reply: b, handoff: 1}",
                            "x: {pattern: a, reply: b, unknown: 1}", "x: {pattern: '.*', reply: b}",
                            "x: {pattern: '(', reply: b}"):
                with self.subTest(invalid=invalid), self.assertRaises((ValueError, re.error)):
                    path.write_text(invalid)
                    load_faq(path)

    def test_staff_request_survives_pause_but_has_a_deadline(self):
        for text, expected, hours in (
            ("请先注册新站，我给你转移套餐", "人工待迁移", 72),
            ("已转移", "人工已迁移", 24),
            ("给你转移好了", "人工已迁移", 24),
            ("你用的是电信还是联通", "人工网络排查", 24),
            ("请检查 App Store 登录提示", "人工账号排查", 24),
            ("重启后再试试", "人工已指导", 24),
        ):
            self.assertEqual(operator_topic(text), expected)
            deadline = 100 + hours * 3600
            self.assertEqual(context_topic(699, None, 0, 700, expected), None)
            self.assertEqual(context_topic(700, None, 0, 700, expected), expected)
            self.assertEqual(context_topic(deadline - 1, None, 0, 700, expected), expected)
            self.assertIsNone(context_topic(deadline, None, 0, 700, expected))
        for message in ("还没有转移", "已转移了吗", "不能给你转移", "注册但不能转移", None):
            self.assertIsNone(operator_topic(message))
        topic = context_topic(10000, "注册", 9999, 700, "人工待迁移")
        self.assertEqual(topic, "注册")

    def test_registration_is_never_proof_of_transfer(self):
        for text in ("注册了", "已注册", "我注册成功了", "已注册guo", "在新站注册了, demo@example.org"):
            with self.subTest(text=text):
                reply = route(text, self.rules, "人工待迁移")
                self.assertEqual(reply.topic, "迁移核实")
                self.assertTrue(reply.handoff)
                self.assertFalse(reply.check_renewal)
                self.assertNotIn("已转移", reply.content)
                self.assertNotIn("demo@", reply.content)
                self.assertEqual(route(text, self.rules).topic, "注册后确认")
        self.assertEqual(route("我现在重新注册了", self.rules, "登录排查").topic, "重新注册核实")
        self.assertNotEqual(route("还没注册", self.rules, "人工待迁移").topic, "迁移核实")

    def test_multiturn_troubleshooting(self):
        for previous, message, topic in (
            ("人工网络排查", "电信的", "网络信息补充"),
            ("人工网络排查", "湖北", "地区补充"),
            ("网络中断", "hy开头的只有一个", "线路列表"),
            ("速度与选线", "我之前使用都还挺正常", "网络变化"),
            ("人工网络排查", "直连日本，发消息都发不出去", "网络复查"),
            ("人工账号排查", "从昨天就开始弹了", "登录位置核实"),
            ("速度澄清", "我说这个APP下载的", "下载速度"),
            ("下载安装", "也没有报查杀消息", "安装环境"),
            ("使用教程", "我忘了", "首次使用"),
            ("账号切换", "ID", "下载方式核对"),
            ("网站找回", "我找不到了", "原站核实"),
            ("人工跟进", "可以了吗", "进度核实"),
        ):
            with self.subTest(previous=previous, message=message):
                decision = route(message, self.rules, previous)
                self.assertEqual(decision.topic, topic)
                self.assertIsInstance(decision.content, str)
                self.assertFalse(decision.check_renewal)
        self.assertIsNone(route("电信的", self.rules).content)
        self.assertIsNone(route("湖北", self.rules).content)
        self.assertIsNone(route("我忘了", self.rules).content)
        self.assertEqual(route("怎么办", self.rules, recent_image=True).topic, "截图核实")

    def test_contact_details_are_not_requests(self):
        for text in ("注册邮箱是demo@example.org", "https://example.org/appleid",
                     "我的邮箱：demo@example.org", "456123", "👍", "重新退出，再点进去就可以了，谢谢。"):
            with self.subTest(text=text):
                decision = route(text, self.rules)
                self.assertTrue(decision.silent)
                self.assertIsNone(decision.content)
                self.assertFalse(decision.check_renewal)
        self.assertEqual(route("demo@example.org 付款失败", self.rules).topic, "支付失败")
        self.assertEqual(route("邀请链接怎么用", {}).topic, "邀请链接")
        self.assertEqual(route("如何使用邀请链接", self.rules).topic, "邀请链接")
        self.assertEqual(route("这个是我的邀请链接", self.rules).topic, "邀请链接")


class FAQDeliveryTests(BotTestCase):
    @patch("requests.sessions.Session.request")
    async def test_no_model_or_account_issued_for_supplemental_questions(self, get):
        self.handler.openai = Mock()
        self.handler.callbackContext.bot_data["session"]["enableAI"] = True
        text, _ = await self.send("有其他账号吗")
        self.assertIn("刷新", text)
        text, notice = await self.send("验证失败")
        self.assertIn("人工核实", text)
        self.assertIn("人工跟进", notice)
        await self.send("还有其他问题")
        self.assertEqual(self.crisp.call_count, 2)
        self.assertEqual(self.telegram.send_message.await_count, 3)
        get.assert_not_called()
        self.handler.openai.chat.completions.create.assert_not_called()

    async def test_no_more_renewal_reminders_when_customer_disputes_expiry(self):
        self.info["db_profiles"] = [dict(self.active, expired_at="2000-01-01", remaining_traffic=0, site="old")]
        text, notice = await self.send("我没有过期，为什么用不了")
        self.assertIn("先不用再付款", text)
        self.assertIn("人工跟进", notice)
        await self.send("还有19天")
        self.crisp.assert_called_once()
        self.assertNotIn("renewalReminderSentAt", self.handler.callbackContext.bot_data["session"])
