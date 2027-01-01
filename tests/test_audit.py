import json
import unittest
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import Mock

from audit_conversations import BEIJING, audit, review_window


def page(data, status=200):
    response = Mock(status_code=status)
    response.json.return_value = {"data": data, "error": False}
    return response


def message(stamp, sender="user", kind="text"):
    return dict(timestamp=stamp, fingerprint=stamp, type=kind, content="你好，机密文字", **{"from": sender})


class ReviewWindowTests(unittest.TestCase):
    def test_defaults_and_explicit_days_retain_rolling_day_windows(self):
        for args, days in (([], 30), (["--days", "7"], 7)):
            start, end = review_window(args + ["--end", "2026-12-29T07:15:35+08:00"])
            self.assertEqual(end - start, timedelta(days=days))
            self.assertEqual(end.isoformat(), "2026-12-28T23:15:35+00:00")

    def test_months_use_beijing_calendar_and_clip_only_the_final_day(self):
        for months, end, expected in (
            (3, "2026-12-29T07:15:35+08:00", "2026-09-29T07:15:35+08:00"),
            (3, "2026-05-31T00:15:35+08:00", "2026-02-28T00:15:35+08:00"),
            (1, "2024-03-30T23:15:35Z", "2024-02-29T07:15:35+08:00"),
            (3, "2025-03-01T00:15:35+08:00", "2024-12-01T00:15:35+08:00"),
            (3, "2025-02-28T17:15:35-08:00", "2024-12-01T09:15:35+08:00"),
        ):
            with self.subTest(months=months, end=end):
                start, _ = review_window(["--months", str(months), "--end", end])
                self.assertEqual(start.astimezone(BEIJING).isoformat(), expected)

    def test_invalid_windows_fail_before_config_or_crisp_access(self):
        for args in (["--days", "0"], ["--months", "-1"], ["--months", "30000"],
                     ["--months", "3", "--days", "1"], ["--end", "bad"],
                     ["--end", "2026-12-29T07:15:35"], ["--end", "2026-12-29T07:15:35.1234Z"]):
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                review_window(args)
            self.assertEqual(exc.exception.code, 2)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.config = {"crisp": {"website": "site"}, "autoreply": {"机密文字": "机密答复"}}
        self.start = datetime.fromtimestamp(1, timezone.utc)
        self.end = datetime.fromtimestamp(2, timezone.utc)

    def run_audit(self):
        return audit(self.client, self.config, self.start, self.end)

    def test_list_filter_is_utc_and_report_is_in_beijing_time(self):
        self.start = datetime.fromisoformat("2026-09-29T07:15:35.123+08:00")
        self.end = datetime.fromisoformat("2026-12-28T23:15:35.123+00:00")
        self.client.get.return_value = page([])
        result = self.run_audit()
        params = self.client.get.call_args.kwargs["params"]
        self.assertEqual(params["filter_date_start"], "2026-09-28T23:15:35.123Z")
        self.assertEqual(result["开始时间"], "2026-09-29T07:15:35.123000+08:00")
        self.assertEqual(result["截止时间（不含）"], "2026-12-29T07:15:35.123000+08:00")

    def test_all_inboxes_paging_boundaries_no_customer_identifiers_or_side_effects(self):
        first = {"session_id": "session_private", "created_at": 0}
        self.client.get.side_effect = [
            page([first], 206),
            page([first, {"session_id": "session_second"}]),
            page([message(1500), message(1800, "operator"), message(2000)], 206),
            page([message(999), message(1000), message(1500)]),
            page([message(1500, kind="file")]),
        ]
        result = self.run_audit()
        self.assertEqual(result["统计"], {
            "遍历会话": 2, "含客户文字的会话": 1, "消息页": 3,
            "客户文字": 2, "客服文字（含机器人）": 1, "记录": 4, "规则命中": 2,
        })
        calls = self.client.get.call_args_list
        self.assertEqual(calls[0].kwargs["params"]["filter_inbox_id"], "all")
        self.assertEqual(calls[3].kwargs["params"], {"timestamp_before": 1500})
        self.assertTrue(all(call[0] == "get" for call in self.client.method_calls))
        output = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("session_private", output)
        self.assertNotIn("机密答复", output)
        self.assertNotIn("你好，机密文字", output)

    def test_unavailable_history_does_not_count_as_misses_or_hide_first_readable_question(self):
        self.client.get.side_effect = [
            page([{"session_id": "a"}, {"session_id": "b"}]),
            page([dict(message(1100), content="xxx x"), dict(message(1200), content="苹果账号")]),
            page([dict(message(1100), content="xx\nx"), dict(message(1300, "operator"), content="xxx")]),
        ]
        result = self.run_audit()
        counts = result["统计"]
        replay = result["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(counts["客户文字"], 3)
        self.assertEqual(counts["客户文字占位"], 2)
        self.assertEqual(counts["客服文字占位"], 1)
        self.assertEqual(counts["含客户文字的会话"], 2)
        self.assertEqual(replay["含可分析客户文字的会话"], 1)
        self.assertEqual(replay["可分析客户文字"], 1)
        self.assertEqual(replay["首条客户文字命中"], 1)
        self.assertEqual(replay["单句未匹配"], 0)
        self.assertEqual(result["单条客户文字匹配结果"], {"苹果账号": 1})
        self.assertEqual(result["按会话合并回放"]["客户文字批次"], 1)
        self.assertEqual(result["按会话合并回放"]["合并批次"], 0)

    def test_batches_reuse_each_page_and_keep_separate_text_outcomes(self):
        self.end = datetime.fromtimestamp(1000, timezone.utc)
        self.client.get.side_effect = [
            page([{"session_id": "hidden-id"}, {"session_id": "another"}]),
            page([dict(message(9000), content="在吗"), dict(message(6000), content="转人工")], 206),
            page([dict(message(1900), content="已付费"), dict(message(1000), content="苹果账号")]),
            page([dict(message(1000), content="待分类甲"), dict(message(5000), content="谢谢"),
                  dict(message(11000), content="待分类乙")]),
        ]
        result = self.run_audit()
        batches = result["按会话合并回放"]
        self.assertEqual(len(self.client.get.call_args_list), 4)
        self.assertEqual(result["统计"]["消息页"], 3)
        self.assertEqual(result["按时间顺序模拟（不核验套餐）"]["可分析客户文字"], 7)
        self.assertEqual(batches["合并等待秒数"], 2)
        self.assertEqual(batches["客户文字批次"], 6)
        self.assertEqual(batches["合并批次"], 1)
        self.assertEqual(batches["拟发送答复（含转人工）"], 3)
        self.assertEqual(batches["转人工"], 2)
        self.assertEqual(batches["暂停"], 1)
        self.assertEqual(batches["未答待人工"], 1)
        self.assertEqual(batches["确认或致谢静默"], 1)
        for private in ("待分类甲", "已付费", "hidden-id", "工作人员会结合"):
            self.assertNotIn(private, str(batches))

    def test_batch_delay_setting_and_placeholder_operator_are_respected(self):
        for delay, batch_count in [(0, 2), ("0.2", 2), (0.3, 1)]:
            with self.subTest(delay=delay):
                self.config["conversation"] = {"mergeDelaySeconds": delay}
                self.client.get.side_effect = [
                    page([{"session_id": "private"}]),
                    page([dict(message(1000), content="付款失败"), dict(message(1100, "operator"), content="xxx"),
                          dict(message(1200), content="已扣款")]),
                ]
                result = self.run_audit()
                batches = result["按会话合并回放"]
                self.assertEqual(batches["合并等待秒数"], float(delay))
                self.assertEqual(batches["客户文字批次"], batch_count)
                self.assertEqual(batches["转人工"], 1)
                self.assertEqual(batches["暂停"], 0)
                self.assertEqual(result["统计"]["客服文字占位"], 1)

    def test_review_flags_are_per_conversation_and_ignore_resolved_topics(self):
        self.end = datetime.fromtimestamp(2000, timezone.utc)
        self.config["conversation"] = {"mergeDelaySeconds": 0}
        self.config["autoreply"] = {"示例甲": "机密话术", "示例乙": " 机密 话术 "}
        rows = [
            (1000, "示例甲"), (10000, "示例甲"), (15000, "示例甲还是失败"),
            (20000, "示例甲催一下"), (121000, "示例乙"), (140000, "已解决了"),
            (180000, "示例甲"), (780000, "示例乙"),
        ]
        self.client.get.side_effect = [
            page([{"session_id": "a"}, {"session_id": "b"}]),
            page([dict(message(stamp), content=text) for stamp, text in reversed(rows)]),
            page([dict(message(800000), content="示例甲")]),
        ]
        batches = self.run_audit()["按会话合并回放"]
        self.assertEqual(batches["客户文字批次"], 9)
        self.assertEqual(batches["拟发送答复（含转人工）"], 5)
        self.assertEqual(batches["重复被拦"], 3)
        self.assertEqual(batches["2小时内再次拟发送相同话术（含10分钟内）"], {"普通答复": 2, "转人工确认": 0})
        self.assertEqual(batches["待人工复核线索（非错误数）"], {
            "10分钟内再次拟发送相同话术": 1,
            "重复被拦且含失败或催办": 2,
        })
        for private in ("机密话术", "示例甲", "示例乙", "还是失败"):
            self.assertNotIn(private, str(batches))

    def test_two_hour_review_only_counts_visible_handoffs_before_deadline(self):
        self.end = datetime.fromtimestamp(16000, timezone.utc)
        self.config["conversation"] = {"mergeDelaySeconds": 0}
        # The second nudge is staff-only. A staff intervention does not erase
        # the review trail, and an exact two-hour gap starts a new window.
        self.client.get.side_effect = [
            page([{"session_id": "a"}]),
            page([dict(message(8_411_000), content="人工"), dict(message(1_211_000), content="人工"),
                  dict(message(611_000, "operator"), content="请发客户端截图"), dict(message(601_000), content="人工"),
                  dict(message(1000), content="人工")]),
        ]
        result = self.run_audit()["按会话合并回放"]
        self.assertEqual(result["静默转人工"], 1)
        self.assertEqual(result["2小时内再次拟发送相同话术（含10分钟内）"], {"普通答复": 0, "转人工确认": 1})

    def test_batch_attachments_provide_context_without_counting_as_text(self):
        self.client.get.side_effect = [
            page([{"session_id": "private"}]),
            page([dict(message(1000, kind="file"), content={"type": "image/png", "url": "private-image"}),
                  dict(message(1200), content="这是怎么了？")]),
        ]
        batches = self.run_audit()["按会话合并回放"]
        self.assertEqual(batches["客户文字批次"], 1)
        self.assertEqual(batches["转人工"], 1)
        self.assertEqual(batches["未答待人工"], 0)
        self.assertNotIn("private-image", str(batches))

    def test_incomplete_read_raises_instead_of_reporting_partial_success(self):
        session = page([{"session_id": "session"}])
        for replies in ([session, page([], 429)], [session, page([message(1500)], 206), page([message(1500)], 206)]):
            self.client.get.side_effect = replies
            with self.assertRaises(RuntimeError):
                self.run_audit()

    def test_context_is_chronological_and_does_not_cross_sessions(self):
        self.client.get.side_effect = [
            page([{"session_id": "a"}, {"session_id": "b"}]),
            page([dict(message(1800), content="已扣款")], 206),
            page([dict(message(1000), content="付款失败")]),
            page([dict(message(1100), content="已扣款"), dict(message(1400), content="好的，谢谢")]),
        ]
        result = self.run_audit()
        replay = result["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(replay["上文改变分类"], 1)
        self.assertEqual(replay["其中单句未命中"], 1)
        self.assertEqual(replay["确认或致谢"], 1)
        self.assertEqual(result["统计"]["客户文字"], 4)

    def test_history_uses_multiturn_memory_without_merging_customer_messages(self):
        # A brief greeting should not displace the question about the store account.
        texts = ["苹果账号", "已付费", "在吗", "多久更新", "刷新后还是没有", "我还在等"]
        rows = [dict(message(1000 + index * 100), content=text) for index, text in enumerate(texts)]
        self.client.get.side_effect = [
            page([{"session_id": "first"}, {"session_id": "second"}]),
            page(list(reversed(rows))),
            page([dict(message(1700), content="多久更新")]),
        ]
        result = self.run_audit()
        replay = result["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(replay["可分析客户文字"], 7)
        self.assertEqual(replay["上文补足未匹配"], 2)
        self.assertEqual(replay["暂停期外仍未匹配"], 1)
        self.assertEqual(replay["模拟转人工提示"], 1)
        self.assertEqual(replay["规则转人工后暂停"], 1)
        self.assertEqual(sum(result["单条客户文字匹配结果"].values()), 7)
        self.assertNotIn("我还在等", str(result))
        for term in ("逐条", "实时合并", "AI", "账户", "投递"):
            self.assertIn(term, result["回放范围"])

    def test_staff_acknowledgement_retains_only_unexpired_instruction(self):
        self.end = datetime.fromtimestamp(400000, timezone.utc)
        self.client.get.side_effect = [
            page([{"session_id": "recent"}, {"session_id": "old"}]),
            *[page([
                dict(message(1100, "operator"), content="请去新站注册，我给你转移套餐"),
                dict(message(stamp, "operator"), content="好的"),
                dict(message(stamp + 601000), content="注册好了"),
                dict(message(stamp + 602000), content="在吗"),
            ]) for stamp in (2000, 300000000)],
        ]
        replay = self.run_audit()["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(replay["模拟转人工提示"], 1)
        self.assertEqual(replay["规则转人工后暂停"], 1)
        self.assertEqual(replay["模拟普通回复"], 2)

    def test_silent_resolution_and_handoff_end_the_prior_question(self):
        self.end = datetime.fromtimestamp(1200, timezone.utc)
        self.client.get.side_effect = [
            page([{"session_id": "resolved"}, {"session_id": "transferred"}]),
            page([dict(message(1000), content="苹果账号"), dict(message(3000), content="好了"),
                  dict(message(4000), content="多久更新")]),
            page([dict(message(1000), content="苹果账号"), dict(message(2000), content="转人工"),
                  dict(message(3000), content="多久更新"), dict(message(603000), content="多久更新")]),
        ]
        replay = self.run_audit()["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(replay["确认或致谢"], 1)
        self.assertEqual(replay["规则转人工后暂停"], 1)
        self.assertEqual(replay["暂停期外仍未匹配"], 2)

    def test_replay_limits_identical_answers_across_topics_without_renewing_deadline(self):
        self.end = datetime.fromtimestamp(125, timezone.utc)
        self.config["autoreply"] = {"示例甲": "相同回复", "示例乙": "不同回复", "示例丙": "相同回复"}
        self.client.get.side_effect = [
            page([{"session_id": "a"}]),
            page([dict(message(1000), content="示例甲"), dict(message(2000), content="示例乙"),
                  dict(message(120000), content="示例丙"), dict(message(122000), content="示例丙")]),
        ]
        replay = self.run_audit()["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(replay["可分析客户文字"], 4)
        self.assertEqual(replay["模拟普通回复"], 3)
        self.assertEqual(replay["同类回复限频"], 1)

    def test_unmatched_breakdown_excludes_acknowledgements_and_separates_pauses(self):
        self.client.get.side_effect = [
            page([{"session_id": "a"}, {"session_id": "b"}, {"session_id": "c"}]),
            page([dict(message(1100), content="付款失败"), dict(message(1200), content="已扣款"),
                  dict(message(1300), content="待分类一")]),
            page([dict(message(1200), content="待分类二"), dict(message(1300), content="待分类三")]),
            page([dict(message(1400), content="好的，感谢")]),
        ]
        result = self.run_audit()
        replay = result["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(replay["单句未匹配"], 4)
        self.assertEqual(replay["未匹配首问"], 1)
        self.assertEqual(replay["含未匹配文字的会话"], 2)
        self.assertEqual(replay["客户文字全部未匹配的会话"], 1)
        self.assertEqual(replay["暂停期内未匹配"], 1)
        self.assertEqual(replay["上文补足未匹配"], 1)
        self.assertEqual(replay["暂停期外仍未匹配"], 2)
        self.assertNotIn("待分类", json.dumps(result, ensure_ascii=False))

    def test_repeat_does_not_extend_context_and_staff_follow_up_is_scoped(self):
        self.end = datetime.fromtimestamp(1800, timezone.utc)
        self.client.get.side_effect = [
            page([{"session_id": "a"}, {"session_id": "b"}]),
            page([dict(message(1500), content="付款失败"), dict(message(50000), content="付款失败"),
                  dict(message(605000), content="已扣款")]),
            page([message(1000, "operator"), dict(message(610000), content="还是不行")]),
        ]
        replay = self.run_audit()["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(replay["同类回复限频"], 1)
        self.assertEqual(replay["模拟普通回复"], 1)
        self.assertEqual(replay["模拟转人工提示"], 1)
        self.assertEqual(replay["上文补足未匹配"], 1)
        self.assertEqual(replay["暂停期外仍未匹配"], 1)

    def test_delayed_registration_after_staff_request_and_silent_details(self):
        self.end = datetime.fromtimestamp(250000, timezone.utc)
        self.client.get.side_effect = [
            page([{"session_id": "a"}, {"session_id": "b"}]),
            page([dict(message(1100, "operator"), content="去新站注册，我给你转移套餐"),
                  dict(message(1200), content="好的"),
                  dict(message(200000000), content="注册了"),
                  dict(message(200005000), content="在吗")]),
            page([dict(message(1100), content="注册了"),
                  dict(message(1200), content="邮箱：demo@example.org")]),
        ]
        result = self.run_audit()
        replay = result["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(replay["上文改变分类"], 1)
        self.assertEqual(replay["人工暂停期内的文字"], 2)
        self.assertEqual(replay["人工回复后暂停"], 1)
        self.assertEqual(replay["规则转人工后暂停"], 1)
        self.assertEqual(replay["资料补充静默"], 1)
        self.assertNotIn("demo@", str(result))

    def test_contextual_silence_does_not_inflate_unresolved_questions(self):
        self.end = datetime.fromtimestamp(1000, timezone.utc)
        self.client.get.side_effect = [
            page([{"session_id": "a"}]),
            page([dict(message(1000, "operator"), content="您绑定了吗"),
                  dict(message(650000), content="没绑定"), dict(message(660000), content="待分类")]),
        ]
        replay = self.run_audit()["按时间顺序模拟（不核验套餐）"]
        self.assertEqual(replay["单句未匹配"], 2)
        self.assertEqual(replay["上文识别为静默"], 1)
        self.assertEqual(replay["暂停期外仍未匹配"], 1)

    def test_historical_signals_are_anonymous_and_separate_from_replay(self):
        self.config["autoreply"]["你好|在吗"] = "统一问候"
        self.end = datetime.fromtimestamp(200000, timezone.utc)
        def staff(stamp, text, name="智能客服"):
            return dict(message(stamp, "operator"), content=text, user={"nickname": name})

        reminder = "系统检测到套餐已过期，请购买或续费"
        events = [
            dict(message(1000), content="苹果账号"), staff(2000, reminder),
            staff(3000, "请看教程", "示例员工"),
            dict(message(4000), content="我刚续费了，怎么连不上"), staff(5000, reminder),
            dict(message(6000), content="转移之后不能用了"), staff(7000, "套餐是否支持跨站迁移"),
            dict(message(8000), content="你好，客户端为什么打不开"), staff(9000, "统一问候"),
            dict(message(10000), content="你好你好你好你好"), staff(11000, "统一问候"),
            dict(message(12000), content="苹果账号"), staff(13000, reminder, "示例员工"),
            dict(message(14000), content="苹果账号"), message(15000, kind="file"), staff(16000, reminder),
            dict(message(17000), content="苹果账号"), staff(198000, reminder),
            dict(message(199000), content="xxx xxx"), staff(200000, reminder),
            dict(message(201000), content="苹果账号"), staff(202000, reminder),
            staff(100000000, "请看教程", "示例员工"),
        ]
        self.client.get.side_effect = [page([{"session_id": "private"}]), page(list(reversed(events)))]
        result = self.run_audit()
        self.assertEqual(result["历史答复待复核线索（非错答数）"], {
            "账号问题后收到续费提醒": 2, "说明已付款或未到期后收到续费提醒": 1,
            "迁移后故障收到迁移申请说明": 1, "较长问题后收到通用问候": 1,
            "其中24小时内有后续人工文字": 4,
        })
        for phrase in ("示例员工", "private", "请看教程", "我刚续费了", "统一问候"):
            self.assertNotIn(phrase, str(result))
