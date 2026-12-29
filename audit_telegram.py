"""Offline, standalone review of one Telegram Desktop support group JSON export."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

from audit_conversations import BEIJING, review_window
from support import route


GROUP_TYPES = {"private_supergroup", "public_supergroup", "supergroup", "private_group", "public_group", "group"}
HEADER = re.compile(
    r"^📠[ \t]*消息推送(?:[ \t]*（合并[ \t]*[1-9][0-9]*[ \t]*条）)?\s*\n"
    r"[ \t]*🧾[ \t]*消息内容[ \t]*[:：]"
)
# A hidden notice starts immediately after the colon. Other status lines follow the body.
FOOTER = re.compile(
    r"^[ \t]*(?:💡[ \t]*自动回复|"
    r"👤[ \t]*(?:人工跟进中|缺少排查上文|待人工处理|连续未解决|人工已介入|请人工跟进，本次仅补发)|"
    r"💬[ \t]*(?:近期已回复|已回复客户|仅补发)|📎[ \t]*客户补充了信息|"
    r"🔒[ \t]*(?:消息可能含|内容已隐藏)|⚠️ 自动回复失败|🍎 未查到)",
    re.MULTILINE,
)


def visitor_text(message):
    text = message.get("text", message.get("text_entities"))
    if isinstance(text, list):
        parts = [p.get("text") if isinstance(p, dict) else p for p in text]
        if not all(isinstance(part, str) for part in parts):
            return None
        text = "".join(parts)
    if not isinstance(text, str):
        return None
    header = HEADER.match(text)
    if header:
        return FOOTER.split(text[header.end():], maxsplit=1)[0].strip() or None
    return None


def audit_export(export, config, start, end):
    bot = config["bot"]
    group = re.fullmatch(r"-100([1-9][0-9]*)", str(bot["groupId"]))
    token = re.fullmatch(r"([1-9][0-9]*):\S+", bot["token"])
    if not group or not token:
        raise ValueError("客服群或机器人配置无效")
    # Desktop exports normally omit the Bot API's -100 supergroup prefix.
    group_ids = {group[0], group[1]}
    if (not isinstance(export, dict) or "chats" in export or "left_chats" in export
            or export.get("type") not in GROUP_TYPES or str(export.get("id")) not in group_ids
            or not isinstance(export.get("messages"), list)):
        raise ValueError("请使用配置中客服群的单个聊天 JSON 导出")

    sender = "user" + token[1]
    rules = config.get("autoreply") or {}
    topics = Counter()
    counts = {"客户文字": 0, "规则命中": 0, "主动静默": 0, "未匹配": 0, "重复推送": 0}
    seen = set()
    lower, upper = start.timestamp(), end.timestamp()
    for item in export["messages"]:
        if not isinstance(item, dict) or str(item.get("chat_id", group[1])) not in group_ids:
            raise ValueError("混入其他聊天或格式无效")
        if item.get("type") != "message" or item.get("from_id") != sender or "forwarded_from" in item:
            continue
        content = visitor_text(item)
        if not content:
            continue
        if not all(re.fullmatch(r"[0-9]+", str(item.get(k))) for k in ("date_unixtime", "id")):
            raise ValueError("推送时间或消息编号无效")
        stamp, message_id = int(item["date_unixtime"]), int(item["id"])
        if not lower <= stamp < upper:
            continue
        if (stamp, message_id) in seen:
            counts["重复推送"] += 1
            continue
        seen.add((stamp, message_id))
        result = route(content, rules)
        counts["客户文字"] += 1
        counts["主动静默" if result.silent else "未匹配" if result.content is None else "规则命中"] += 1
        # Never use the export's reply label, visitor text or bot response as a key.
        topics[result.topic] += 1

    return {
        "来源": "Telegram 客服群消息推送（独立复盘，不与 Crisp 相加）",
        "统计口径": "按带消息推送标题的可见客户文字统计，合并多条按一次推送匹配，排除隐藏内容和状态提示，不拼接无标题的续段。",
        "开始时间": start.astimezone(BEIJING).isoformat(),
        "截止时间（不含）": end.astimezone(BEIJING).isoformat(),
        "统计": counts,
        "单条客户文字匹配结果": dict(topics.most_common()),
    }


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0].startswith("-"):
        print("用法：python3 audit_telegram.py result.json [--months 3 | --days 30] [--end 带时区的时间]")
        return 0 if args and args[0] in {"--help", "-h"} else 2
    start, end = review_window(args[1:])
    try:
        config = yaml.safe_load(Path("config.yml").read_text(encoding="utf-8"))
        export = json.loads(Path(args[0]).read_text(encoding="utf-8-sig"))
        report = audit_export(export, config, start, end)
    except (OSError, ValueError, KeyError, TypeError, OverflowError, yaml.YAMLError):
        print("复盘未完成，请检查单群导出格式及客服群、机器人配置。", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
