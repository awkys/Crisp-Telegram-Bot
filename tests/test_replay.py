"""Synthetic, anonymous histories. No configuration files or online services."""

import asyncio
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from replay import replay_session
from support import BOT_NICKNAME, record_handoff
from turns import plan_turn


def user(ms, text, **extra):
    return {"timestamp": ms, "from": "user", "type": "text", "content": text, **extra}


def staff(ms, text, name="测试客服"):
    return {**user(ms, text), "from": "operator", "user": {"nickname": name}}


class ReplayTests(unittest.TestCase):
    def test_historical_automation_does_not_leak_into_the_decision(self):
        history = [
            user(0, "苹果账号"), staff(500, "已转移", BOT_NICKNAME),
            user(1000, "已付费"), user(2500, "密码不对"),
        ]
        original = deepcopy(history)
        rows = replay_session(history, {})
        self.assertEqual(history, original)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["indices"], [0, 2, 3])
        self.assertEqual(rows[0]["timestamp"], 4500)
        self.assertEqual(rows[0]["topic"], "商店登录")
        self.assertIn("每30分钟", rows[0]["reply"])
        self.assertNotIn("新站", rows[0]["summary"])

    def test_deadline_boundary_size_cap_and_disabled_wait(self):
        items = [user(t, "好的") for t in (0, 1300, 2600, 3900, 5200, 6000, 8000)]
        rows = replay_session(items, {})
        self.assertEqual([r["timestamp"] for r in rows], [6000, 8000, 10000])
        self.assertEqual([r["indices"] for r in rows], [[0, 1, 2, 3, 4], [5], [6]])
        self.assertEqual(len(replay_session(items, {}, delay=0)), 7)
        self.assertEqual([r["timestamp"] for r in replay_session(items[:3], {}, max_count=2)], [1300, 4600])

    def test_operator_arrival_while_waiting_wins_and_the_instruction_survives(self):
        rows = replay_session([
            user(0, "苹果账号"), staff(1000, "已转移"), user(600999, "你好"),
            user(601000, "又不行了"), user(605000, "怎么导入"), user(612000, "教程在哪里"),
        ], {})
        self.assertEqual([r["outcome"] for r in rows[:2]], ["paused", "paused"])
        for row in rows[2:]:
            self.assertIn("新站", row["reply"])
            self.assertNotIn("原网站", row["reply"])

    def test_urgent_has_no_wait_and_preempts_an_earlier_batch(self):
        rows = replay_session([
            user(0, "节点超时"), user(800, "转人工", fingerprint=1),
            user(800, "转人工", fingerprint=1), user(3000, "苹果账号"),
        ], {})
        self.assertEqual([r["outcome"] for r in rows], ["paused", "handoff", "paused"])
        self.assertEqual([r["timestamp"] for r in rows], [800, 800, 3000])
        self.assertEqual([r["indices"] for r in rows], [[0], [1], [3]])
        self.assertEqual([r["handoff"] for r in rows], [False, True, False])

    def test_cooldown_survives_greeting_but_not_explicit_resolution(self):
        rows = replay_session([
            user(0, "苹果账号"), user(10000, "在吗"), user(30000, "苹果账号"),
            user(40000, "好了，谢谢"), user(60000, "苹果账号"),
        ], {})
        self.assertEqual([r["repeat"] for r in rows], [False, False, True, False, False])
        self.assertEqual([r["outcome"] for r in rows], ["answered", "answered", "handled", "handled", "answered"])
        self.assertIsNone(rows[2]["reply"])
        self.assertEqual(rows[4]["reply"], rows[0]["reply"])

    def test_no_confirmation_of_payment_and_no_stale_failure_after_timeout(self):
        rows = replay_session([
            user(0, "我刚续费了"), user(40000, "节点超时"), user(600000, "节点超时"),
        ], {})
        self.assertIn("尚未核实", rows[1]["summary"])
        self.assertNotIn("尚未核实", rows[2]["summary"])
        self.assertNotIn("套餐已过期", rows[1]["reply"])

    def test_ordinary_misses_handoff_but_sensitive_fragments_do_not_count(self):
        items = [
            user(0, "验证码"), user(500, "123456"), user(4000, "想咨询一件特殊的事"),
            user(12000, "另外想咨询个事"), user(40000, "价格多少"),
        ]
        with patch.dict("sys.modules", {"handler": None}), \
                patch("requests.sessions.Session.request", side_effect=AssertionError("network disabled")):
            rows = replay_session(items, {})
        self.assertEqual([r["outcome"] for r in rows], ["pending", "pending", "handoff", "paused"])
        self.assertEqual(rows[2]["topic"], "连续未解决")
        self.assertNotIn("123456", str(rows))
        self.assertNotIn("另外想咨询个事", str(rows))

    def test_miss_deadline_and_followup_after_known_answer(self):
        rows = replay_session([
            user(0, "想咨询一件特殊的事"), user(120000, "另外想咨询个事"),
            user(125000, "节点超时"), user(130000, "想咨询一件特殊的事"), user(135000, "在吗"),
        ], {})
        self.assertEqual([r["outcome"] for r in rows], ["pending", "pending", "answered", "pending", "handoff"])

    def test_image_is_a_boundary_without_attachment_download(self):
        rows = replay_session([
            user(0, "节点超时"), user(500, {"type": "image/png", "url": "fake-address"}, type="file"),
            user(1000, "这是怎么了？"),
        ], {})
        self.assertEqual([r["indices"] for r in rows], [[0], [1], [2]])
        self.assertEqual(rows[0]["timestamp"], 500)
        self.assertEqual(rows[1]["outcome"], "pending")
        self.assertEqual(rows[2]["topic"], "截图核实")
        self.assertTrue(rows[2]["handoff"])
        self.assertNotIn("fake-address", str(rows))

    def test_handoff_summary_uses_the_attempts_in_the_last_message(self):
        items = [user(i * 100, part) for i, part in enumerate(("节点超时", "苹果手机", "联通", "重启了", "还是不行"))]
        row, = replay_session(items, {})
        self.assertTrue(row["handoff"])
        for label in ("iOS", "联通", "重启"):
            self.assertIn(label, row["summary"])

    def test_never_merges_sessions_or_guesses_timestamps(self):
        with self.assertRaises(ValueError):
            replay_session([user(3, "你好", session_id="one"), user(5, "节点超时", session_id="two")], {})
        with self.assertRaises(ValueError):
            replay_session([user(None, "你好")], {})
        self.assertEqual(replay_session([], {}), [])

    def test_stable_indices_and_keyless_bursts(self):
        rows = replay_session([user(5000, "苹果账号"), user(0, "你好"), user(0, "你好")], {})
        self.assertEqual([row["indices"] for row in rows], [[1, 2], [0]])
        self.assertEqual(rows[0]["topic"], "问候")
        self.assertEqual(rows[1]["topic"], "苹果账号")


