"""Anonymized turn shapes with synthetic keywords, no external services."""

import unittest

from install_followup import install_followup
from support import Reply, compact, route


class InstallFollowupTests(unittest.TestCase):
    keywords = {"下载|软件": "下载指引", "电脑": "通用电脑教程", "app": "通用软件指引", "卡|慢": "连接速度"}

    def decide(self, text, previous=None):
        answer = route(text, self.keywords, previous)
        return install_followup(compact(text), previous, answer) or answer

    def test_completed_download_then_cannot_launch(self):
        first = self.decide("我已经下载完了")
        self.assertEqual(first.topic, "下载后操作")
        launch = self.decide("但是软件打不开", first.topic)
        self.assertEqual(launch.topic, "启动排查")
        self.assertIn("安装包", launch.content)
        self.assertNotIn("订阅", launch.content)
        self.assertTrue(self.decide("还是打不开", launch.topic).handoff)

    def test_restatement_does_not_repeat_import_or_generic_greeting(self):
        self.assertTrue(self.decide("我现在 APP 下载完了", "启动排查").silent)
        explanation = self.decide("这是什么原因？", "启动排查")
        self.assertEqual(explanation.topic, "安装后打不开")
        self.assertTrue(self.decide("还是点不开", explanation.topic).handoff)

    def test_mobile_success_and_desktop_failure(self):
        self.assertTrue(self.decide("手机可以用", "已购买").silent)
        for text in ("电脑打不开", "手机能用，电脑打不开", "买了 手机可以用 但是电脑软件打不开"):
            with self.subTest(text=text):
                answer = self.decide(text, "已购买")
                self.assertEqual(answer.topic, "电脑启动")
                self.assertIn("Windows", answer.content)
                self.assertIn("macOS", answer.content)
                self.assertFalse(answer.check_renewal)
                self.assertNotIn("付款", answer.content)

    def test_slow_download_then_unknown_file_location(self):
        question = self.decide("它为什么下载这么慢")
        self.assertEqual(question.topic, "速度澄清")
        simpler = self.decide("啥", question.topic)
        self.assertEqual(simpler.topic, question.topic)
        self.assertNotEqual(simpler.content, question.content)
        self.assertIn("安装慢", simpler.content)
        step = self.decide("我说这个 App 下载的", question.topic)
        self.assertEqual(step.topic, "下载速度")
        name = self.decide("这个 App 叫什么名字？", step.topic)
        self.assertEqual(name.topic, "客户端选择")
        for text in ("我下载下来找不到了", "找不到了", "安装后找不到图标"):
            with self.subTest(text=text):
                answer = self.decide(text, name.topic)
                self.assertEqual(answer.topic, "定位下载")
                self.assertIn("下载记录", answer.content)
                self.assertNotIn("导入", answer.content)
        self.assertTrue(self.decide("还是找不到", "定位下载").handoff)

    def test_loading_only_when_connection_context_is_known(self):
        first = self.decide("一直显示加载中", "连接故障")
        self.assertEqual(first.topic, "连接加载")
        self.assertIn("点击连接后", first.content)
        self.assertTrue(self.decide("仍然加载中", first.topic).handoff)
        self.assertNotEqual(self.decide("一直显示加载中", "网站登录").topic, first.topic)

    def test_request_for_alternative_download_does_not_guess_url(self):
        answer = self.decide("下载的 FlClash 打不开，能否提供 Clash Verge 的下载地址？")
        self.assertEqual(answer.topic, "客户端选择")
        self.assertIn("Clash Verge", answer.content)
        self.assertNotIn("http", answer.content)

    def test_keep_standalone_questions_and_safety_boundaries(self):
        for text, previous in (
            ("手机不能用", "已购买"), ("电脑打不开网页", "下载后操作"),
            ("这个网站打不开", "启动排查"), ("登录一直显示加载中", "连接故障"),
            ("软件下载完了，密码找不到了", "下载后操作"), ("我找不到了", "网站找回"),
            ("转人工", "下载安装"), ("验证码 123456", "客户端选择"),
            ("官网密码忘了", "定位下载"), ("安装后打不开，申请退款", "下载后操作"),
            ("下载完成后需要重新购买吗", "已购买"), ("下载速度太慢了，节点全部超时", "下载速度"),
        ):
            with self.subTest(text=text):
                answer = route(text, self.keywords, previous)
                self.assertIsNone(install_followup(compact(text), previous, answer))
        self.assertIsNone(install_followup("还是打不开", "启动排查", Reply("人工", "请等待", handoff=True)))
        self.assertIsNone(install_followup("下载完了", "下载安装", Reply("敏感资料", None, silent=True)))
