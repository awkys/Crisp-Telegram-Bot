"""Network follow-ups with synthetic chat fragments and a mocked client."""

import unittest
from unittest.mock import Mock

from support import MANUAL_PAUSE_SECONDS, STAFF_REQUEST_SECONDS, context_topic, operator_topic, route
from tests.test_apple_accounts import BotTestCase


class NetworkDialogueTests(unittest.TestCase):
    rules = {"用不了|节点|热点|延迟|wifi|失败|方案|办法": "generic"}

    def test_lack_of_another_network_does_not_prompt_a_network_comparison(self):
        prior = operator_topic("换个 Wi-Fi 再重新导入")
        self.assertEqual(prior, "人工网络排查")
        for text in ("没有别的 Wi-Fi 了", "我只有这一个 wifi", "没有其它无线网", "没有第二种网络",
                     "我这边就一个网络", "我这边没有手机热点", "只能用手机流量", "没有其他网络可以换，导入不了"):
            with self.subTest(text=text):
                answer = route(text, self.rules, prior)
                self.assertEqual(answer.topic, "单一网络排查")
                self.assertIn("当前网络", answer.content)
                self.assertIn("重新导入", answer.content)
                self.assertNotIn("对比", answer.content)
                self.assertFalse(answer.check_renewal)
                self.assertFalse(answer.handoff)
        for follow_up in ("试过了", "导入还是失败", "测速还是超时", "重新导入了还是没用", "还是连不上"):
            with self.subTest(follow_up=follow_up):
                answer = route(follow_up, self.rules, "单一网络排查")
                self.assertTrue(answer.handoff)
                self.assertFalse(answer.check_renewal)
        self.assertTrue(route("没有其他wifi，更新了还是没用", self.rules, prior).handoff)
        self.assertTrue(route("只有这一个 WiFi，试了没用", self.rules, prior).handoff)

    def test_connections_with_different_results_and_sim_cards_stay_separate(self):
        for text in ("只有 Wi-Fi 不行，热点能用", "用流量可以 Wi-Fi 不行", "电脑用不了但是手机正常"):
            with self.subTest(text=text):
                answer = route(text, self.rules, "人工网络排查")
                self.assertEqual(answer.topic, "网络切换")
                self.assertNotIn("电话卡", answer.content)
                self.assertFalse(answer.handoff)
        self.assertIn("电话卡", route("没有电话卡可以用吗", self.rules).content)
        self.assertNotEqual(route("流量没有了", self.rules).topic, "单一网络排查")

    def test_high_latency_takes_precedence_over_generic_service_or_sales_keywords(self):
        for text in ("节点延迟有点厉害哦", "延迟很大", "所有节点延迟都太高了", "线路延时特别严重",
                     "节点延迟很大，根本用不了", "刚续费了，节点延迟有些高", "我的套餐线路延迟很大"):
            with self.subTest(text=text):
                answer = route(text, self.rules)
                self.assertEqual(answer.topic, "速度与选线")
                self.assertFalse(answer.check_renewal)
                for word in ("延迟较低", "运营商", "时段"):
                    self.assertIn(word, answer.content)
        for text in ("节点延迟不高", "节点延迟大概多少", "付款到账延迟很大", "客服回复延迟很大"):
            with self.subTest(text=text):
                self.assertNotEqual(route(text, {}).topic, "速度与选线")
        self.assertEqual(route("VIP版和企业版延迟一样吗", self.rules).topic, "套餐对比")
        self.assertEqual(route("节点延迟很大，我要退款", self.rules).topic, "退款")
        self.assertEqual(route("节点测速失败，全部超时", self.rules).topic, "连接故障")

    def test_multiple_failed_networks_do_not_retrigger_the_checklist(self):
        for prior in (None, "连接故障", "人工网络排查"):
            for text in ("校园网和热点都试过了还是不行", "Wi-Fi 和流量都用不了", "热点和宽带都超时", "两个网络都连不上"):
                with self.subTest(prior=prior, text=text):
                    answer = route(text, self.rules, prior)
                    self.assertTrue(answer.handoff)
                    self.assertFalse(answer.check_renewal)
                    self.assertNotIn("切换", answer.content)

    def test_request_for_another_solution_respects_the_staff_context_deadline(self):
        staff = operator_topic("请换个 Wi‑Fi 或手机热点再试")
        self.assertEqual(staff, "人工网络排查")
        pause_until = 100 + MANUAL_PAUSE_SECONDS
        deadline = 100 + STAFF_REQUEST_SECONDS
        prior = context_topic(deadline - 1, "问候", deadline - 5, pause_until, staff)
        expired = context_topic(deadline, None, 0, pause_until, staff)
        self.assertEqual(prior, staff)
        self.assertIsNone(expired)
        for text in ("你好，还有其他解决方案吗？", "还有别的解决办法吗", "您好，请问还有没有其它的解决方法呢"):
            with self.subTest(text=text):
                known = route(text, self.rules, prior)
                self.assertEqual(known.topic, "网络复查")
                self.assertTrue(known.handoff)
                self.assertIn("不用重复", known.content)
                unknown = route(text, self.rules, expired)
                self.assertTrue(unknown.handoff)
                self.assertIn("上一步", unknown.content)
                self.assertIn("报错", unknown.content)
                self.assertNotIn("网络", unknown.content)
                self.assertNotIn("导入", unknown.content)

    def test_greetings_and_successful_retries_do_not_escalate(self):
        for text in ("你好", "请问", "还有其他账号吗", "还有别的套餐吗"):
            self.assertFalse(route(text, self.rules, "人工网络排查").handoff)
        for text in ("已经解决了", "你好，已经解决了", "谢谢已解决", "Wi-Fi 和热点都试过了，已恢复正常",
                     "换了热点可以了，谢谢", "Wi-Fi和流量都试过了，现在可以用了"):
            with self.subTest(text=text):
                answer = route(text, self.rules, "人工网络排查")
                self.assertTrue(answer.silent)
                self.assertFalse(answer.handoff)
        self.assertFalse(route("换了 Wi-Fi 就好了？", self.rules, "人工网络排查").silent)


class NetworkDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = NetworkDialogueTests.rules

    async def test_delay_and_later_staff_followup_bypass_renewal_and_ai(self):
        self.handler.openai = Mock()
        session = self.handler.callbackContext.bot_data["session"]
        session["enableAI"] = True
        self.info.update(email=self.email, db_profiles=[dict(self.active, expired_at="2000-01-01")])
        answer, _ = await self.send("节点延迟很大，用不了")
        self.assertIn("延迟较低", answer)
        await self.handler.operatorReply(dict(self.message, **{"from": "operator", "content": "切换手机热点试试"}))
        session["manualUntil"] = self.handler.time.monotonic() - 23 * 3600 + MANUAL_PAUSE_SECONDS
        await self.send("你好")
        answer, notification = await self.send("还有其他解决方案吗")
        self.assertIn("不用重复", answer)
        self.assertIn("人工跟进", notification)
        self.assertNotIn("renewalReminderSentAt", session)
        self.handler.openai.chat.completions.create.assert_not_called()
