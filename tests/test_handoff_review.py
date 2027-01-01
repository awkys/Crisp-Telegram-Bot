"""Anonymized turn sequences with independent clocks and mocked delivery."""

import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

from audit_conversations import audit
from replay import replay_session
from support import LOGIN_NOTICE_SECONDS, route
from tests.test_apple_accounts import BotTestCase
from tests.test_audit import page
from tests.test_replay import staff, user
from turns import skip_model


ALERT = "能帮我移除受信设备吗，退出后还弹窗"
AGAIN = "已经退出商店，仍然一直弹窗"
LOCK = "显示账户被锁定了"


def chat(*messages, gap=5000):
    return replay_session([user(i * gap, msg) for i, msg in enumerate(messages)], {})


class LoginHandoffTests(unittest.TestCase):
    def test_repeated_security_warnings_notify_staff_without_extending_cooldown(self):
        rows = replay_session([
            user(0, ALERT), user(50000, "在吗"),
            user(1500000, "能尽快删除受信设备吗，一直弹窗，删了之后就不弹了我会继续用"),
            user(4620000, AGAIN), user(5880000, "需要删除信任设备才不会弹窗"),
            user(LOGIN_NOTICE_SECONDS * 1000, AGAIN),
        ], {}, delay=0)
        self.assertEqual([r["outcome"] for r in rows], ["handoff", "paused"] + ["handoff"] * 4)
        self.assertEqual([bool(r["reply"]) for r in rows], [True, False, False, False, False, True])
        self.assertTrue(all(r["topic"] == "登录安全复查" for r in rows if r["handoff"]))
        for report in ("已经删除受信设备，不弹了", "受信设备已经移除，没有登录请求了", "如果删除受信设备会不会不弹了"):
            self.assertFalse(route(report, {}).handoff)

    def test_new_risk_manual_request_and_secrets_take_priority(self):
        for message, topic in (("我误登了系统设置", "误登系统账号"), ("转人工", "人工"),
                               ("我要退款", "退款"), ("转人工，验证码123456", "敏感资料")):
            last = chat(ALERT, message, gap=800000)[-1]
            self.assertEqual(last["topic"], topic)
            self.assertTrue(last["handoff"])
            self.assertEqual(last["reply"] is None, topic == "敏感资料")
            self.assertNotIn("123456", str(last))

    def test_resolution_intervention_and_topic_change_reset_login_notice(self):
        for event in (staff(50000, "已收到"), user(50000, "问题解决了"), user(700000, "好了谢谢"),
                      user(700000, "如何注册")):
            with self.subTest(event=event):
                rows = replay_session([user(0, ALERT), event, user(990000, AGAIN)], {})
                self.assertTrue(rows[-1]["reply"])
                self.assertTrue(rows[-1]["handoff"])

    def test_staff_account_question_and_follow_up_can_be_hours_apart(self):
        rows = replay_session([user(0, ALERT), user(5400000, "能不能解决一下"),
                               staff(8500000, "登录的是哪个账号"), user(8700000, "member@example.org"),
                               user(15000000, "就是这个账号，能不能解决一下")], {})
        self.assertEqual([r["outcome"] for r in rows], ["handoff", "handoff", "paused", "handoff"])
        self.assertEqual(rows[-1]["topic"], "进度核实")
        self.assertNotIn("member@", str(rows))
        for turn in ("能不能解决一下", "就是这个账号，能不能解决一下"):
            self.assertFalse(chat(turn)[0]["handoff"])
            self.assertFalse(chat(ALERT, turn, gap=7400000)[-1]["handoff"])

    def test_an_old_image_needs_both_login_context_and_a_nudge(self):
        first = [user(0, "ios账号登不上"), user(5000, LOCK)]
        image = user(60000, {"type": "image/png"}, type="file")
        rows = replay_session([*first, image, user(1250000, "？")], {})
        self.assertEqual(rows[-1]["topic"], "登录复查")
        self.assertTrue(rows[-1]["handoff"])
        self.assertIsNone(rows[-1]["reply"])
        for history in (first, [image], [*first, image, staff(100000, "已收到")]):
            self.assertFalse(replay_session([*history, user(1250000, "？")], {})[-1]["handoff"])
        self.assertFalse(replay_session([*first, image, user(3800000, "？")], {})[-1]["handoff"])
        self.assertFalse(chat("网络问题", "？", gap=410000)[-1]["handoff"])

    def test_multiple_attempts_use_staff_context_and_actual_result(self):
        asked = staff(0, "你好，登录的哪个账号")
        for response, next_msg, topic in (("所有账户都登录试过了", "全是这样", "登录复查"),
                                          ("两个账号都登过", "两个账号一直换着弹窗", "登录安全复查")):
            first, second = replay_session([asked, user(5500000, response), user(5510000, next_msg)], {})
            self.assertEqual(first["topic"], "多账号确认")
            self.assertFalse(first["handoff"])
            self.assertEqual((second["topic"], second["handoff"]), (topic, True))
            self.assertNotEqual(chat(response)[0]["topic"], "多账号确认")

    def test_fragmented_id_does_not_trigger_the_second_miss_policy(self):
        rows = chat("怎么回事", "异常", "ID", "苹果 ID 全部异常", "软件无法下载")
        self.assertEqual([r["outcome"] for r in rows], ["answered", "pending", "answered", "handoff", "paused"])
        self.assertEqual(rows[2]["topic"], "账号确认")
        self.assertEqual(rows[3]["topic"], "商店复查")
        self.assertIn("30分钟", rows[3]["reply"])
        for text in ("订单ID异常", "我的苹果ID全部异常", "如果苹果ID全部异常怎么办", "苹果ID并非全部异常"):
            self.assertNotEqual(chat(text)[0]["topic"], "商店复查")
        self.assertEqual(chat("我自己的苹果ID全部异常")[0]["topic"], "个人苹果账号")
        self.assertEqual(chat("异常", "ID", gap=300)[0]["topic"], "账号确认")
        for gap in (300, 6000):
            self.assertTrue(chat("怎么回事", "异常", "ID", "苹果ID全部异常", gap=gap)[-1]["handoff"])

    def test_audit_includes_silent_reminders_without_counting_them_as_sends(self):
        client = Mock()
        client.get.side_effect = [page([{"session_id": "demo"}]),
                                  page([user(1000, ALERT, fingerprint=1), user(950000, AGAIN, fingerprint=2)])]
        report = audit(client, {"crisp": {"website": "demo"}},
                       datetime.fromtimestamp(0, timezone.utc), datetime.fromtimestamp(1000, timezone.utc))
        batch = report["按会话合并回放"]
        self.assertEqual((batch["转人工"], batch["静默转人工"], batch["拟发送答复（含转人工）"]), (2, 1, 1))
        self.assertEqual(batch["转人工按主题（含静默）"], {"登录安全复查": 2})
        self.assertEqual(batch["静默转人工按主题"], {"登录安全复查": 1})
        self.assertEqual(batch["未答待人工按主题"], {})
        self.assertEqual(report["按时间顺序模拟（不核验套餐）"]["静默转人工"], 1)


