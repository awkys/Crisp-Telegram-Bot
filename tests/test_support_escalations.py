"""Synthetic regressions for escalation, account context and reply cooldowns."""

import unittest

from replay import replay_session
from support import route


def replay(*messages, gap=5000):
    return replay_session([
        {"from": "user", "type": "text", "timestamp": i * gap, "content": message}
        for i, message in enumerate(messages)
    ], {})


class SupportEscalationTests(unittest.TestCase):
    def test_explicit_refund_after_a_complaint_pauses_automation(self):
        for text in ("不想用了，我要退款", "我要退款，不需要再试了", "怎么还是不行，我要退款", "怎么还是不行我要退款",
                     "你们怎么回事，给我退款", "我申请退款，怎么不回复", "请将费用退回",
                     "可以帮我退款吗", "请问能不能帮我申请退款？"):
            with self.subTest(text=text):
                request, follow = replay(text, "节点超时")
                self.assertEqual((request["topic"], request["outcome"]), ("退款", "handoff"))
                self.assertEqual(follow["outcome"], "paused")

    def test_refund_enquiries_negations_and_hypotheticals(self):
        for text in ("怎么申请退款", "如何自己申请退款", "申请退款怎么操作", "可以退款吗",
                     "申请退款需要什么资料", "如果还是不行，我想退款", "我要取消申请退款", "不要帮我退款",
                     "我不要你帮我退款", "不是申请退款，我想升级", "我不想申请退款，我要升级"):
            with self.subTest(text=text):
                self.assertFalse(route(text, {}).handoff)

    def test_apple_password_rejection_uses_the_download_account_context(self):
        for error in ("苹果密码不对", "苹果的密码错误", "教程里的苹果密码不正确"):
            for gap in (200, 5000):
                with self.subTest(error=error, gap=gap):
                    result = replay("苹果账号", error, gap=gap)[-1]
                    self.assertEqual(result["topic"], "商店登录")
                    self.assertIn("刷新教程页面", result["reply"])
                    self.assertIn("每30分钟", result["reply"])
                    self.assertNotIn("忘记密码", result["reply"])
        first, second = replay("教程里的苹果密码不对", "苹果密码还是不对")
        self.assertEqual(first["topic"], "商店登录")
        self.assertEqual((second["topic"], second["outcome"]), ("商店复查", "handoff"))

    def test_personal_and_site_passwords_do_not_use_download_accounts(self):
        for text, expected in (("我自己的苹果密码不对", "个人苹果账号"),
                               ("我的苹果账号密码错误", "个人苹果账号"),
                               ("原网站密码错误", "网站密码"), ("邮箱密码不对", "网站密码")):
            with self.subTest(text=text):
                self.assertEqual(route(text, {}, "商店登录").topic, expected)
        self.assertEqual(route("苹果密码不对", {}).topic, "登录排查")

    def test_payment_followup_requires_review_before_repeat_suppression(self):
        for follow in ("订单已支付，但还是没到账", "订单显示已支付，套餐仍未生效",
                       "我等了半个小时了还没到账", "我这笔订单怎么还没到账",
                       "付费后套餐一直没有生效"):
            with self.subTest(follow=follow):
                first, review, after = replay("付款没到账", follow, "你好")
                self.assertEqual((first["topic"], first["outcome"]), ("付款未生效", "answered"))
                self.assertEqual((review["topic"], review["outcome"]), ("到账核实", "handoff"))
                self.assertFalse(review["repeat"])
                self.assertEqual(after["outcome"], "paused")

    def test_order_context_does_not_override_exceptions_or_assume_a_charge(self):
        for text in ("如果订单已支付，但还是没到账怎么办", "订单未支付，套餐还没生效",
                     "没有扣款", "已支付，苹果账号没刷新", "已经到账了，怎么导入"):
            with self.subTest(text=text):
                self.assertFalse(route(text, {}, "付款未生效").handoff)
        self.assertFalse(route("订单显示已支付，套餐仍未生效", {}).handoff)
        self.assertEqual(route("还没到账，我要退款", {}, "付款未生效").topic, "退款")

    def test_login_prevents_renewal_before_payment_can_start(self):
        for gap in (200, 5000):
            result = replay("密码忘了", "需要重制密码，登录不上无法续费", gap=gap)[-1]
            self.assertEqual(result["topic"], "网站密码")
            self.assertIn("注册邮箱", result["reply"])
            self.assertNotIn("扣款", result["reply"])
        for text in ("微信支付失败", "改好密码了，付款页面显示支付失败", "支付密码忘了无法续费"):
            self.assertEqual(route(text, {}, "网站密码").topic, "支付失败")

    def test_repeated_password_page_failure_is_not_suppressed(self):
        for more in ("修改密码的网址还是打不开", "还是打不开", "最新的链接也失效了"):
            first, review, after = replay("您好，更改密码的网址打不开", more, "你好")
            self.assertEqual(first["topic"], "密码链接排查")
            self.assertEqual((review["topic"], review["outcome"]), ("密码链接核实", "handoff"))
            self.assertIn("不要发送", review["reply"])
            self.assertNotIn("复制", review["reply"])
            self.assertEqual(after["outcome"], "paused")
        self.assertFalse(route("订阅链接打不开", {}, "密码链接排查").handoff)
        self.assertEqual(route("修改密码的邮件链接打不开", {}).topic, "网站密码")

    def test_ambiguous_apple_error_and_shared_account_lock(self):
        error = route("登陆苹果显示错误", {"苹果|错误": "导入"})
        self.assertEqual(error.topic, "登录排查")
        self.assertIn("App Store", error.content)
        self.assertNotIn("导入", error.content)
        account, locked = replay("好几个共享账号都显示未知错误", "还是不行，提示账号锁定了要重置密码")
        self.assertEqual(account["topic"], "商店登录")
        self.assertEqual((locked["topic"], locked["outcome"]), ("商店复查", "handoff"))
        self.assertNotIn("注册邮箱", locked["reply"])
        self.assertIn("不要重置", locked["reply"])
        for text in ("网站账号被锁了要重置密码", "我自己的 Apple ID 被锁了要重置密码"):
            self.assertNotEqual(route(text, {}, "商店登录").topic, "商店复查")

    def test_download_account_detail_preserves_store_context(self):
        first, detail, follow, failed = replay("共享账号不能用", "是下载 Shadowrocket 的账号",
                                               "是共享账号用不了，不是节点", "刷新了还是登不上")
        self.assertEqual([first["topic"], detail["topic"]], ["商店登录", "商店登录"])
        self.assertNotEqual(first["reply"], detail["reply"])
        self.assertIn("App Store", detail["reply"])
        self.assertEqual((follow["topic"], follow["outcome"]), ("商店登录", "answered"))
        self.assertNotEqual(detail["reply"], follow["reply"])
        self.assertNotIn("订阅", follow["reply"])
        self.assertEqual((failed["topic"], failed["outcome"]), ("商店复查", "handoff"))

    def test_wrong_apple_login_requires_location_evidence(self):
        mistaken = "我登错了，登成了 Apple ID"
        first, second = replay(mistaken, "不是商店")
        self.assertEqual(first["topic"], "登录位置确认")
        self.assertFalse(first["handoff"])
        self.assertIn("App Store", first["reply"])
        for result in (second, replay(mistaken, "不在 App Store", gap=200)[-1]):
            self.assertEqual((result["topic"], result["outcome"]), ("误登系统账号", "handoff"))
            self.assertIn("不要抹掉", result["reply"])
        self.assertFalse(route("是 App Store", {}, first["topic"]).handoff)
        self.assertFalse(route("不是商店", {}, "苹果账号").handoff)
        self.assertEqual(route("苹果ID", {}).topic, "苹果账号")
        self.assertNotEqual(route("我没有登错 Apple ID", {}).topic, "登录位置确认")

    def test_logout_failure_after_warning_needs_review(self):
        for text in ("苹果账号退出不了", "还是无法退出", "依然退不出来"):
            first, second = replay("苹果账号退出不了", text)
            self.assertEqual(first["topic"], "登录提醒")
            self.assertEqual((second["topic"], second["outcome"]), ("登录安全复查", "handoff"))
        for text in ("苹果账号怎么退出", "如果无法退出怎么办", "还是无法退出网站"):
            self.assertFalse(route(text, {}, "登录提醒").handoff)
