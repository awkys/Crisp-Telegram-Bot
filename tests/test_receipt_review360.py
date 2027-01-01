"""Check actual handoff delivery separately from customer acknowledgements."""

import unittest
from unittest.mock import Mock, patch

from replay import replay_session
from support import Reply, record_handoff
from tests.test_apple_accounts import BotTestCase
from tests.test_replay import staff, user
from turns import plan_turn


def follow(topic, message, elapsed=700):
    session = {}
    record_handoff(session, None, 0, decision=Reply(topic, "请工作人员核实", handoff=True))
    return plan_turn([message], session, {}, elapsed)


class ReceiptTests(unittest.TestCase):
    def test_only_nudges_with_a_delivered_receipt_are_silent(self):
        for topic, text in (("截图核实", "有真人吗"), ("网络复查", "有人工吗"), ("催办", "人工回复我"),
                            ("人工", "你们人呢"), ("人工", "为什么回复都这么慢呢"), ("迁移核实", "可以了吗"),
                            ("重新注册核实", "有回复吗"), ("商店复查", "还是不行"), ("排查后核实", "还是不行呀"),
                            ("仍未解决", "发了呀"), ("排查后仍失败", "你好，可以尽快回复我吗")):
            with self.subTest(topic=topic, message=text):
                answer = follow(topic, text)
                self.assertTrue(answer.handoff and answer.silent)
                self.assertIsNone(answer.content)
                self.assertFalse(follow(topic, text, 3600).silent)

    def test_nudges_do_not_extend_receipt_or_swallow_new_requests(self):
        rows = replay_session([user(0, "人工"), user(610000, "为什么回复都这么慢呢"),
                               user(1900000, "人工回复我"), user(3600000, "人工")], {}, delay=0)
        self.assertTrue(all(r["handoff"] for r in rows))
        self.assertEqual([bool(r["reply"]) for r in rows], [True, False, False, True])
        for topic, text in (("人工", "人工，订单还没有生效"), ("人工", "有人工客服电话吗"),
                            ("人工", "我要退款"), ("人工", "我误登系统设置了"),
                            ("网络复查", "人工"), ("登录安全复查", "人工客服有吗")):
            answer = follow(topic, text)
            self.assertTrue(answer.handoff and answer.content, text)

    def test_resolution_or_operator_intervention_starts_a_new_case(self):
        for event in (staff(20000, "我已经收到"), user(30000, "嗷嗷可以了"), user(610000, "已经解决了")):
            rows = replay_session([user(0, "人工"), event, user(1300000, "人工")], {})
            self.assertTrue(rows[-1]["handoff"] and rows[-1]["reply"])

    def test_new_information_after_a_receipt(self):
        report = follow("到账核实", "电信联通 无线网 有线 手机热点都试过了")
        self.assertTrue(report.handoff)
        self.assertIn("不用再换网络", report.content)
        self.assertNotIn("截图", report.content)
        events = [user(0, "站内提供的账号是这样的"), user(31000, "你们解决一下")]
        request = replay_session(events, {})[-1]
        self.assertTrue(request["handoff"])
        self.assertIn("网站还是 App Store", request["reply"])

    def test_missing_context_versus_failed_diagnostics(self):
        region = user(15000, "还是不行，是福建的")
        self.assertEqual(replay_session([region], {})[0]["topic"], "问题澄清")
        self.assertTrue(replay_session([user(0, "连接不上"), region], {})[-1]["handoff"])
        rows = replay_session([user(0, "连上了但是打不开"), user(15000, "所有软件都打不开"),
                               user(1635000, "没恢复")], {})
        self.assertEqual(rows[1]["topic"], "网页访问排查")
        self.assertTrue(rows[-1]["handoff"])

    def test_unconfirmed_cause_then_specific_result(self):
        rows = replay_session([user(0, "我账号被锁了"), user(24000, "不行，应该不是账号的原因"),
                               user(48000, "我在官网登录就能登，在手机上就登不了")], {})
        self.assertFalse(rows[1]["handoff"])
        self.assertIn("网页", rows[1]["reply"])
        self.assertTrue(rows[2]["handoff"])
        self.assertEqual(rows[2]["topic"], "登录复查")
        scope, human = replay_session([user(0, "你们公司有没有单独搭节点服务"), user(10000, "人工")], {})
        self.assertEqual(scope["topic"], "服务范围")
        self.assertTrue(human["handoff"])
        self.assertIn("定制服务", human["reply"])

    def test_login_blocked_before_renewal_is_not_a_payment_failure(self):
        for gap in (400, 14000):
            events = [user(0, "密码忘记了"), user(gap, "密码忘记了需要重制密码"),
                      user(gap * 2, "否则登录不上无法续费"), user(56000, "人工客服呢？")]
            issue, request = replay_session(events, {})[-2:]
            self.assertEqual(issue["topic"], "网站密码")
            self.assertNotIn("扣款", issue["reply"])
            self.assertTrue(request["handoff"])
            self.assertIn("密码找回", request["reply"])
        paid = replay_session([user(0, "忘记密码"), user(22000, "已经扣款但是无法续费")], {})[-1]
        self.assertNotEqual(paid["topic"], "网站密码")

    def test_short_request_keeps_the_subject_without_repeating_a_form(self):
        rows = replay_session([user(0, "账号密码都不行"), user(15000, "全部都显示要重置密码"),
                               user(137000, "转人工")], {})
        self.assertEqual(rows[1]["topic"], "登录状态核对")
        self.assertIn("请勿自行重置", rows[1]["reply"])
        self.assertTrue(rows[-1]["handoff"])
        for text, request, expected in (("苹果账号全被锁了", "转人工", "下载账号"),
                                         ("订阅导入失败", "请你们尽快回复我", "订阅"),
                                         ("订阅导入失败", "人工客服电话是多少", "电话")):
            row = replay_session([user(0, text), user(22000, request)], {})[-1]
            self.assertTrue(row["handoff"])
            self.assertIn(expected, row["reply"])
            self.assertNotIn("订单号", row["reply"])

    def test_recalled_site_and_contact_are_not_a_new_purchase(self):
        events = [user(0, "当时购买的是月付还是年付，我有账单，购买记录里什么都没有"),
                  user(88000, "我购买的时候我记得是云猫加速器，member@example.invalid"),
                  user(199000, "这是我的付款截图，麻烦你帮我看一下这是哪个加速器")]
        first, site, check = replay_session(events, {"价格|购买": "价格页"})
        self.assertEqual(first["topic"], "订单澄清")
        self.assertIn("商户名称", site["reply"])
        self.assertNotIn("member@", site["reply"])
        self.assertTrue(check["handoff"])
        self.assertEqual(check["topic"], "订单归属")


class ReceiptDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {}

    async def test_silent_nudge_notifies_staff_once_and_leaves_unread(self):
        session = self.handler.callbackContext.bot_data["session"]
        with patch.object(self.handler, "time", Mock()) as clock, patch.object(
                self.handler, "createSession", return_value=self.info):
            clock.monotonic.return_value = 10
            await self.handler.deliver_batch([dict(self.message, content="人工", timestamp=1, fingerprint=1)])
            clock.monotonic.return_value = 660
            followup = dict(self.message, content="你们人呢", fingerprint=2, timestamp=2)
            await self.handler.deliver_batch([followup])
            await self.handler.deliver_batch([followup])
        self.assertEqual(session["handoffReceipt"], ("人工", 10))
        self.assertEqual(session["manualUntil"], 1260)
        self.assertEqual(self.telegram.send_message.await_count, 2)
        self.crisp.assert_called_once()
        self.handler.client.website.mark_messages_read_in_conversation.assert_not_called()

    async def test_send_failure_does_not_start_a_window(self):
        self.crisp.side_effect = [RuntimeError("not sent"), None]
        with self.assertLogs(level="WARNING"):
            await self.handler.sendMessage(dict(self.message, content="人工", timestamp=1), self.info)
        session = self.handler.callbackContext.bot_data["session"]
        self.assertNotIn("handoffReceipt", session)
        session["manualUntil"] = 0
        await self.handler.sendMessage(dict(self.message, content="人工", timestamp=2, fingerprint=2), self.info)
        self.assertEqual(self.crisp.call_count, 2)
        self.assertIn("handoffReceipt", session)