class ReplayParityTests(unittest.TestCase):
    def test_offline_outcomes_and_text_equal_the_real_delivery_policy(self):
        asyncio.run(self._compare_to_live_handler())

    async def _compare_to_live_handler(self):
        import handler
        # Use independent mock transports only for this parity check. The
        # replay implementation must never modify a real handler's globals.
        clock = Mock()
        rules = {"苹果|ios": "苹果通用说明"}
        scenarios = [
            ["苹果账号", "已付费", "在吗", "密码不对", "密码还是不对", "谢谢"],
            ["想咨询一件特殊的事", "另外想咨询个事", "苹果账号"],
            ["想咨询一件特殊的事", "在吗", "你好"],
            ["想咨询一件特殊的事", "你好", "已付费", "节点超时"],
            ["麻烦帮我看一下", "还是不行", "123", "你好", "好的，谢谢"],
            ["节点超时", "我是苹果手机", "移动", "换了热点", "还是不行"],
            ["节点超时", "在吗", "节点超时", "好了谢谢", "节点超时"],
            ["验证码123456", "https://example.org/help", "想咨询一件特殊的事", "节点超时"],
            ["一键导入没反应", "我已经装了", "还是没反应"],
        ]
        with patch.object(handler, "openai", None, create=True), patch.object(handler, "time", clock), \
                patch.object(handler, "renewal_reminder", return_value=None), \
                patch.object(handler, "send_text_to_client") as send, \
                patch.object(handler, "pause_automation", side_effect=lambda s: record_handoff(s, None, clock.monotonic())):
            for parts in scenarios:
                items = [user(i * 5000, text) for i, text in enumerate(parts)]
                session = {"enableAI": False}
                rows = replay_session(items, rules, delay=0)
                self.assertEqual(len(rows), len(items))
                for item, row in zip(items, rows):
                    text = item["content"]
                    now = item["timestamp"] / 1000
                    clock.monotonic.return_value = now
                    initial = plan_turn([text], session, rules, now)
                    paused = session.get("manualUntil", 0) > now
                    send.reset_mock()
                    actual = await handler.auto_reply("offline", session, text, initial, {}, [], [{}])
                    with self.subTest(parts=parts, ms=item["timestamp"]):
                        self.assertEqual(row["outcome"], "paused" if paused else actual)
                        self.assertEqual(row["reply"], send.call_args.args[1] if send.called else None)
                        self.assertEqual(row["handoff"], actual == "handoff")
