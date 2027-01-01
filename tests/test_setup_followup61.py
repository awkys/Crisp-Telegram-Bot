"""Offline checks for two client-specific setup questions against broad keyword rules."""

import unittest

from replay import replay_session
from tests.test_replay import staff, user


RULES = {"nekobox|安卓": "安卓通用教程", "ios|苹果": "苹果通用教程",
         "导入|节点": "订阅通用教程", "配置|代理|直连": "代理通用教程"}
MISSING = "NekoBox 没有首页导入这个选项诶？在哪个位置？"
CONNECT = "然后有步骤吗 直接点连接？"
MODE = "配置代理直连场景我选哪个"
SYSTEM = "iOS 27.2.1"


def chat(*messages, gap=151000):
    return replay_session([user(i * gap, message) for i, message in enumerate(messages)], RULES)


class SetupFollowUpTests(unittest.TestCase):
    def test_missing_import_checks_the_app_before_login(self):
        for question in (MISSING, "NekoBox 首页没有导入选项", "我用的是 nekobox 里没找到首页的一键导入按钮"):
            with self.subTest(question=question):
                row, = chat(question)
                self.assertEqual(row["topic"], "客户端入口核对")
                for phrase in ("教程", "是不是 NekoBox", "账号登录版", "下载入口", "选节点连接", "不要发送"):
                    self.assertIn(phrase, row["reply"])

    def test_connection_steps_handle_empty_lists_and_merged_followups(self):
        for gap in (500, 151000):
            with self.subTest(gap=gap):
                rows = chat(MISSING, CONNECT, gap=gap)
                self.assertEqual(len(rows), 1 if gap == 500 else 2)
                last = rows[-1]
                self.assertEqual(last["topic"], "客户端入口核对")
                for phrase in ("NekoBox", "先登录", "选一个节点", "连接", "列表为空", "不要发送"):
                    self.assertIn(phrase, last["reply"])
                if len(rows) == 2:
                    self.assertNotEqual(rows[0]["reply"], last["reply"])
        self.assertNotEqual(chat(CONNECT)[0]["topic"], "客户端入口核对")
        self.assertNotEqual(chat(MISSING, CONNECT, gap=600000)[-1]["topic"], "客户端入口核对")

    def test_specific_mode_then_system_then_import(self):
        for question in (MODE, "配置、代理、直连、场景，我应该选哪一个？", "全局路由配置/代理/直连/场景怎么选择"):
            with self.subTest(question=question):
                first, follow, steps, obstacle = chat(question, SYSTEM, "保存好了，然后怎么导入节点？", "点了没反应")
                self.assertEqual(first["topic"], "配置模式选择")
                self.assertIn("选「配置」", first["reply"])
                self.assertIn("保存", first["reply"])
                self.assertEqual(follow["topic"], "iOS配置模式")
                self.assertIn("设备 iOS", follow["summary"])
                self.assertNotIn("27.2.1", str(follow))
                self.assertNotEqual(first["reply"], follow["reply"])
                self.assertEqual(steps["topic"], "导入步骤")
                for phrase in ("iOS", "一键导入", "更新节点", "请勿发送"):
                    self.assertIn(phrase, steps["reply"])
                self.assertEqual(obstacle["topic"], "导入未跳转")

    def test_merged_system_does_not_replace_specific_mode_question(self):
        for messages in ((MODE, SYSTEM), (SYSTEM, MODE), (MODE, "iOS", "27.2.1")):
            with self.subTest(messages=messages):
                row, = chat(*messages, gap=500)
                self.assertEqual(row["topic"], "iOS配置模式")
                self.assertIn("选「配置」", row["reply"])
                self.assertIn("保存", row["reply"])
        merged, = chat(MODE, SYSTEM, "怎么添加节点", gap=500)
        for phrase in ("配置", "保存", "iOS", "一键导入"):
            self.assertIn(phrase, merged["reply"])
        _, _, version, steps = chat(MODE, "iOS", "27.2.1", "导入节点")
        self.assertEqual(version["outcome"], "handled")
        self.assertIn("iOS", steps["reply"])

    def test_no_mode_advice_without_the_menu_or_recent_context(self):
        for question in ("配置代理怎么选", "全局代理还是直连", "配置模式怎么设置", SYSTEM, "代理直连场景",
                         "配置代理直连场景怎么切回直连", "NekoBox 登录不了", "首页没有导入选项"):
            with self.subTest(question=question):
                self.assertNotIn(chat(question)[0]["topic"], {"配置模式选择", "iOS配置模式", "客户端入口核对"})
        self.assertNotEqual(chat(MODE, SYSTEM, gap=600000)[-1]["topic"], "iOS配置模式")
        for follow in ("iOS 怎么下载", "iOS 订阅无法更新", "iOS 账号密码不对", "iOS版登录失败", "ios123456"):
            self.assertNotEqual(chat(MODE, follow)[-1]["topic"], "iOS配置模式")

    def test_privacy_handoff_and_human_pause_take_priority(self):
        for question in (MISSING, MODE):
            self.assertTrue(chat(question + "，请转人工")[0]["handoff"])
            self.assertTrue(chat(question, "我要退款", gap=500)[-1]["handoff"])
            row, = chat(question + "，验证码123456")
            self.assertEqual(row["topic"], "敏感资料")
            self.assertNotIn("123456", str(row))
        rows = replay_session([user(0, MODE), user(151000, SYSTEM), staff(160000, "选配置模式，保存"),
                               user(165000, "怎么导入节点")], RULES)
        self.assertEqual(rows[-1]["outcome"], "paused")
        self.assertIsNone(rows[-1]["reply"])
