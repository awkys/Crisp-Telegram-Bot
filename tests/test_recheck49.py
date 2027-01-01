"""Synthetic, chronological replays. Only a delivered reply can be a failed remedy."""

import unittest

from replay import replay_session
from tests.test_replay import staff, user


def chat(*messages, gap=15000):
    return replay_session([user(i * gap, msg) for i, msg in enumerate(messages)], {})


class RecheckTests(unittest.TestCase):
    def test_short_fragments_wait_for_an_actual_question(self):
        for first, detail, topic in (
            ("还是不行", "为什么呀", "问题澄清"),
            ("不行", "还需要个验证码", "验证码"),
            ("xyZ", "导入不进去啊", "导入失败"),
            ("ExampleOpaqueToken", "iPad不能用吗", "设备兼容"),
        ):
            with self.subTest(first=first):
                pending, follow = chat(first, detail, gap=3500)
                self.assertEqual(pending["outcome"], "pending")
                self.assertEqual((follow["topic"], follow["outcome"]), (topic, "answered"))
        self.assertEqual(chat("111")[0]["outcome"], "pending")

    def test_login_exit_failure_survives_a_detour(self):
        parts = ("我现在id无法退出", "软件下载")
        rows = chat(*parts, "登陆id后无法退出", "苹果id", gap=51000)
        self.assertTrue(rows[1]["reply"])
        self.assertEqual(rows[2]["topic"], "登录安全复查")
        self.assertTrue(rows[2]["handoff"])
        self.assertEqual(rows[-1]["outcome"], "paused")
        for msg in ("苹果id怎么退出", "如果登录ID后无法退出怎么办", "已经可以退出了"):
            self.assertFalse(chat(*parts, msg)[-1]["handoff"])
        reset = chat(*parts, "解决了", "登录id后无法退出")
        self.assertFalse(reset[-1]["handoff"])

    def test_account_results_and_repeated_requests(self):
        locked = chat("美区Apple账号登不进去，锁了", "有没有新的", "这个登陆不了")
        self.assertEqual(locked[-1]["topic"], "商店复查")
        self.assertFalse(chat("这个登录不了")[0]["handoff"])
        multiple = chat("你那再有没有账号了", "你给我的这些账号好像是被封了", "你再给我几个账号")
        self.assertEqual([r["outcome"] for r in multiple], ["answered", "handoff", "paused"])
        self.assertFalse(chat("还有其他账号吗", "如果你给我的这些账号被封了呢")[-1]["handoff"])
        again = chat("苹果ID", "苹果", "需要苹果ID")
        self.assertFalse(any(r["reply"] for r in again[1:]))

    def test_access_terms_and_renewal_questions(self):
        rows = chat("充值以后如何使用共享账号下载", "买完就会送共享苹果ID吗")
        self.assertNotEqual(rows[0]["reply"], rows[1]["reply"])
        for phrase in ("临时共享", "付费后", "刷新教程", "每30分钟", "仅在 App Store"):
            self.assertIn(phrase, rows[1]["reply"])
        self.assertNotRegex(rows[1]["reply"], r"https?://|@")
        period = chat("这个包月的是从今天开始算的吗", "还是说到下个月一号自动清空")
        self.assertIn("每 30 天", period[-1]["reply"])
        self.assertIn("以套餐页", period[-1]["reply"])
        cross = chat("兔子冲浪和你这个是一家吗", "怎么账号不一样的？")
        self.assertIn("不互通", cross[-1]["reply"])
        self.assertNotIn("不是一家", cross[-1]["reply"])

    def test_verification_correction_is_not_another_generic_question(self):
        first, correction = chat("发声位置验证错误", "发生未知验证错误")
        self.assertIn("未知验证错误", correction["reply"])
        self.assertNotEqual(first["reply"], correction["reply"])
        self.assertNotIn("位置验证", correction["reply"])

    def test_another_account_after_error_and_ambiguous_app_change(self):
        failure, reask, review = chat("苹果ID都登不进去怎么办", "还有其他账号吗", "你们提供的ID都登录不进去")
        self.assertNotEqual(reask["reply"], failure["reply"])
        self.assertIn("不会在聊天中发送账号", reask["reply"])
        self.assertEqual(review["topic"], "商店复查")
        self.assertTrue(review["handoff"])
        unknown = chat("原来那个小火箭不能用了吗", "需要下载新的？", "另一款软件不能用了吗")
        self.assertIn("另一个应用", unknown[-1]["reply"])

    def test_deletion_requires_a_request_not_just_a_repeated_inquiry(self):
        for explicit in ("申请注销", "确认注销"):
            policy, duplicate, detail, request = chat("可以注销吗", "可以注销吗", "这个账号", explicit)
            self.assertTrue(duplicate["repeat"])
            self.assertIn("了解注销规则", detail["reply"])
            self.assertTrue(request["handoff"])
            self.assertNotEqual(request["reply"], policy["reply"])
            self.assertIn("未执行删除", request["reply"])
        for q in ("可以申请注销吗", "如果申请注销会怎样", "取消申请注销", "怎么注销", "我不想注销了"):
            self.assertFalse(chat("可以注销吗", q)[-1]["handoff"])

    def test_post_transfer_regression_then_missing_subscription(self):
        rows = chat("转移之后不能用了", "什么情况啊", "之前那个还能用，转移之后又不能用了", "新站没有套餐")
        self.assertIn("有效套餐吗", rows[2]["reply"])
        self.assertFalse(rows[2]["handoff"])
        self.assertTrue(rows[-1]["handoff"])
        self.assertEqual(rows[-1]["topic"], "迁移后核实")

    def test_unknown_id_and_unexpected_codes_are_not_site_cancellation(self):
        report = "我登录美区Apple账号以后，退出再登录自己的，然后就一直收到验证码"
        first, second = chat(report, "可能是账号绑定了我的手机号")
        self.assertEqual(first["topic"], "登录安全核实")
        self.assertTrue(first["handoff"])
        self.assertEqual(second["outcome"], "paused")
        foreign = chat("我没用陌生ID绑定自己的手机号，你们能注销这个ID吗")[0]
        self.assertTrue(foreign["handoff"])
        self.assertNotIn("套餐", foreign["reply"])
        self.assertNotEqual(chat("如何注销我的 Apple ID")[0]["topic"], "注销")
        for msg in ("如果" + report + "怎么办", report + "，现在已经好了", "网站退出后收不到验证码"):
            self.assertFalse(chat(msg)[0]["handoff"])

    def test_device_uses_one_new_question_then_stops(self):
        for device in ("ios", "mac@example.invalid ios"):
            rows = chat("连接不上", device, "连接不上", "连接不上", "连接不上", "换了热点还是连接不上")
            self.assertIn("连接状态", rows[2]["reply"])
            self.assertIn("iOS", rows[2]["summary"])
            self.assertNotRegex(str(rows), r"macOS|example.invalid")
            self.assertTrue(all(r["repeat"] for r in rows[3:5]))
            self.assertTrue(rows[-1]["handoff"])
        for detail in ("mac@example.invalid", "mac@example.invalid code", "ios@example.invalid"):
            self.assertNotIn("连接状态", chat("连接不上", detail, "连接不上")[-1]["reply"] or "")
        self.assertTrue(chat("连接不上", "连接不上")[-1]["repeat"])

    def test_chasing_pending_human_is_silent_but_still_alerts_staff(self):
        for nudge in ("人工管管我行吗", "人工客服理理我", "人工回复我可以吗"):
            _, second = chat("有人工吗", nudge, gap=820000)
            self.assertTrue(second["handoff"])
            self.assertIsNone(second["reply"])
        for question in ("人工处理退款", "人工帮我注销账号"):
            self.assertTrue(chat("有人工吗", question, gap=820000)[-1]["reply"])
        after_staff = replay_session([user(0, "人工"), staff(50000, "您好"), user(900000, "人工管管我行吗")], {})
        self.assertTrue(after_staff[-1]["reply"])
