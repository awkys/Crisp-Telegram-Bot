"""Synthetic replays with broad legacy keywords, without external services."""

import unittest

from install_followup import install_followup
from support import Reply, compact
from tests.test_replay import replay_session, staff, user


class AppUpdateTests(unittest.TestCase):
    keywords = {"抖音|tiktok|ins": "请选择节点", "下载": "下载教程"}

    def test_update_after_staff_question_then_immediate_reask(self):
        first, again = replay_session([
            staff(0, "想下载什么应用呢？"),
            user(720000, "更新一下ins和tik tok"),
            user(761000, "更新一下ins和tik tok"),
        ], self.keywords)
        self.assertEqual(first["topic"], "应用更新")
        for phrase in ("官方应用商店", "原下载账号", "不要反复登录", "不要卸载"):
            self.assertIn(phrase, first["reply"])
        self.assertNotRegex(first["reply"], "节点|付费|教程|30分钟")
        self.assertTrue(again["repeat"])
        self.assertIsNone(again["reply"])

    def test_update_variants_and_explicit_shared_download_account(self):
        for parts in (["更新一下", "ins 和 Tik Tok"], ["Instagram 怎么升级？"], ["请问如何更新抖音"]):
            with self.subTest(parts=parts):
                row, = replay_session([user(i * 500, part) for i, part in enumerate(parts)], self.keywords)
                self.assertEqual(row["topic"], "应用更新")
                self.assertNotIn("教程", row["reply"])
        row, = replay_session([user(0, "我想用教程里的共享账号更新 Instagram")], self.keywords)
        for phrase in ("原下载账号", "付费后", "刷新教程页面", "每30分钟", "仅在 App Store 登录"):
            self.assertIn(phrase, row["reply"])

    def test_download_or_import_is_a_new_question_after_first_use(self):
        for rules in ({}, self.keywords):
            with self.subTest(rules=rules):
                _, first, clarify, repeated = replay_session([
                    user(0, "请问怎么用"), user(20000, "这个网址"),
                    user(133000, "这些是下载还是？"), user(153000, "这些是下载还是？"),
                ], rules)
                self.assertEqual(first["topic"], "首次使用")
                self.assertEqual(clarify["outcome"], "answered")
                self.assertNotEqual(first["reply"], clarify["reply"])
                for phrase in ("按钮", "下载客户端", "一键导入", "不用重复下载"):
                    self.assertIn(phrase, clarify["reply"])
                self.assertTrue(repeated["repeat"])

    def test_no_override_of_other_intents_or_sensitive_turns(self):
        for text in ("抖音卡", "更新ins后打不开", "TikTok 更新订阅失败", "更新订阅",
                     "ins升级后账号被锁", "共享苹果账号更新密码", "更新ins，转人工", "下载不了怎么办"):
            with self.subTest(text=text):
                self.assertIsNone(install_followup(compact(text), "首次使用", Reply("原规则", "原答复")))
        self.assertIsNone(install_followup("这些是下载还是?", "网站登录", Reply("原规则", "原答复")))
        for reply in (Reply("人工", "请稍候", handoff=True), Reply("敏感资料", None, silent=True)):
            self.assertIsNone(install_followup("更新ins", None, reply))

    def test_ios_compatibility_question_and_subsequent_failure(self):
        rows = replay_session([
            user(0, "原来那个小火箭不能用了吗"), user(10000, "需要下载新的？"),
            user(20000, "？"), user(30000, "小火箭不能用了？"), user(40000, "Shadowrocket不能用了吗"),
            user(50000, "版本一致，小火箭还是不能用了"),
        ], {"小火箭": "通用指引", "不能用": "选节点"})
        for phrase in ("当前站点", "iOS 教程", "客户端名称和版本", "旧版不兼容", "按教程安装新版"):
            self.assertIn(phrase, rows[0]["reply"])
        self.assertIn("无需重复下载", rows[1]["reply"])
        self.assertTrue(all(row["repeat"] for row in rows[3:5]))
        self.assertEqual(rows[-1]["outcome"], "handoff")
        for text in ("xxx不能用了吗", "其他软件不能用了吗", "小火箭连不上", "小火箭不能用了"):
            self.assertIsNone(install_followup(text, None, Reply("连接故障", "排查")))

    def test_android_x_request_keeps_platform_across_reasks(self):
        for gap in (500, 12000):
            with self.subTest(gap=gap):
                rows = replay_session([
                    user(0, "给我一个安卓推特下载"), user(gap, "给我一个推特x的下载链接"),
                ], self.keywords)
                self.assertIn("安卓", rows[0]["reply"])
                self.assertIn("官方应用商店搜索 X", rows[0]["reply"])
                self.assertNotRegex(rows[0]["reply"], "App Store|苹果|http")
                self.assertEqual(len(rows), 1 if gap == 500 else 2)
                if gap == 12000:
                    self.assertTrue(rows[-1]["repeat"])
        _, switched = replay_session([
            user(0, "给我一个安卓推特下载"), user(10000, "给我一个苹果推特的下载链接"),
        ], self.keywords)
        self.assertNotIn("安卓", switched["reply"])
        self.assertFalse(switched["repeat"])
