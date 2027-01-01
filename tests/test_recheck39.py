"""Anonymous regression cases for handoffs, triage and duplicate suppression."""

import unittest

from replay import replay_session
from tests.test_replay import user


def chat(*messages, gap=15000):
    return replay_session([user(i * gap, text) for i, text in enumerate(messages)], {})


UPDATE = ("为什么订阅不了了", "Windows也不行", "更新订阅都更新不了")
DETAILS = "邮箱user@example.org 设备系统Windows和Android 名称测试软件 截图就是上面的了"


class RecheckTests(unittest.TestCase):
    def test_unknown_id_removal_is_a_security_issue(self):
        for msg in ("陌生ID绑了我的手机号，帮忙注销这个ID", "官网教程共享ID绑定我手机，可以注销这个ID吗",
                    "陌生ID绑定了我的手机，已经注销这个ID了又收到验证"):
            row, = chat(msg)
            self.assertEqual((row["topic"], row["outcome"]), ("登录安全复查", "handoff"))
            self.assertNotIn("订单", row["reply"])
        self.assertEqual(chat("陌生ID绑定了我的手机，已经注销这个ID了")[0]["outcome"], "handled")
        self.assertEqual(chat("如果陌生ID绑定我手机号，可以注销这个ID吗")[0]["outcome"], "answered")

    def test_many_download_accounts_and_personal_account(self):
        for msg in ("appleID现在全部都显示异常，怎么办", "美区ID现在都异常了咋回事", "共享账号现在都异常了咋回事"):
            row, = chat(msg)
            self.assertEqual((row["topic"], row["outcome"]), ("商店复查", "handoff"))
        personal, = chat("我的Apple ID现在都异常了咋回事")
        self.assertEqual((personal["topic"], personal["outcome"]), ("个人苹果账号", "answered"))
        single, = chat("App Store账号显示异常")
        self.assertEqual((single["topic"], single["outcome"]), ("商店登录", "answered"))
        self.assertIn("锁定", single["reply"])
        for msg in ("你们给的这些账号好像被封了", "你们提供的账号好像都被封了"):
            row = chat("苹果账号", "你那再有没有账号了", msg)[-1]
            self.assertEqual((row["topic"], row["outcome"]), ("登录复查", "handoff"))

    def test_paid_download_is_not_gifting_an_account(self):
        for gap in (500, 15000):
            rows = chat("充值以后如何使用共享账号下载", "买完就会送共享苹果ID吗", gap=gap)
            for fragment in ("临时共享", "不会赠送", "每30分钟", "刷新教程", "仅在 App Store"):
                self.assertIn(fragment, rows[-1]["reply"])
            if len(rows) > 1:
                self.assertNotEqual(rows[0]["reply"], rows[-1]["reply"])

    def test_location_question_is_not_a_completed_login(self):
        for gap in (500, 15000):
            for msg in ("登录自己的 Apple ID 还是共享账号", "可以登在设置里吗", "可以登录系统设置吗",
                        "可以在系统设置里登录吗"):
                row = chat("苹果账号", msg, gap=gap)[-1]
                self.assertEqual((row["topic"], row["outcome"]), ("商店登录入口", "answered"))
                self.assertIn("仅在 App Store", row["reply"])
            for msg in ("我误登了系统设置", "我登录到系统设置了", "在系统设置里登录了"):
                self.assertTrue(chat("苹果账号", msg, gap=gap)[-1]["handoff"])

    def test_sensitive_material_after_location_question(self):
        row = chat("发声位置验证错误", "发生未知验证错误", "在系统设置里", "123456")[-1]
        self.assertEqual(row["topic"], "敏感资料")
        self.assertIsNone(row["reply"])
        self.assertNotIn("123456", str(row))

    def test_site_identity_and_missing_plan(self):
        pair = ("兔子冲浪和你这个是一家吗", "怎么账号不一样的？")
        for gap in (500, 15000):
            row = chat(*pair, gap=gap)[-1]
            self.assertIn("不互通", row["reply"])
            self.assertNotIn("订单号", row["reply"])
            self.assertFalse(row["handoff"])
        first, _, comparison, missing = chat(*pair, "原来是兔子，现在是云猫", "原站查不到套餐")
        self.assertIn("无法确认", first["reply"])
        self.assertNotIn("http", comparison["reply"])
        self.assertEqual((missing["topic"], missing["outcome"]), ("原站核实", "handoff"))

    def test_nudge_never_guesses_a_site(self):
        first, again, nudge, known = chat("网站打不开", "我另外一个手机进不去", "客服客服客服", "兔子")
        self.assertTrue(again["repeat"])
        self.assertNotEqual(first["reply"], nudge["reply"])
        self.assertNotIn("http", nudge["reply"])
        self.assertEqual(known["topic"], "网站主站")
        self.assertIn("兔子", known["reply"])
        self.assertTrue(chat("网站打不开", "客服客服客服", "不记得")[-1]["handoff"])

    def test_answer_new_detail_after_duplicate(self):
        for first, same, new, topic in (
            ("无法修改密码", "修改密码", "在哪里改密码", "网站密码"),
            ("给我一个安卓推特下载", "给我一个推特x的下载链接", "商店找不到", "应用下载"),
            ("使用教程", "怎么下载客户端", "一键导入在哪里", "导入步骤"),
        ):
            sent, blocked, detail = chat(first, same, new)
            self.assertTrue(blocked["repeat"])
            self.assertIsNone(blocked["reply"])
            self.assertEqual((detail["topic"], detail["outcome"]), (topic, "answered"))
            self.assertNotEqual(sent["reply"], detail["reply"])
            if topic == "应用下载":
                self.assertIn("安卓", sent["reply"])
                self.assertNotIn("http", sent["reply"] + detail["reply"])

    def test_update_screenshot_after_delivered_question(self):
        for msg in ("截图就是上面的了", "截图就在上面", "截图已经发过了", DETAILS):
            follow, later = chat(*UPDATE, msg, "下载网页拒绝访问 下载不了")[-2:]
            self.assertEqual((follow["topic"], follow["outcome"]), ("截图核实", "handoff"))
            self.assertNotIn("已收到", follow["reply"])
            self.assertNotIn("example.org", str(follow))
            self.assertEqual(later["outcome"], "paused")
            self.assertFalse(chat(*UPDATE, msg, gap=500)[-1]["handoff"])
            self.assertFalse(chat(msg)[-1]["handoff"])
        items = [user(i * 15000, text) for i, text in enumerate(UPDATE)]
        self.assertFalse(replay_session(items + [user(800000, DETAILS)], {})[-1]["handoff"])
        self.assertFalse(chat(*UPDATE, "邮箱user@example.org 设备系统Windows和Android")[-1]["handoff"])
        for msg in ("没发截图", "截图还没发", "截图不是上面的"):
            self.assertFalse(chat(*UPDATE, msg)[-1]["handoff"])

    def test_bare_app_timeout_needs_a_stage_before_network_comparison(self):
        for detail, expected in (("打开网页", "网页访问排查"), ("更新订阅时", "热点导入"), ("节点测速", "网络对照结果")):
            for first in ("GPT 反复重新连接", "怎么都上不了呢？GPT"):
                rows = replay_session([user(0, first), user(35000, "提示 Timeout"),
                                       user(160000, "超时"), user(171000, detail)], {"用不了|上不了": "排查"})
                self.assertEqual(rows[1]["topic"], "超时位置")
                self.assertTrue(rows[2]["repeat"])
                self.assertEqual(rows[3]["topic"], expected)
                self.assertFalse(rows[3]["handoff"])
