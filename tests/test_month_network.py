"""Anonymous network complaints, with a recognized portal as a negative control."""

import unittest

from dialogue import is_device_detail
from replay import replay_session
from tests.test_replay import staff, user


def chat(*parts, gap=6000):
    rules = {"mac": "Windows 教程", "卡": "通用测速建议", "进不去": "网站提示"}
    return replay_session([user(i * gap, message) for i, message in enumerate(parts)], rules,
                          site_url="https://bnsrf.com/")


class MonthNetworkTests(unittest.TestCase):
    def test_failed_web_access_is_not_a_request_for_the_portal(self):
        first, failed = "太卡了 89m但是打不开网页", "还是很卡打不开网页"
        one, two = chat(first, failed, gap=188000)
        self.assertEqual(one["topic"], "网页访问排查")
        self.assertEqual((two["topic"], two["handoff"]), ("网络复查", True))
        merged, = chat(first, failed, gap=500)
        self.assertEqual(merged["topic"], one["topic"])
        for row in (one, two, merged, chat("你好，我的vpn显示正常，但是我打不开任何外网网址")[0]):
            self.assertNotIn("http", row["reply"])
            self.assertNotIn("域名", row["reply"])
        self.assertEqual(chat("我的电脑上进不去网站")[0]["topic"], "网站主站")

    def test_cellular_comparison_requires_a_working_wifi_and_specific_failure(self):
        message = "你好，我在Wi-Fi环境下，打开梯子，很顺畅。但是我用蜂窝流量的时候开梯子，基本上进不去。这是怎么回事呢。"
        comparison, = chat(message)
        self.assertEqual(comparison["topic"], "网络对照结果")
        self.assertIn("蜂窝数据", comparison["reply"])
        self.assertNotIn("http", comparison["reply"])
        self.assertTrue(chat(message, "移动 无论用哪个节点都慢")[-1]["handoff"])
        self.assertNotIn("换到热点", chat(message, "怎么解决")[-1]["reply"])
        self.assertFalse(chat(message, "如果无论用哪个节点都慢怎么办？")[-1]["handoff"])
        for text in ("Wi-Fi不正常，客户端手机流量用不了", "WiFi能用，手机流量进不去官网",
                     "如果 WiFi 正常，VPN 用手机流量连不上怎么办？", message + "我要退款"):
            self.assertNotEqual(chat(text)[0]["topic"], "网络对照结果")

    def test_latency_feedback_and_selection_after_recovery(self):
        first, follow = chat("为啥延迟都在300以上，有的还超时正常吗", "延迟还是很高，有的400多甚至还有500多的")
        self.assertEqual(first["topic"], "延迟读数")
        self.assertEqual(follow["topic"], "线路范围")
        self.assertIn("时段", follow["reply"])
        self.assertFalse(follow["handoff"])
        self.assertIn("数值较小", chat("可以用了 应该要选后面数字大的节点嘛")[0]["reply"])
        self.assertNotEqual(chat("客服回复延迟还是很高")[0]["topic"], "线路范围")

    def test_zero_rate_then_scope_with_details_never_echoes_customer_info(self):
        first, follow = chat("你好，为啥上下速度都为0呢？",
                             "网站名称example.org 邮箱user@example.org 设备系统 Mac OS 问题：所有线路，上下速度都是0了。")
        self.assertIn("没有数据传输", first["reply"])
        self.assertIn("所有线路", follow["reply"])
        self.assertNotIn("example.org", str(follow))
        self.assertFalse(follow["repeat"])
        self.assertFalse(follow["handoff"])
        self.assertTrue(chat("所有线路上下速度都是0", "已经对比了，一样没用")[-1]["handoff"])
        self.assertIn("普通网页", chat("所有线路上下速度都是0", "客户端显示已连接")[-1]["reply"])
        for text in ("所有线路，上下速度为0.5", "所有线路，上下速度为0，现在好了", "下载速度为0"):
            self.assertNotEqual(chat(text)[0]["topic"], "网络对照结果")

    def test_device_and_carrier_details_preserve_network_context(self):
        for line in ("在电信网络下", "使用的是移动宽带", "在中国联通网络下", "我只有手机"):
            self.assertTrue(is_device_detail(line))
        self.assertFalse(is_device_detail("不是电信网络"))
        first, phone, carrier = chat("网速很慢", "只有手机", "在电信网络下")
        self.assertEqual(first["topic"], "速度与选线")
        self.assertFalse(phone["handoff"])
        self.assertEqual(carrier["topic"], "资料补充")
        self.assertIn("运营商 电信", carrier["summary"])
        self.assertNotIn("运营商 移动", chat("网速很慢", "使用的是移动数据")[-1]["summary"])
        self.assertIn("运营商 移动", chat("网速很慢", "使用的是移动宽带")[-1]["summary"])

    def test_mac_errors_and_measurement_questions_do_not_trigger_windows(self):
        launch, = chat("mac显示本地API未准备好怎么解决")
        self.assertIn("macOS", launch["reply"])
        self.assertNotIn("Windows", launch["reply"])
        for status in ("timeout", "超时", "failed", "---"):
            row, = chat(f"macbook节点都是{status}。啥时候能有数字啊")
            self.assertEqual(row["topic"], "延迟读数")
            self.assertIn("测速", row["reply"])

    def test_dual_sim_details_after_staff_question_do_not_restart_diagnostics(self):
        row, = replay_session([staff(0, "哪个城市，电信吗"), user(620000, "福建 联通电信2张卡")], {"卡": "测速"})
        self.assertEqual(row["topic"], "资料补充")
        self.assertIsNone(row["reply"])
        self.assertFalse(row["handoff"])
        self.assertNotEqual(chat("联通和电信两张卡都特别卡")[0]["topic"], "资料补充")