class PendingFollowupTests(unittest.TestCase):
    def test_acknowledgment_and_screenshot_order(self):
        self.assertEqual(chat("好，我再试试")[0]["outcome"], "handled")
        self.assertTrue(chat("连接失败", "好，我再试试，还是不行")[-1]["handoff"])
        prompt = chat("提示这个")[0]
        self.assertNotIn("已收到", prompt["reply"])
        image = user(5000, {}, type="image")
        self.assertTrue(replay_session([image, user(9000, "提示这个")], {})[-1]["handoff"])
        result = replay_session([user(0, "导入失败"), image, user(9000, "它显示这样")], {})[-1]
        self.assertIn("导入", result["reply"])
        self.assertNotIn("哪一步", result["reply"])

    def test_account_and_activation_are_separate(self):
        first, second = chat("账号还是原来的", "要不您开一下 我试一下看断不断了")
        self.assertEqual(first["topic"], "账号确认")
        self.assertEqual(second["topic"], "试用核实")
        self.assertTrue(second["handoff"])
        self.assertNotIn("已开通", second["reply"])
        for msg in ("不用帮我开会员", "如何自己开通会员", "帮我开一下客户端", "如果开通了会断吗"):
            self.assertNotEqual(chat(msg)[0]["topic"], "试用核实")

    def test_purchase_complaint_is_not_an_install_tutorial(self):
        report = "我又重新买了一个，然后呢，账号还是跟之前一模一样。"
        first, second = chat(report, "不带这么坑的吧。")
        self.assertIn("不要重复购买", first["reply"])
        self.assertIn("30分钟", first["reply"])
        self.assertEqual(second["topic"], "购买核实")
        self.assertTrue(second["handoff"])
        self.assertTrue(chat(report, "不带这么坑的吧。", gap=300)[0]["handoff"])
        self.assertNotEqual(chat("不带这么坑的吧。")[0]["topic"], "购买核实")
        self.assertEqual(chat(report, "我要退款")[-1]["topic"], "退款")

    def test_short_complaint_and_ad_do_not_assume_an_existing_ticket(self):
        complaint = chat("真是无语了你们")[0]
        self.assertTrue(complaint["handoff"])
        self.assertNotIn("久等", complaint["reply"])
        self.assertIsNone(chat("算了，以后不用了")[0]["reply"])
        self.assertTrue(skip_model("Your team can now schedule a demo. " * 4))
        self.assertIsNone(skip_model("Can your team help me set up my phone?"))

    def test_official_store_search_and_troubleshooting_after_renewal(self):
        first, second = chat("你好，推在商店下载不了", "有没有渠道可以下载推特")
        self.assertIn("商店", first["reply"])
        self.assertIn("官方应用商店", second["reply"])
        self.assertNotIn("http", second["reply"])
        merged, = chat("你好，推在商店下载不了", "有没有渠道可以下载推特", gap=300)
        self.assertEqual(merged["reply"], second["reply"])
        rows = replay_session([staff(0, "看教程最后一步，重新导入节点"),
                               user(2700000, LOCK), user(2710000, "因此无法登录")], {})
        self.assertIn("不用重新下载", rows[0]["reply"])
        self.assertTrue(rows[-1]["handoff"])
        self.assertNotIn("30分钟", rows[0]["reply"])

    def test_follow_up_after_a_pause_and_expiry_dispute_preserve_the_issue(self):
        rows = replay_session([staff(0, "你是电信吗"), user(680000, "还有其他办法能尝试解决吗"),
                               user(1600000, "人工")], {})
        self.assertEqual(rows[0]["topic"], "网络复查")
        self.assertTrue(all(r["handoff"] for r in rows))
        self.assertIn("不用重发", rows[1]["reply"])
        last = chat("电脑连接不上", "但是我看不是还有四天吗")[-1]
        self.assertTrue(last["handoff"])
        self.assertIn("套餐和线路", last["reply"])


class AlertDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {}

    async def test_only_first_alert_sent_later_retries_still_notify_staff(self):
        session = self.handler.callbackContext.bot_data["session"]
        session["enableAI"] = True
        self.handler.openai = Mock()
        clock = Mock()
        with patch.object(self.handler, "time", clock):
            clock.monotonic.return_value = 10
            await self.handler.sendMessage(dict(self.message, content=ALERT, timestamp=1), self.info)
            clock.monotonic.return_value = 1510
            follow = dict(self.message, content=AGAIN, timestamp=2, fingerprint=2)
            await self.handler.sendMessage(follow, self.info)
            await self.handler.sendMessage(follow, self.info)
        self.assertEqual(session["loginNotice"], ("登录安全复查", 10))
        self.assertEqual(session["manualUntil"], 2110)
        self.assertIn("未重复发送安全提示", self.telegram.send_message.await_args_list[1].args[1])
        self.crisp.assert_called_once()
        self.handler.client.website.mark_messages_read_in_conversation.assert_not_called()
        self.handler.openai.chat.completions.create.assert_not_called()

    async def test_failed_alert_is_not_silenced_next_time(self):
        self.crisp.side_effect = [RuntimeError("not delivered"), None]
        with self.assertLogs(level="WARNING"):
            await self.handler.sendMessage(dict(self.message, content=ALERT, timestamp=1), self.info)
        session = self.handler.callbackContext.bot_data["session"]
        self.assertNotIn("loginNotice", session)
        session["manualUntil"] = 0
        await self.handler.sendMessage(dict(self.message, content=AGAIN, timestamp=2, fingerprint=2), self.info)
        self.assertEqual(self.crisp.call_count, 2)
        self.assertIn("loginNotice", session)
