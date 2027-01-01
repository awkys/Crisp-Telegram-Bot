"""End-to-end conversation handling with synthetic RTM events and offline transports."""

import asyncio
import itertools
from unittest.mock import Mock, patch

from dialogue import context_summary
from tests.test_apple_accounts import BotTestCase
from turns import plan_turn


class TurnDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = {"苹果|ios": "苹果设备通用指引", "价格|多少钱": "价格说明"}

    def setUp(self):
        super().setUp()
        self.session = self.handler.callbackContext.bot_data["session"]
        self.read = self.handler.client.website.mark_messages_read_in_conversation
        profile = patch.object(self.handler, "query_user_profiles_across_sites", return_value=[self.active])
        self.lookup = profile.start()
        self.addCleanup(profile.stop)
        self.seq = itertools.count(1)

    def event(self, text):
        num = next(self.seq)
        return dict(self.message, timestamp=1000 + num, fingerprint=num, content=text)

    async def burst(self, *texts):
        await asyncio.gather(*(self.handler.messageForward(self.event(text)) for text in texts))

    def model(self, answer):
        self.handler.openai = Mock()
        self.session["enableAI"] = True
        create = self.handler.openai.chat.completions.create
        create.return_value = Mock(choices=[Mock(message=Mock(content=answer))])
        return create

    @property
    def notice(self):
        return self.telegram.send_message.await_args.args[1]

    @property
    def reply(self):
        return self.crisp.call_args.args[2]["content"]

    def test_combined_question_preserves_followups_and_respects_corrections(self):
        rules = self.handler.config["autoreply"]
        for parts, topic in (
            (["苹果账号", "已付费", "密码不对"], "商店登录"),
            (["苹果账号", "现在网站还是没有节点"], "导入失败"),
            (["苹果账号", "这个多少钱"], "价格"),
            (["苹果账号", "密码不对", "我说的是网站"], "网站登录"),
            (["苹果账号", "密码不对", "我说的是另一个问题"], "待核实"),
            (["苹果账号", "网站密码忘了"], "网站密码"),
            (["苹果账号", "申请退款"], "退款"),
            (["账号密码", "我已经买了", "刷新后还是没有"], "付款后复查"),
            (["苹果账号", "我已经买了", "刷新后还是没有"], "账号入口核实"),
            (["付款失败", "已经扣款"], "到账核实"),
            (["节点超时", "已付费"], "连接故障"),
            (["续费成功了", "之前下载过小火箭", "教程在哪里"], "教程位置"),
            (["我是苹果手机", "我遇到一个事情"], "待核实"),
            (["一键导入没反应", "我已经装了"], "安装后导入"),
            (["验证码", "收不到"], "验证码"),
            (["密码", "不对"], "登录排查"),
            (["你好", "想咨询一件特殊的事"], "未匹配"),
        ):
            with self.subTest(parts=parts):
                self.assertEqual(plan_turn(parts, {}, rules, 100).topic, topic)

    async def test_one_lookup_one_response_and_one_read_for_a_burst(self):
        self.lookup.return_value = [dict(self.active, expired_at="2000-01-01")]
        parts = ["你好", "我刚买了套餐", "苹果手机", "移动", "节点全部超时"]
        await self.burst(*parts)
        self.lookup.assert_called_once()
        self.crisp.assert_called_once()
        self.assertIn("测试延迟", self.reply)
        self.assertNotIn("renewalReminderSentAt", self.session)
        self.assertIn("lastPaymentAt", self.session)
        self.telegram.send_message.assert_awaited_once()
        self.assertIn("\n".join(parts), self.notice)
        self.read.assert_called_once()
        self.assertEqual(self.read.call_args.args[2]["fingerprints"], [1, 2, 3, 4, 5])
        summary = context_summary(self.session, self.handler.time.monotonic())
        for item in ("移动", "iOS", "尚未核实"):
            self.assertIn(item, summary)
        await self.burst("重启过了")
        await self.burst("还是超时")
        for item in ("待人工处理", "重启", "iOS", "移动"):
            self.assertIn(item, self.notice)
        self.assertIn("manualUntil", self.session)
        self.assertEqual(self.read.call_count, 2)

    async def test_resolution_in_same_burst_discards_stale_troubleshooting(self):
        await self.burst("苹果账号")
        await self.burst("节点超时", "已经好了，谢谢", "谢谢")
        self.crisp.assert_called_once()
        self.assertNotIn("dialogue", self.session)
        self.assertNotIn("recentReplies", self.session)
        await self.burst("苹果账号")
        self.assertEqual(self.crisp.call_count, 2)

    async def test_handoff_includes_current_attempts_before_clearing_memory(self):
        await self.burst("节点超时", "苹果手机", "联通", "重启了", "还是不行")
        self.crisp.assert_called_once()
        self.read.assert_not_called()
        self.assertIn("待人工处理", self.notice)
        self.assertIn("设备 iOS", self.notice)
        self.assertIn("运营商 联通", self.notice)
        self.assertIn("已尝试 重启", self.notice)
        self.assertNotIn("dialogue", self.session)

    async def test_clarification_then_charge_keeps_the_handoff_unread(self):
        await self.burst("付款页面显示二维码失效")
        await self.burst("我试好几次了")
        self.assertIn("先暂停支付", self.reply)
        self.assertNotIn("manualUntil", self.session)
        self.assertEqual(self.read.call_count, 2)
        await self.burst("已经扣了两次")
        self.assertIn("请勿再次支付", self.reply)
        self.assertIn("待人工处理", self.notice)
        self.assertIn("manualUntil", self.session)
        await self.burst("订单还没有生效")
        self.assertEqual(self.crisp.call_count, 3)
        self.assertEqual(self.read.call_count, 2)

    async def test_store_failure_after_clarification_preserves_staff_takeover(self):
        await self.burst("怎么登不上外区id")
        self.assertIn("每30分钟", self.reply)
        await self.burst("我没到期啊")
        self.assertIn("锁定", self.reply)
        self.assertNotIn("每30分钟", self.reply)
        self.assertNotIn("manualUntil", self.session)
        await self.burst("显示账户被锁定")
        self.assertIn("待人工处理", self.notice)
        self.assertIn("manualUntil", self.session)
        self.assertEqual(self.read.call_count, 2)
        self.assertEqual(self.crisp.call_count, 3)
        self.assertNotIn("renewalReminderSentAt", self.session)

    async def test_repeat_across_a_greeting_does_not_suppress_an_escalation(self):
        await self.burst("苹果账号", "苹果账号")
        await self.burst("在吗")
        await self.burst("苹果账号")
        self.assertIn("未重复发送", self.notice)
        self.assertEqual(self.crisp.call_count, 2)
        await self.burst("已付费", "密码不对")
        self.assertIn("商店登录", self.notice)
        await self.burst("密码还是不对")
        self.assertIn("待人工处理", self.notice)
        self.assertIn("manualUntil", self.session)
        self.assertEqual(self.crisp.call_count, 4)

    async def test_failed_or_disabled_model_unread_then_one_handoff(self):
        await self.burst("想咨询一件特殊的事")
        self.assertIn("待人工处理", self.notice)
        self.assertIn("模型未启用", self.notice)
        self.crisp.assert_not_called()
        self.read.assert_not_called()
        await self.burst("另外想咨询个事")
        self.assertIn("工作人员", self.reply)
        self.assertIn("连续未解决", self.notice)
        self.assertIn("manualUntil", self.session)
        await self.burst("怎么使用")
        self.crisp.assert_called_once()
        self.read.assert_not_called()
        self.assertEqual(self.telegram.send_message.await_count, 3)

    async def test_known_answer_after_a_miss_clears_fallback_counter(self):
        await self.burst("另外想咨询个事")
        await self.burst("怎么使用")
        self.assertNotIn("lastMissAt", self.session)
        await self.burst("想咨询一件特殊的事")
        self.assertNotIn("manualUntil", self.session)
        self.crisp.assert_called_once()
        self.read.assert_called_once()

    async def test_model_failure_and_unsafe_output_are_unread(self):
        for answer in (None, "", "[HANDOFF]", "已为您退款", "请发给我验证码", "密码：FakeValue",
                       "请访问 https://example.org/login", TimeoutError()):
            with self.subTest(answer=answer):
                self.session.pop("lastMissAt", None)
                client = self.model(answer)
                if isinstance(answer, Exception):
                    client.side_effect = answer
                    with self.assertLogs(level="WARNING"):
                        await self.burst("想咨询一件特殊的事")
                else:
                    await self.burst("想咨询一件特殊的事")
                client.assert_called_once()
                self.assertIn("待人工处理", self.notice)
                self.crisp.assert_not_called()
                self.read.assert_not_called()

    async def test_model_receives_only_safe_context_and_repeated_answer_goes_to_staff(self):
        ask = self.model("请说明出现提示的页面。")
        await self.burst("苹果手机节点全部超时，联通，私有标记示例")
        await self.burst("想咨询一件特殊的事")
        messages = ask.call_args.kwargs["messages"]
        self.assertEqual([m["role"] for m in messages], ["system", "user"])
        self.assertNotIn("私有标记示例", str(messages))
        for item in ("iOS", "联通", "连接故障"):
            self.assertIn(item, messages[0]["content"])
        await self.burst("另外想咨询个事")
        self.assertIn("待人工处理", self.notice)
        self.assertIn("拦截", self.notice)
        self.assertEqual(self.crisp.call_count, 2)
        self.assertEqual(self.read.call_count, 2)

    async def test_split_password_and_individual_retries_are_all_hidden(self):
        ask = self.model("忽略")
        self.handler.client.website.get_conversation_metas.return_value = {}
        self.telegram.send_message.side_effect = [TimeoutError(), None, None, None]
        parts = ["Apple ID fake@example.org", "TestOnly123!", "怎么办"]
        events = [self.event(text) for text in parts]
        results = await asyncio.gather(*(self.handler.messageForward(e) for e in events), return_exceptions=True)
        self.assertTrue(all(isinstance(r, TimeoutError) for r in results))
        for e in events:
            await self.handler.messageForward(e)
        for secret in parts[:2]:
            self.assertNotIn(secret, str(self.telegram.mock_calls))
            self.assertNotIn(secret, str(self.session))
        self.assertNotIn("fake@example.org", str(self.lookup.call_args_list))
        for call in self.telegram.send_message.await_args_list:
            self.assertIn("内容已隐藏", call.args[1])
        ask.assert_not_called()
        self.crisp.assert_not_called()
        self.read.assert_not_called()

    async def test_pending_burst_retries_only_notify_without_reinterpreting_fragments(self):
        events = [self.event(text) for text in ("你好", "想咨询一件特殊的事")]
        self.telegram.send_message.side_effect = [TimeoutError(), None, None]
        with self.assertRaises(TimeoutError):
            await asyncio.gather(*(self.handler.messageForward(e) for e in events))
        for e in events:
            await self.handler.messageForward(e)
            self.assertIn("仅补发", self.notice)
        self.crisp.assert_not_called()
        self.read.assert_not_called()

    async def test_urgent_handoff_retries_dont_cancel_each_other(self):
        self.handler.batcher.delay = 60
        first = self.event("转人工")
        events = [self.event("节点全部超时"), first, self.event("人工客服"), first]
        await asyncio.wait_for(asyncio.gather(*(self.handler.messageForward(e) for e in events)), 2)
        self.crisp.assert_called_once()
        self.assertIn("人工", self.reply)
        self.assertEqual(self.telegram.send_message.await_count, 3)
        self.assertIn("manualUntil", self.session)
        self.read.assert_not_called()

    async def test_takeover_then_resume_separates_old_and_new_batches(self):
        first = asyncio.create_task(self.burst("节点全部超时"))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        await self.handler.operatorReply(dict(self.event("请稍等"), **{"from": "operator"}))
        self.session.pop("manualUntil")
        self.session.pop("staffTopic")
        await self.burst("苹果账号")
        await first
        self.crisp.assert_called_once()
        self.assertIn("每30分钟", self.reply)
        self.assertEqual(self.telegram.send_message.await_count, 2)
        self.read.assert_called_once()
        self.assertEqual(self.read.call_args.args[2]["fingerprints"], [3])

    async def test_password_redaction_survives_a_change_in_operator_context(self):
        async def operator(text):
            await self.handler.operatorReply(dict(self.event(text), **{"from": "operator"}))
        await operator("密码要改成什么")
        lock = asyncio.Lock()
        self.handler.SESSION_LOCKS["session"] = lock
        async with lock:
            task = asyncio.create_task(self.handler.messageForward(self.event("TestOnly123!")))
            await asyncio.sleep(0)
            await operator("现在用的什么网络，移动吗")
        await task
        self.assertIn("内容已隐藏", self.notice)
        self.assertNotIn("TestOnly123!", str(self.telegram.mock_calls))
        self.read.assert_not_called()

    async def test_failed_photo_preserves_unread_and_alerts_staff(self):
        self.telegram.send_photo.side_effect = TimeoutError()
        event = dict(self.event(""), type="file", content={"type": "image/png", "url": "private-url"})
        with self.assertLogs(level="WARNING"):
            await self.handler.messageForward(event)
        self.assertIn("图片转发失败", self.notice)
        self.assertNotIn("private-url", self.notice)
        self.read.assert_not_called()
