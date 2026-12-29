"""Multi-turn regressions with synthetic messages, clocks and account data."""

import unittest
from collections import Counter
from unittest.mock import patch

from audit_conversations import review_session
from support import (
    CONTEXT_SECONDS, MANUAL_PAUSE_SECONDS, STAFF_REQUEST_SECONDS, TRANSFER_REQUEST_SECONDS,
    pause_automation, payment_context_at, route,
)
from tests.test_apple_accounts import BotTestCase


class PaymentContextTests(unittest.TestCase):
    def test_only_explicit_payment_or_remaining_term_establishes_context(self):
        for message in ("我刚续费了", "昨天购买的", "买完了", "已经付款没有到账", "续费成功了，连不上",
                        "我没登录，但是已经买了", "套餐还有4天", "会员没过期", "已扣款"):
            with self.subTest(message=message):
                self.assertEqual(payment_context_at(message, 1, None), 1)
        for message in ("还没续费成功", "没有支付成功", "我没买了", "订阅已经过期", "付费后怎么用",
                        "假如我买了套餐", "如果续费了能用吗", "付款了吗", "付了能用吗", "准备买套餐了",
                        "买了之后可以用多久", "我刚付款失败", "刚付款，但提示支付失败", "付款了没"):
            with self.subTest(message=message):
                self.assertIsNone(payment_context_at(message, 1, None))

    def test_pre_purchase_questions_and_failures_do_not_suggest_a_paid_order(self):
        rules = {"续费|购买|充值": "查价格"}
        for text in ("我还没续费成功", "没有支付成功", "刚续费但是没成功", "充值失败", "付款还没成功"):
            with self.subTest(text=text):
                self.assertEqual(route(text, rules).topic, "支付失败")
                self.assertIsNone(payment_context_at(text, 1, None))
        for text in ("如果续费了能用吗", "我买了套餐就能用吗", "付了以后就能使用吗"):
            with self.subTest(text=text):
                self.assertEqual(route(text, rules).topic, "开通前咨询")
                self.assertIsNone(payment_context_at(text, 1, None))
        for text in ("如果买了", "还没有购买", "我准备续费了", "付款了吗", "有没有支付成功"):
            with self.subTest(text=text):
                self.assertNotEqual(route(text, rules).topic, "已购买")
        self.assertEqual(route("已经付款了", rules).topic, "已购买")
        self.assertEqual(route("续费成功了，安装过客户端", rules).topic, "更新订阅")
        for text in ("购买之后一直没办法连上", "续费成功后导入失败", "没有节点，我已经续费了"):
            with self.subTest(text=text):
                self.assertFalse(route(text, rules).check_renewal)

    def test_replay_protects_multiple_turns_without_extending_the_deadline(self):
        rows = [
            {"from": "user", "type": "text", "content": text, "timestamp": stamp * 1000}
            for stamp, text in (
                (1, "刚续费了"), (2, "连接超时"), (3, "所有节点都超时"),
                (4, "没有节点"), (1 + CONTEXT_SECONDS, "突然连不上"),
            )
        ]
        counts = Counter()
        review_session(reversed(rows), {}, Counter(), Counter(), counts)
        self.assertEqual(counts["上文避免续费检查"], 3)
        self.assertEqual(counts["同类回复限频"], 1)


class SessionFlowTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {}

    def setUp(self):
        super().setUp()
        self.session = self.handler.callbackContext.bot_data["session"]
        self.info.update(email=self.email, db_profiles=[dict(self.active, expired_at="2000-01-01")])

    async def test_payment_survives_topic_changes_but_expires_from_the_original_claim(self):
        with patch.object(self.handler, "time") as clock:
            clock.time.return_value = 10000
            clock.monotonic.return_value = 10
            await self.send("刚续费了")
            clock.monotonic.return_value = 25
            await self.send("连接超时")
            await self.send("所有节点都超时")
            answer, _ = await self.send("没有节点")
            self.assertEqual(self.crisp.call_count, 3)
            self.assertIn("手动导入", answer)
            self.assertNotIn("renewalReminderSentAt", self.session)
            self.assertEqual(self.session["lastPaymentAt"], 10)
            self.assertNotIn("刚续费了", str(self.session))
            clock.monotonic.return_value = 10 + CONTEXT_SECONDS
            await self.send("突然连不上")
            self.assertEqual(self.session["lastAutoReply"][0], "续费提醒")
            self.assertNotIn("lastPaymentAt", self.session)

    async def test_takeover_clears_payment_even_if_immediately_resumed(self):
        await self.send("我刚购买，连不上")
        await self.send("你好")
        await self.send("连接超时")
        self.assertNotIn("renewalReminderSentAt", self.session)
        pause_automation(self.session)
        self.assertNotIn("lastPaymentAt", self.session)
        await self.send("我已购买了")
        self.assertNotIn("lastPaymentAt", self.session)
        self.session.pop("manualUntil")
        await self.send("连接超时")
        self.assertEqual(self.session["lastAutoReply"][0], "续费提醒")

    async def test_operator_instruction_survives_handoff_send_success_or_failure(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                self.session.clear()
                self.session["topicId"] = 20

                def operator_intervenes(*args):
                    pause_automation(self.session, "请先注册，我给你转移套餐")
                    if failed:
                        raise TimeoutError()

                self.crisp.side_effect = operator_intervenes
                if failed:
                    with self.assertLogs(level="WARNING"):
                        await self.send("转人工")
                else:
                    await self.send("转人工")
                self.assertEqual(self.session["staffTopic"], "人工待迁移")
                self.assertEqual(self.session["manualRevision"], 1)
                self.assertNotIn("lastAutoReply", self.session)

    async def test_unrelated_conversations_do_not_purge_pending_instructions(self):
        async def operator_event(key, content):
            await self.handler.operatorReply(dict(self.message, session_id=key, content=content, **{"from": "operator"}))

        pending = self.handler.PENDING_HANDOFFS
        with patch.object(self.handler, "time") as clock:
            clock.monotonic.return_value = 1000
            await operator_event("migration", "注册后给您转移套餐")
            await operator_event("password", "密码要改成什么")
            clock.monotonic.return_value += MANUAL_PAUSE_SECONDS + 1
            await operator_event("other", "你好")
            for key, text, topic in (("migration", "注册好了", "迁移核实"),
                                     ("password", "TestOnly123", "敏感资料")):
                until, staff = pending[key]
                result = self.handler.decide_reply(text, {"manualUntil": until, "staffTopic": staff})
                self.assertEqual(result.topic, topic)
            clock.monotonic.return_value = 1000 + STAFF_REQUEST_SECONDS
            await operator_event("other", "你好")
            self.assertNotIn("password", pending)
            self.assertIn("migration", pending)
            clock.monotonic.return_value = 1000 + TRANSFER_REQUEST_SECONDS
            await operator_event("other", "你好")
            self.assertNotIn("migration", pending)
