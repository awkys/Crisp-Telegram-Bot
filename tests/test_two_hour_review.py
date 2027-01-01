"""Synthetic conversations for the two-hour follow-up review. No credentials or live calls."""

import unittest

from replay import replay_session
from tests.test_replay import staff, user
from turns import skip_model


def chat(*parts, gap=625000):
    return replay_session([user(i * gap, p) if isinstance(p, str) else p for i, p in enumerate(parts)], {})


class FollowUpReviewTests(unittest.TestCase):
    def test_opaque_fragments_and_verification_detail(self):
        for token in ("xyz", "111", "SampleOpaqueToken", "还是不行"):
            self.assertTrue(skip_model(token))
        self.assertIsNone(skip_model("How do I configure an iPad?"))
        first, second = chat("还需要个验证码", "这个账号", gap=5000)
        self.assertEqual(first["topic"], "验证码")
        self.assertIsNone(second["reply"])
        self.assertTrue(chat("还需要个验证码", "这个账号转人工", gap=5000)[-1]["handoff"])

    def test_greetings_during_launch_follow_up_do_not_restart_the_conversation(self):
        rows = chat("人工", user(625000, "你好"), user(665000, "客户端下载安装后打不开"),
                    user(685000, "请问"), user(845000, "你好"), user(860000, "你好"))
        self.assertTrue(rows[3]["repeat"])
        self.assertEqual(rows[4]["topic"], "启动排查")
        self.assertTrue(rows[5]["repeat"])
    def test_bare_staff_nudge_after_guidance_is_silent_but_not_lost(self):
        for nudge in ("人工呢", "人工人工人工", "有没有人工", "麻烦转一下人工"):
            first, guide, retry = chat("转人工", "客户端下载安装后打不开", nudge)
            self.assertTrue(first["reply"])
            self.assertEqual(guide["topic"], "启动排查")
            self.assertEqual(retry["outcome"], "handoff")
            self.assertIsNone(retry["reply"])
        self.assertTrue(chat("人工", "人工", user(3601000, "人工"))[-1]["reply"])
        for new in ("有人工客服电话吗", "人工，我的订单少了", "请帮我退款"):
            follow = chat("人工", new)[-1]
            self.assertTrue(follow["handoff"])
            self.assertTrue(follow["reply"])
        self.assertIn("电话", chat("人工", "有人工客服电话吗")[-1]["reply"])
        for boundary in (staff(10000, "已收到"), user(10000, "问题解决了")):
            self.assertTrue(chat("人工", boundary, user(660000, "人工"))[-1]["reply"])

    def test_alert_earlier_than_post_logout_confirmation(self):
        first, continued, later = chat("登完共享账号一直弹窗登录请求", "登完共享账号一直弹登录请求",
                                      user(6089000, "这个账号我已经退出来为什么还是老是有弹窗"))
        self.assertEqual(first["topic"], "登录提醒")
        self.assertEqual(continued["topic"], "登录安全复查")
        self.assertTrue(continued["reply"])
        self.assertTrue(later["handoff"])
        self.assertIsNone(later["reply"])
        self.assertFalse(chat("登完共享账号一直弹窗登录请求", "如果共享账号一直弹登录请求怎么办")[-1]["handoff"])

    def test_follow_up_keeps_risk_notice_but_new_risks_are_visible(self):
        alert = "请帮我解除信任设备"
        for msg in ("我及时退出且登回了自己的ID，为什么还是会弹出异地登录提醒", "还是有弹窗", "一直弹", "就是退出不了"):
            row = chat(alert, "能不能解决一下", msg)[-1]
            self.assertEqual(row["outcome"], "handoff")
            self.assertIsNone(row["reply"])
        for msg in ("是系统设置", "设备激活锁"):
            row = chat(alert, msg)[-1]
            self.assertEqual(row["topic"], "误登系统账号")
            self.assertIn("不要抹掉", row["reply"])
        for msg in ("不是系统设置", "如果还是有弹窗", "不弹了"):
            self.assertFalse(chat(alert, msg)[-1]["handoff"])
        self.assertTrue(chat(alert, "能不能解决一下", user(7202000, alert))[-1]["reply"])

    def test_delivery_cooldown_still_applies_to_follow_up(self):
        first, again, third = chat("需要一个apple id", "需要一个apple id", user(646000, "需要一个apple id"))
        self.assertIn("30分钟", again["reply"])
        self.assertNotEqual(first["reply"], again["reply"])
        self.assertTrue(third["repeat"])
        self.assertIsNone(third["reply"])
        self.assertEqual(chat("苹果I’d都被锁定了")[0]["topic"], "商店登录")
        self.assertIn("更新应用", chat("需要苹果账号更新一下app")[0]["reply"])
        resolved = chat("账号", "Apple id", "登录不了，还有其他账号吗", gap=6000)[-1]
        self.assertTrue(resolved["handoff"])
        self.assertIn("打码", resolved["reply"])
        self.assertNotIn("30分钟", resolved["reply"])

    def test_new_login_evidence_and_confirmed_account_lock(self):
        photo = user(847000, {}, type="image")
        row = chat("账号被锁定了，能换吗？", photo, user(853000, "账号登不上去啊，给我换两个"))[-1]
        self.assertEqual(row["topic"], "登录复查")
        self.assertTrue(row["handoff"])
        self.assertFalse(chat("账号被锁定了，能换吗？", photo, user(1090000, "账号登不上去啊，给我换两个"))[-1]["handoff"])
        first, again, locked = chat("登不上账号", "账号都不行啊", user(631000, "被锁定了"))
        self.assertNotEqual(first["reply"], again["reply"])
        self.assertTrue(locked["handoff"])

    def test_no_invented_payment_or_transfer(self):
        self.assertEqual(chat("账号登不上", "注册了", gap=5000)[-1]["topic"], "注册后确认")
        start = "我之前的账号无法登录，现在重新注册了"
        ask, verify = chat(start, "原套餐没了", gap=5000)
        self.assertFalse(ask["handoff"])
        self.assertIn("原站", ask["reply"])
        self.assertTrue(verify["handoff"])
        row, = chat(start + " visitor@example.org")
        self.assertTrue(row["handoff"])
        self.assertNotIn("visitor@", str(row))
        row, = chat("old@example.org 账号是name@example.org")
        self.assertEqual(row["topic"], "敏感资料")
        self.assertIsNone(row["reply"])
        self.assertNotIn("@", str(row))

    def test_skip_hypothetical_and_recovered_failures(self):
        for msg in ("如果热点和wifi都不行怎么办", "我还没测试，如果重新导入了还是不行怎么办",
                    "如果原本的天数不能更新怎么办", "如果手动和一键导入都不行怎么办"):
            self.assertFalse(chat(msg)[0]["handoff"])
        for msg in ("手机重启后还是连接不上，现在已经解决了", "手动和一键导入都不行，现在已经解决了",
                    "原本的天数不能更新，但是现在好了"):
            self.assertEqual(chat(msg)[0]["outcome"], "handled")
        for msg in ("热点和wifi都试过了还是不行", "原本的天数不能更新吗", "手动和一键导入都不行"):
            self.assertTrue(chat(msg)[0]["handoff"])

    def test_two_import_links_verification(self):
        first = ("iOS客户端不能导入", "链接打不开啊")
        for msg in ("我还没买套餐，前两个导入的链接都打不开", "前两个导入的链接都打不开，最后一个能用了"):
            self.assertFalse(chat(*first, msg, gap=30000)[-1]["handoff"])
        row = chat(*first, "前两个导入的链接都打不开", gap=30000)[-1]
        self.assertTrue(row["handoff"])
        self.assertIn("是否已生效", row["reply"])
        self.assertIn("剪贴板", row["reply"])

    def test_expired_context_and_recent_staff_request(self):
        self.assertIsNone(chat("也不行")[0]["reply"])
        later = user(100000000, "也不行。。。。")
        self.assertEqual(chat(staff(0, "试试热点"), later)[-1]["topic"], "问题澄清")
        self.assertIsNone(chat(staff(0, "试试热点"), user(3000, "解决了"), later)[-1]["reply"])
        for msg in ("我已经发了", "你看到了吗"):
            row = chat(staff(0, "请发客户端截图"), user(100000, {}, type="image"), user(610000, msg))[-1]
            self.assertEqual(row["topic"], "进度核实")
            self.assertNotIn("已收到", row["reply"])

    def test_compatibility_and_price_changes(self):
        for msg in ("iPad不能用吗", "华为好多手机不能用吧"):
            self.assertEqual(chat(msg)[0]["topic"], "设备兼容")
        self.assertNotEqual(chat("iPad连不上节点")[0]["topic"], "设备兼容")
        self.assertIn("补差价", chat("不是，我现在开了15的半年，我想转换成20的半年卡")[0]["reply"])
        self.assertEqual(chat("你这就是两个套餐对吗", "月15和78的吗", gap=300)[0]["topic"], "套餐对比")
        self.assertEqual(chat("开发票", "订单申请开发票？")[-1]["topic"], "开票核实")
        first, second = chat("重置点不了，只能提前开启流量了", "就是把之前的套餐提前了2天，对吧", gap=15000)
        self.assertIn("重置按钮", first["reply"])
        self.assertIn("下次流量重置日", second["reply"])

    def test_connection_result_is_not_discarded_as_duplicate(self):
        history = [user(0, "网很差，这是怎么回事"), user(103000, "无论是全局还是规则都很差网络"),
                   user(1824000, "还是很差这个网"), user(1835000, "两个小时了还是一直在连接")]
        first, _, follow, last = chat(*history)
        self.assertNotEqual(first["reply"], follow["reply"])
        self.assertTrue(last["handoff"])
        campus = "在校园网所有节点都超时，旧订阅域名已经解析不出来了"
        self.assertEqual(chat(campus, campus)[-1]["topic"], "导入状态核对")
