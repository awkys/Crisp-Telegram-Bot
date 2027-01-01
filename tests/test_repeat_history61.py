"""Anonymous offline replays of masked staff events and repeated clarifications."""

import unittest
from datetime import datetime, timezone
from unittest.mock import Mock

from audit_conversations import audit
from replay import replay_session
from support import BOT_NICKNAME
from tests.test_audit import page
from tests.test_replay import staff, user


def audit_history(*events):
    client = Mock()
    client.get.side_effect = [
        page([{"session_id": "synthetic"}]),
        page([dict(event, fingerprint=i) for i, event in enumerate(events)]),
    ]
    return audit(client, {"crisp": {"website": "synthetic"}},
                 datetime.fromtimestamp(0, timezone.utc), datetime.fromtimestamp(900, timezone.utc))


class RepeatHistoryTests(unittest.TestCase):
    def test_named_staff_placeholder_interrupts_pending_text_and_starts_pause(self):
        report = audit_history(user(0, "苹果账号"), staff(1000, "xx xx"), user(3500, "转人工"),
                               user(600999, "你好"), user(601000, "苹果账号"))
        rows = report["按会话合并回放"]
        self.assertEqual(report["统计"]["客服文字占位"], 1)
        self.assertEqual(report["按时间顺序模拟（不核验套餐）"]["人工回复后暂停"], 2)
        self.assertEqual(rows["暂停"], 3)
        self.assertEqual(rows["转人工"], 0)
        self.assertEqual(rows["拟发送答复（含转人工）"], 1)

    def test_bot_or_unattributed_placeholder_does_not_interrupt_batch(self):
        for nickname in (BOT_NICKNAME, None, "xxx", " "):
            with self.subTest(nickname=nickname):
                report = audit_history(user(0, "苹果账号"), staff(500, "xx", nickname),
                                       user(900, "xxxx"), user(1000, "已付款"))
                self.assertNotIn("人工回复后暂停", report["按时间顺序模拟（不核验套餐）"])
                rows = report["按会话合并回放"]
                self.assertEqual(rows["合并批次"], 1)
                self.assertEqual(rows["暂停"], 0)
                self.assertEqual(rows["拟发送答复（含转人工）"], 1)

    def test_named_masked_staff_is_only_evidence_of_intervention(self):
        report = audit_history(user(0, "苹果账号"), staff(500, "系统检测到套餐已过期", BOT_NICKNAME),
                               staff(1000, "xxxx"))
        signals = report["历史答复待复核线索（非错答数）"]
        self.assertEqual(signals["其中24小时内有后续人工文字"], 1)
        self.assertEqual(signals["账号问题后收到续费提醒"], 1)

    def test_resending_refreshes_eviction_order(self):
        questions = ["怎么注册", "教程在哪", "验证码收不到", "苹果账号", "连不上", "网站打不开",
                     "网站密码忘了", "怎么更新订阅", "怎么注册", "你好", "怎么注册"]
        rows = replay_session([user(i * 18000, q) for i, q in enumerate(questions)], {})
        self.assertTrue(all(row["outcome"] == "answered" for row in rows[:-1]))
        self.assertEqual(rows[0]["reply"], rows[-3]["reply"])
        self.assertTrue(rows[-1]["repeat"])
        self.assertIsNone(rows[-1]["reply"])

    def test_identical_clarification_waits_for_details_without_forcing_handoff(self):
        for query in ("苹果账号", "更新小火箭要苹果账号", "连不上", "手机连不上", "网站打不开"):
            with self.subTest(query=query):
                rows = replay_session([user(i * 121000, query) for i in range(4)], {})
                sent = [r["reply"] for r in rows if r["reply"]]
                self.assertEqual(len(sent), 1 if query == "网站打不开" else 2)
                self.assertEqual(len(sent), len(set(sent)))
                self.assertTrue(all(row["repeat"] for row in rows[2:]))
                self.assertFalse(any(row["handoff"] for row in rows))

    def test_suppressed_prompt_does_not_renew_the_original_window(self):
        q = "网站打不开"
        first, repeat, expired = replay_session([user(0, q), user(599999, q), user(600000, q)], {}, delay=0)
        self.assertTrue(repeat["repeat"])
        self.assertEqual(expired["reply"], first["reply"])
        resolved = replay_session([user(0, q), user(121000, q), user(126000, "问题解决了"), user(130000, q)], {})
        self.assertEqual(resolved[-1]["reply"], first["reply"])

    def test_new_evidence_still_gets_a_response(self):
        for query, detail, expected in (
            ("网站打不开", "云猫", "网站主站"),
            ("网站打不开", "我忘记了", "原站核实"),
            ("连不上", "节点全部超时", "网络对照结果"),
            ("连不上", "电脑和手机都连不上了", "排查结果确认"),
            ("连不上", "现在手机也连不上", "设备对比"),
            ("连不上", "换了热点还是连不上", "排查后仍失败"),
            ("苹果账号", "已付费刷新了还是没有账号", "账号入口核实"),
            ("苹果账号", "转人工", "人工"),
        ):
            with self.subTest(detail=detail):
                rows = replay_session([user(i * 121000, query) for i in range(3)] + [user(365000, detail)], {})
                self.assertEqual(rows[-1]["topic"], expected)
                self.assertTrue(rows[-1]["reply"])
                self.assertFalse(rows[-1]["repeat"])

    def test_failed_attempt_after_clarification_is_not_swallowed_by_cooldown(self):
        questions = [user(0, "连不上"), user(121000, "连不上")]
        for msg in ("我照做了还是连不上", "我按你说的做了还是连不上"):
            with self.subTest(msg=msg):
                row = replay_session(questions + [user(242000, msg)], {})[-1]
                self.assertTrue(row["handoff"])
                self.assertFalse(row["repeat"])
        for msg in ("如果我照做了还是连不上怎么办", "我还没操作，万一还是连不上怎么办"):
            with self.subTest(msg=msg):
                self.assertFalse(replay_session(questions + [user(242000, msg)], {})[-1]["handoff"])
