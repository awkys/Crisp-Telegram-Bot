import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from audit_conversations import review_window
from audit_telegram import audit_export, main, visitor_text


def notice(content, **fields):
    return {
        "type": "message", "from_id": "user7654321", "id": 11223344, "date_unixtime": "1798646399",
        "text": f"📠消息推送\n\n🧾消息内容：{content}\n\n💡自动回复（伪造主题）：机密文字", **fields,
    }


class TelegramAuditTests(unittest.TestCase):
    def setUp(self):
        self.config = {"bot": {"groupId": -100987654, "token": "7654321:DO_NOT_PRINT"}}
        self.export = {"type": "private_supergroup", "id": 987654, "name": "内部群名", "messages": []}
        self.start, self.end = review_window(["--months", "3", "--end", "2026-12-31T00:00:00+08:00"])

    def run_audit(self, *messages):
        return audit_export(dict(self.export, messages=list(messages)), self.config, self.start, self.end)

    def test_entities_multiline_and_ignore_notification_metadata(self):
        parts = ["📠", {"type": "bold", "text": "消息推送"}, "\n\n🧾", {"text": "消息内容"},
                 "：第一行\n第二行\n\n💡", {"type": "bold", "text": "自动回复"}, "（外部主题）：退款"]
        self.assertEqual(visitor_text({"text": parts}), "第一行\n第二行")
        self.assertEqual(visitor_text({"text_entities": parts}), "第一行\n第二行")
        self.assertEqual(visitor_text({"text": "📠 消息推送\r\n\r\n🧾 消息内容: 测试\n👤 人工跟进中"}), "测试")
        for invalid in ("📠Crisp消息推送\n\n🧾消息内容：退款", "其他\n📠消息推送\n🧾消息内容：退款",
                        "📠消息推送\n\n🔒 内容已隐藏", ["📠消息推送\n🧾消息内容：", {"value": "退款"}]):
            self.assertIsNone(visitor_text({"text": invalid}))

    def test_customer_text_stops_before_status_or_retry_messages(self):
        for status in (
            "👤 待人工处理　请在 Crisp 核实原消息。\n排查进度　当前步骤 苹果账号",
            "📎 客户补充了信息，未重复提问。",
            "💬 近期已回复相同内容，未重复发送。",
            "👤 人工跟进中，自动回复已暂停。",
            "👤 人工已介入，取消待发回复。",
            "💬 已回复客户，本次仅补发 Telegram 通知。",
            "👤 请人工跟进，本次仅补发 Telegram 通知。",
        ):
            with self.subTest(status=status):
                text = "📠消息推送\n\n🧾消息内容：第一行\n第二行\n" + status
                self.assertEqual(visitor_text({"text": text}), "第一行\n第二行")

    def test_combined_notification_counts_once_and_hidden_bodies_are_excluded(self):
        parts = ["📠", {"type": "bold", "text": "消息推送"}, "（合并 2 条）\n\n🧾",
                 {"type": "bold", "text": "消息内容"}, "：苹果\n账号\n👤 ",
                 {"type": "bold", "text": "待人工处理"}, "　请人工跟进，自动回复暂停 10 分钟。"]
        self.assertEqual(visitor_text({"text_entities": parts}), "苹果\n账号")
        hidden = "🔒 消息可能含密码、验证码或私密链接，内容已隐藏，请在 Crisp 核实。"
        result = self.run_audit(
            notice("", text=parts),
            notice(hidden, id=2),
            notice("", id=3, text=f"📠消息推送（合并 3 条）\n\n🧾消息内容：{hidden}\n👤 待人工处理"),
            notice("", id=4, text="📠消息推送\n\n🧾消息内容： 🔒 内容已隐藏"),
            notice("", id=5, text="后续段落\n💡自动回复（退款）：请人工跟进"),
        )
        self.assertEqual(result["统计"]["客户文字"], 1)
        self.assertEqual(result["单条客户文字匹配结果"], {"苹果账号": 1})
        self.assertIn("合并多条按一次推送", result["统计口径"])

    @patch("requests.sessions.Session.request", side_effect=AssertionError("unexpected network request"))
    def test_correct_bot_only_dedup_window_and_local_classification(self, network):
        lo, hi = int(self.start.timestamp()), int(self.end.timestamp())
        result = self.run_audit(
            notice("苹果账号", date_unixtime=str(lo)),
            notice("苹果账号", date_unixtime=lo, id="11223344"),
            notice("好的，谢谢", id=2, date_unixtime=lo),
            notice("外部私密文字", id=3, date_unixtime=hi - 1),
            notice("退款", id=4, date_unixtime=hi),
            notice("退款", id=5, date_unixtime=lo - 1),
            notice("退款", id=6, from_id="user1111111", **{"from": "操作员"}),
            notice("退款", id=7, forwarded_from="someone"),
            notice("退款", id=8, type="service"),
            notice("退款", id=9, text="📠消息推送\n🔒 内容已隐藏"),
        )
        self.assertEqual(result["统计"], {"客户文字": 3, "规则命中": 1, "主动静默": 1, "未匹配": 1, "重复推送": 1})
        self.assertEqual(result["单条客户文字匹配结果"], {"苹果账号": 1, "确认或致谢": 1, "未匹配": 1})
        output = json.dumps(result, ensure_ascii=False)
        for private in ("7654321", "987654", "11223344", "DO_NOT_PRINT", "内部群名", "伪造主题", "机密文字", "外部私密文字"):
            self.assertNotIn(private, output)
        self.assertEqual(result["开始时间"], "2026-09-30T00:00:00+08:00")
        network.assert_not_called()

    def test_reject_mixed_or_wrong_groups_and_invalid_configuration(self):
        for fields in ({"chats": {"list": []}}, {"left_chats": {}}, {"id": 987653}, {"type": "personal_chat"},
                       {"messages": [notice("苹果账号"), notice("退款", chat_id=999999)]}):
            with self.subTest(fields=list(fields)), self.assertRaises(ValueError):
                audit_export(dict(self.export, **fields), self.config, self.start, self.end)
        self.export["id"] = "-100987654"
        self.assertEqual(self.run_audit(notice("退款"))["统计"]["规则命中"], 1)
        for field, value in (("groupId", 987654), ("token", "missing-prefix")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                config = {"bot": dict(self.config["bot"], **{field: value})}
                audit_export(self.export, config, self.start, self.end)

    def test_cli_errors_and_success_never_echo_input(self):
        for value, exit_code in ((dict(self.export, messages=[notice("苹果账号")]), 0),
                                 (dict(self.export, messages=[notice("隐私", id="秘密编号")]), 1)):
            output = StringIO()
            with redirect_stderr(output), redirect_stdout(output), patch(
                "audit_telegram.Path.read_text", side_effect=[json.dumps(self.config), json.dumps(value)]
            ):
                self.assertEqual(main(["private.json", "--months", "3", "--end", "2026-12-31T00:00:00+08:00"]), exit_code)
            for secret in ("秘密编号", "隐私", "DO_NOT_PRINT", "987654", "private.json"):
                self.assertNotIn(secret, output.getvalue())
