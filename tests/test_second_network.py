"""Replay anonymized follow-ups with synthetic keyword rules and no services."""

import unittest

from replay import replay_session
from tests.test_replay import staff, user


RULES = {"安卓|android": "安卓教程", "Windows|mac": "电脑教程", "如何使用|下载|客户端": "通用教程"}
DOMESTIC = "这样连接后，我中国的软件老是断网"


def chat(*parts, gap=6000):
    return replay_session([user(i * gap, part) for i, part in enumerate(parts)], RULES)


class SecondNetworkTests(unittest.TestCase):
    def test_local_apps_failing_after_connection_require_a_mode_check(self):
        for report in (DOMESTIC, "连接后国内应用经常掉线", "打开VPN后，国内的App无法联网怎么办？"):
            row, = chat(report)
            self.assertEqual(row["topic"], "应用对比")
            self.assertIn("全局", row["reply"])
            self.assertIn("规则", row["reply"])
            self.assertNotIn("更新订阅", row["reply"])
            self.assertFalse(row["handoff"])
        for gap in (500, 6000):
            failed = chat(DOMESTIC, "切到规则模式后还是断网", gap=gap)[-1]
            self.assertTrue(failed["handoff"])
            recovered = chat(DOMESTIC, "切到规则模式后能用了", gap=gap)[-1]
            self.assertIsNone(recovered["reply"])
            self.assertFalse(recovered["handoff"])
        self.assertIsNone(chat(DOMESTIC + "，切到规则模式后能用了")[0]["reply"])
        for report in ("断开后国内软件老是断网", "连接后国外软件断网", "连接后国内软件没有断网",
                       "如果连接后国内软件断网怎么办", "国内应用断网", DOMESTIC + "，申请退款"):
            self.assertNotEqual(chat(report)[0]["topic"], "应用对比")
        self.assertFalse(chat(DOMESTIC, "如果换成规则模式还是断网怎么办？")[-1]["handoff"])

    def test_email_and_device_fields_are_not_an_android_download_request(self):
        reports = ("萌猫加速 user@example.org Windows和Android",
                   "邮箱user@example.org 设备系统Windows和Android 名称测试软件 截图就是上面的了")
        for report in reports:
            for row in (chat(report)[0], chat(*report.split(), gap=500)[0]):
                self.assertEqual(row["topic"], "资料补充")
                self.assertIsNone(row["reply"])
                self.assertFalse(row["handoff"])
                self.assertNotIn("example.org", str(row))
                self.assertNotIn("测试软件", str(row))
        for suffix in ("能同时使用吗？", "怎么下载？", "无法连接", "，我要退款"):
            self.assertNotEqual(chat(reports[0] + suffix)[0]["topic"], "资料补充")
        self.assertTrue(chat(reports[1] + "，转人工")[0]["handoff"])
        self.assertEqual(chat(reports[0] + "，验证码123456")[0]["topic"], "敏感资料")
        for question, topic in (("怎么安装", "客户端选择"), ("Windows无法启动怎么办", "启动排查"),
                                ("Windows和Android能同时用吗？", "设备限制")):
            row, = chat(reports[1], question, gap=500)
            self.assertEqual(row["topic"], topic)
            self.assertNotIn("example.org", str(row))

    def test_download_completed_but_click_does_nothing(self):
        first, follow = chat("兔子的客户端下载了 点了没反应是为什么", "还是没反应")
        self.assertEqual(first["topic"], "启动排查")
        self.assertIn("安装包", first["reply"])
        self.assertNotIn("订阅", first["reply"])
        self.assertTrue(follow["handoff"])
        retry = chat("兔子的客户端下载了点了没反应", "兔子的客户端下载了，点了还是没反应")[-1]
        self.assertEqual((retry["topic"], retry["handoff"]), ("启动复查", True))
        merged, = chat("兔子的客户端下载了", "点了没反应是为什么", gap=500)
        self.assertEqual(merged["topic"], first["topic"])
        for prompt in ("兔子客户端下载按钮点了没反应", "兔子的客户端下载了点登录没反应",
                       "兔子的客户端下载了点了没反应，退款"):
            self.assertNotEqual(chat(prompt)[0]["topic"], first["topic"])

    def test_all_connections_failed_after_specific_staff_guidance(self):
        for instruction in ("请换个节点再试试", "全局路由改成配置模式", "再连接试试"):
            paused, failed = replay_session([
                staff(0, instruction), user(480000, "还是不行"), user(625000, "但都连不上"),
            ], RULES)
            self.assertEqual(paused["outcome"], "paused")
            self.assertEqual(failed["topic"], "网络复查")
            self.assertTrue(failed["handoff"])
            self.assertNotIn("更新订阅", failed["reply"])
        generic, = replay_session([staff(0, "发个截图试试"), user(625000, "但都连不上")], RULES)
        self.assertFalse(generic["handoff"])
        self.assertEqual(generic["topic"], "网络信息补充")
        self.assertFalse(chat("但都连不上")[0]["handoff"])
        expired, = replay_session([staff(0, "请换个节点"), user(86400000, "但都连不上")], RULES)
        self.assertFalse(expired["handoff"])
        for prompt in ("如果都连不上怎么办？", "但都连不上吗？"):
            row, = replay_session([staff(0, "请换一个节点"), user(610000, prompt)], RULES)
            self.assertFalse(row["handoff"])
        recovered, = replay_session([staff(0, "请换一个节点"), user(610000, "但都连不上，现在能用了")], RULES)
        self.assertIsNone(recovered["reply"])
        self.assertFalse(recovered["handoff"])
