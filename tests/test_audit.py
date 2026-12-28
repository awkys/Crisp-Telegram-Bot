import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock

from audit_conversations import audit


def page(data, status=200):
    response = Mock(status_code=status)
    response.json.return_value = {"data": data, "error": False}
    return response


def message(stamp, sender="user", kind="text"):
    return dict(timestamp=stamp, fingerprint=stamp, type=kind, content="你好，机密文字", **{"from": sender})


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.config = {"crisp": {"website": "site"}, "autoreply": {"机密文字": "机密答复"}}
        self.start = datetime.fromtimestamp(1, timezone.utc)
        self.end = datetime.fromtimestamp(2, timezone.utc)

    def run_audit(self):
        return audit(self.client, self.config, self.start, self.end)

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
        self.assertEqual(replay["资料补充静默"], 1)
        self.assertNotIn("demo@", str(result))
