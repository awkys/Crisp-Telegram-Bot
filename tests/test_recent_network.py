"""Network comparisons, including narrow controls for unrelated support issues."""

import unittest

from network_followup import network_followup
from replay import replay_session
from support import Reply, compact
from tests.test_replay import staff, user


RULES = {"全局": "通用模式说明", "mac": "Windows 教程", "节点": "通用选线", "网": "网站说明"}


def chat(*messages, gap=6000):
    return replay_session([user(i * gap, text) for i, text in enumerate(messages)], RULES)


class RecentNetworkTests(unittest.TestCase):
    def test_no_internet_report_during_import(self):
        first, follow = chat("一直无法导入节点怎么回事老说没有互联网连接", "还是报错")
        self.assertEqual((first["topic"], follow["topic"]), ("热点导入", "导入复查"))
        self.assertFalse(first["handoff"])
        self.assertTrue(follow["handoff"])
        self.assertTrue(chat("导入订阅显示没有互联网连接，换了手机热点也一样")[0]["handoff"])

    def test_import_error_after_switching_networks(self):
        for gap in (300, 6000):
            for report in ("切换手机热点，导入订阅还是报错", "我已经换到个人热点后重新导入配置仍然失败"):
                with self.subTest(gap=gap, report=report):
                    rows = chat("导入订阅报错", report, gap=gap)
                    self.assertEqual(rows[-1]["outcome"], "handoff")
                    self.assertIn(rows[-1]["topic"], {"导入复查", "排查后仍失败"})
                    self.assertNotIn("切换手机热点", rows[-1]["reply"])
        failed, = chat("切换手机热点，导入订阅还是报错")
        self.assertTrue(failed["handoff"])
        self.assertIn("不用再换网络", failed["reply"])
        first, second, third = chat("导入失败", "还是报错", "再试还是报错")
        self.assertEqual(first["topic"], "导入失败")
        self.assertEqual(second["outcome"], "handoff")
        self.assertEqual(third["outcome"], "paused")
        for line in ("还是报错", "如果切换手机热点，导入订阅还是报错怎么办？",
                     "还没切换手机热点，导入订阅还是报错", "切换手机热点，导入订阅已经好了"):
            self.assertFalse(chat(line)[0]["handoff"])

    def test_completed_line_comparisons_need_no_more_tutorials(self):
        for message, prior in (
            ("换日本的节点还是这样", "应用对比"),
            ("这个换日本的节点还是这样啊", None),
            ("这是换节点的问题吗，感觉不像是，换了其他的都一样", "网络中断"),
            ("换了也不太行啊，都试过来了", "线路范围"),
        ):
            with self.subTest(message=message):
                result = network_followup(compact(message), prior, Reply("用不了", "通用排查"))
                self.assertEqual(result.topic, "网络复查")
                self.assertTrue(result.handoff)
        previous = staff(0, "试试其他节点")
        after, = replay_session([previous, user(660000, "这用德国的全局也是这样啊")], RULES)
        self.assertEqual(after["outcome"], "handoff")
        self.assertNotIn("模式说明", after["reply"])
        for msg in ("换日本的节点还是这样吗？", "如果用德国全局也不行怎么办？", "我的网站打不开",
                    "换了日本的节点好了", "目前还没换日本的节点还是这样", "其他软件不行，换了其他的都一样"):
            self.assertIsNone(network_followup(compact(msg), "应用对比", Reply("未匹配", None)))
        self.assertFalse(chat("换了其他的都一样")[0]["handoff"])

    def test_interruption_and_periodic_drop_get_distinct_followups(self):
        first, follow = chat("今天 VPN 好差，时断时续的", "基本上就是用两分钟断一会儿这样")
        self.assertIn("多久", first["reply"])
        self.assertIn("断线", follow["reply"])
        self.assertFalse(follow["repeat"])
        self.assertFalse(follow["handoff"])
        question, periodic = chat("您好，网络问题", "就跟定时掉线一样")
        self.assertIn("导入订阅", question["reply"])
        self.assertIn("所有节点", periodic["reply"])
        self.assertNotEqual(chat("网站进不去，网络问题吗")[0]["topic"], "网络信息补充")
        self.assertNotEqual(chat("游戏时断时续")[0]["topic"], "网络中断")

    def test_desktop_subscription_and_mac_status(self):
        for message in ("为什么 Windows 上的订阅经常超时，我苹果手机上还能用", "电脑节点测速超时，但手机正常"):
            result, = chat(message)
            self.assertEqual(result["topic"], "设备对比")
            self.assertIn("同一个 Wi-Fi", result["reply"])
            self.assertNotIn("购买", result["reply"])
        for message in ("在 Mac 上哪里看显示是否连接呀", "Mac 怎么查看是否连接成功？"):
            result, = chat(message)
            self.assertIn("菜单栏", result["reply"])
            self.assertNotIn("Windows", result["reply"])
        self.assertNotEqual(chat("Mac 上官网访问不了")[0]["topic"], "连接确认")

    def test_known_working_desktop_does_not_prompt_mode_setup(self):
        first, second, final = chat("节点用全局访问全部显示超时", "电脑上的可以全局",
                                    "现在用的电脑可以全局，但手机平板都不行，只能用规则")
        self.assertEqual(first["topic"], "连接故障")
        self.assertEqual(second["topic"], "设备对比")
        self.assertIn("手机或平板", second["reply"])
        self.assertIn("继续用规则模式", final["reply"])
        self.assertNotIn("通用模式说明", final["reply"])
        self.assertFalse(final["repeat"])
        self.assertNotEqual(chat("电脑上的可以全局吗")[0]["topic"], "设备对比")

    def test_manual_privacy_and_payment_intents_still_win(self):
        for line in ("切换手机热点导入订阅还是报错，转人工", "换了日本节点还是这样，我想退款",
                     "还没登录网站，换了其他的都一样", "支付异常，换了其他的都一样", "验证码123456"):
            with self.subTest(line=line):
                self.assertIsNone(network_followup(compact(line), "网络中断", Reply("未匹配", None)))
