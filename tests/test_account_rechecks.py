"""Synthetic account follow-ups, using the same turn selection as live delivery."""

import unittest

from replay import replay_session
from support import route
from tests.test_replay import user


def chat(*messages, gap=6000):
    return replay_session([user(i * gap, message) for i, message in enumerate(messages)], {})


class AccountRecheckTests(unittest.TestCase):
    def test_logout_warning_accepts_location_and_activation_lock(self):
        for text in ("系统设置", "在手机设置里面", "显示在设置顶部", "设置里显示的是别人的账号",
                     "设置顶部是别人的", "提示激活锁", "不是商店"):
            for gap in (300, 6000):
                with self.subTest(text=text, gap=gap):
                    last = chat("苹果账号退出不了", text, gap=gap)[-1]
                    self.assertEqual((last["topic"], last["outcome"]), ("误登系统账号", "handoff"))
                    self.assertIn("不要抹掉", last["reply"])
        self.assertEqual(chat("苹果账号退出不了", "是 App Store")[-1]["topic"], "商店退出")

    def test_logout_location_is_contextual_and_requires_positive_evidence(self):
        for text in ("不是在系统设置", "设置顶部是我自己的账号", "系统设置里没有陌生账号",
                     "系统设置里不是共享账号", "如果系统设置里有陌生账号怎么办", "没有激活锁",
                     "网站设置", "只在 App Store 登录的"):
            with self.subTest(text=text):
                self.assertFalse(route(text, {}, "登录提醒").handoff)
        for prior in (None, "网站登录", "苹果账号", "个人苹果账号"):
            self.assertFalse(route("系统设置", {}, prior).handoff)

    def test_missing_reset_message_after_password_instructions(self):
        for text in ("我邮箱收不到邮件了，无法找回密码", "收不到邮件", "找回密码的邮件没收到",
                     "垃圾箱也没收到", "重置邮件一直收不到"):
            with self.subTest(text=text):
                first, missing, next_turn = chat("我改不了密码", text, "在吗")
                self.assertEqual(first["topic"], "网站密码")
                self.assertEqual((missing["topic"], missing["outcome"]), ("密码邮件核实", "handoff"))
                self.assertFalse(missing["repeat"])
                self.assertNotIn("忘记密码", missing["reply"])
                self.assertIn("请勿发送", missing["reply"])
                self.assertEqual(next_turn["outcome"], "paused")

    def test_first_missing_email_and_unrelated_email_are_different(self):
        first, again = chat("我邮箱收不到邮件了，无法找回密码", "仍然收不到邮件")
        self.assertEqual((first["topic"], first["outcome"]), ("网站密码", "answered"))
        self.assertIn("拦截记录", first["reply"])
        self.assertTrue(again["handoff"])
        for text in ("收不到邮件", "我邮箱收不到邮件了，无法找回密码"):
            merged, = chat("我改不了密码", text, gap=300)
            self.assertEqual(merged["reply"], first["reply"])
        for text in ("如果我收不到邮件怎么办", "不是收不到邮件，是链接打不开", "收不到订单邮件",
                     "没有收到注册邮件", "我自己的 Apple ID 找回密码收不到邮件", "收不到邮箱验证码"):
            with self.subTest(text=text):
                self.assertNotEqual(route(text, {}, "网站密码").topic, "密码邮件核实")
        self.assertNotEqual(route("收不到邮件", {}, "商店登录").topic, "密码邮件核实")

    def test_account_correction_asks_which_step_then_honors_failures(self):
        correction = "是共享账号id用不了不是节点"
        for stage in ("登录失败", "下载失败", "点登录就失败", "登录后点下载才失败", "刷新了还是不行", "重试后还是失败",
                      "换了三个账号还是不行", "验证失败", "提示账号被锁定"):
            with self.subTest(stage=stage):
                first, detail, question, review = chat(
                    "共享账号用不了", "是安装Shadowrocket的账号", correction, stage
                )
                self.assertEqual((question["topic"], question["outcome"]), ("商店登录", "answered"))
                self.assertIn("登录后", question["reply"])
                self.assertNotIn(question["reply"], (first["reply"], detail["reply"]))
                self.assertEqual((review["topic"], review["outcome"]), ("商店复查", "handoff"))

    def test_explicit_store_retry_and_other_account_types_are_not_corrections(self):
        self.assertTrue(route("共享账号换了两个还是用不了，不是节点", {}, "商店登录").handoff)
        for text, expected in (("我自己的苹果账号用不了，不是节点", "个人苹果账号"),
                               ("是网站账号用不了不是节点", "网站登录"),
                               ("是网站账号登不上", "网站登录"), ("官网密码错误", "网站密码")):
            with self.subTest(text=text):
                self.assertEqual(route(text, {}, "商店登录").topic, expected)
