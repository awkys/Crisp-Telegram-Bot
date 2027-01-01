"""Read-only Crisp review. No bot imports, attachments, chat exports or AI calls."""

import argparse
import calendar
import json
import math
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from dialogue import duplicate_operator_event, is_resolved, observe_paused_turn, remember_turn
from navigation import record_operator
from replay import replay_session
from support import (
    APPLE_TOPICS, BOT_NICKNAME, compact, is_operator_reply, is_placeholder, payment_context_at, record_handoff, route,
)
from turns import is_repeat, plan_turn, record_reply

BEIJING = timezone(timedelta(hours=8))


def review_window(argv=None):
    """Resolve calendar months in Beijing time, independently of the host time zone."""
    parser = argparse.ArgumentParser(description="只读统计 Crisp 近期会话及本地规则覆盖情况")
    length = parser.add_mutually_exclusive_group()
    length.add_argument("--days", type=int, help="回溯天数，默认 30 天")
    length.add_argument("--months", type=int, help="按北京时间回溯月数，目标月份无同日时落在月末")
    parser.add_argument("--end", help="不含截止时刻，需带时区，例如 2026-12-29T07:15:35+08:00，默认当前时间")
    args = parser.parse_args(argv)
    if args.months is not None and args.months <= 0:
        parser.error("--months 必须为正整数")
    if args.days is not None and args.days <= 0:
        parser.error("--days 必须为正整数")
    if args.end is None:
        end = datetime.now(BEIJING).replace(microsecond=0)
    else:
        try:
            iso_end = args.end[:-1] + "+00:00" if args.end.endswith("Z") else args.end
            end = datetime.fromisoformat(iso_end)
        except ValueError:
            parser.error("--end 必须为带时区的 ISO 8601 时间")
        if end.tzinfo is None or end.microsecond % 1000:
            parser.error("--end 需带时区，时间精度最多为毫秒")
    try:
        end = end.astimezone(BEIJING)
        if args.months is not None:
            year, month = divmod(end.year * 12 + end.month - 1 - args.months, 12)
            day = min(end.day, calendar.monthrange(year, month + 1)[1])
            start = end.replace(year=year, month=month + 1, day=day)
        else:
            start = end - timedelta(days=args.days or 30)
        return start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        parser.error("回溯的日期超出有效范围")


def read_page(client, url, **params):
    response = client.get(url, params=params, timeout=(8, 25), allow_redirects=False)
    if response.status_code not in (200, 206):
        raise RuntimeError(f"Crisp HTTP {response.status_code}")
    body = response.json()
    if body.get("error") or not isinstance(body.get("data"), list):
        raise RuntimeError("Crisp 返回异常，无法确认分页完整性")
    return body["data"], response.status_code == 206


def conversations(client, base, start):
    seen = set()
    page = 1
    start_utc = start.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    while True:
        # Filter on last update, including older conversations that resumed in the window.
        batch, more = read_page(
            client, f"{base}/conversations/{page}", per_page=50, filter_inbox_id="all",
            order_date_updated=1, filter_date_start=start_utc,
        )
        before = len(seen)
        for item in batch:
            session_id = item["session_id"]
            if session_id not in seen:
                seen.add(session_id)
                yield session_id
        if not batch or (not more and len(batch) < 50):
            return
        if len(seen) == before:
            raise RuntimeError("会话分页没有前进")
        page += 1


def messages(client, url, start_ms, end_ms, counts):
    seen = set()
    before = end_ms
    while True:
        batch, more = read_page(client, url, timestamp_before=before)
        counts["消息页"] += 1
        for item in batch:
            timestamp = item["timestamp"]
            key = (item.get("from"), timestamp, item["fingerprint"])
            if start_ms <= timestamp < end_ms and key not in seen:
                seen.add(key)
                yield item
        if not more or not batch:
            return
        oldest = min(item["timestamp"] for item in batch)
        if oldest <= start_ms:
            return
        if oldest >= before:
            raise RuntimeError("消息分页没有前进")
        before = oldest


def _keep_for_replay(item):
    if item["type"] != "text" or not is_placeholder(item.get("content")):
        return True
    # A named staff event still ends the current batch and starts the pause.
    # Without an author the hidden message could equally be an old bot reply.
    nickname = (item.get("user") or {}).get("nickname")
    return (is_operator_reply(item) and isinstance(nickname, str)
            and bool(nickname.strip()) and not is_placeholder(nickname))


def review_bot_replies(history, rules, signals):
    """Flag adjacent historical replies for inspection. Never label them as errors."""
    greetings = {compact(value) for key, value in rules.items() if isinstance(value, str)
                 and {"你好", "您好", "在吗"}.intersection(key.split("|"))}
    last_staff = None
    # Look forward only for review evidence. Never pass it to the simulated router.
    for index in range(len(history) - 1, 0, -1):
        item = history[index]
        if item["type"] != "text" or item["from"] != "operator":
            continue
        text = item.get("content")
        nickname = (item.get("user") or {}).get("nickname")
        if not nickname or not isinstance(text, str) or not _keep_for_replay(item):
            continue
        if nickname != BOT_NICKNAME:
            last_staff = item["timestamp"]
            continue
        question = history[index - 1]
        content = question.get("content")
        if (question["from"] != "user" or question["type"] != "text"
                or not isinstance(content, str) or is_placeholder(content)
                or item["timestamp"] - question["timestamp"] > 180_000):
            continue
        flag = reply_signal(content, route(content, rules).topic, compact(text), greetings)
        if flag:
            signals[flag] += 1
            if last_staff is not None and last_staff - item["timestamp"] <= 86_400_000:
                signals["其中24小时内有后续人工文字"] += 1


def reply_signal(content, topic, answer, greetings):
    """Use a few specific historical templates, not every reply beginning with 你好."""
    if "系统检测到" in answer and re.search(r"套餐已过期|流量已用完|购买或续费", answer):
        if topic in APPLE_TOPICS | {"登录提醒", "商店退出", "误登系统账号", "个人苹果账号"}:
            return "账号问题后收到续费提醒"
        if payment_context_at(content, 1, None) is not None:
            return "说明已付款或未到期后收到续费提醒"
    if topic == "迁移后导入" and re.search(r"是否支持跨站迁移|迁移条件", answer):
        return "迁移后故障收到迁移申请说明"
    if topic not in {"问候", "在线咨询", "确认或致谢", "确认或补充", "敏感资料", "资料补充"}:
        if (answer in greetings or "您好,这里是统一在线" in answer) and len(compact(content)) > 5:
            return "较长问题后收到通用问候"
    return None


def review_session(items, rules, counts, topics, context_counts, signals=None):
    """Replay individual messages on the historical clock, isolated to one conversation."""
    session = {}
    pause_source = None
    text_count = missed = 0
    has_customer_text = False
    operator_events = {}
    history = [item for item in sorted(items, key=lambda message: message["timestamp"])
               if not (is_operator_reply(item) and duplicate_operator_event(operator_events, item))]
    if signals is not None:
        review_bot_replies(history, rules, signals)
    for item in history:
        counts["记录"] += 1
        now = item["timestamp"] / 1000
        if item["from"] == "operator":
            if item["type"] == "text":
                counts["客服文字（含机器人）"] += 1
                if is_placeholder(item.get("content")):
                    counts["客服文字占位"] += 1
            if is_operator_reply(item) and _keep_for_replay(item):
                record_operator(session, item.get("content") if item["type"] == "text" else None, now)
                pause_source = "人工回复后暂停"
            continue
        if item["from"] != "user":
            continue
        content = item.get("content")
        if item["type"] == "file" and isinstance(content, dict) and str(content.get("type")).startswith("image/"):
            session["lastImageAt"] = now
        if item["type"] != "text" or not isinstance(content, str):
            continue
        counts["客户文字"] += 1
        if not has_customer_text:
            counts["含客户文字的会话"] += 1
            has_customer_text = True
        if is_placeholder(content):
            counts["客户文字占位"] += 1
            continue
        baseline = route(content, rules)
        topics[baseline.topic] += 1
        counts["规则命中"] += int(baseline.content is not None)
        unmatched = baseline.topic == "未匹配"
        missed += int(unmatched)
        if not text_count:
            context_counts["含可分析客户文字的会话"] += 1
            context_counts["首条客户文字命中"] += int(baseline.content is not None)
            context_counts["未匹配首问"] += int(unmatched)
        text_count += 1
        if now < session.get("manualUntil", 0):
            observe_paused_turn(session, content)
            context_counts["人工暂停期内的文字"] += 1
            context_counts[pause_source] += 1
            context_counts["暂停期内未匹配"] += int(unmatched)
            continue
        decision = plan_turn([content], session, rules, now)
        if decision.topic == "未匹配":
            session.pop("staffPortal", None)
        if unmatched:
            if decision.silent:
                context_counts["上文识别为静默"] += 1
            elif decision.content is not None:
                context_counts["上文补足未匹配"] += 1
            else:
                context_counts["暂停期外仍未匹配"] += 1
        if decision.silent:
            if decision.handoff:
                context_counts["静默转人工"] += 1
                record_handoff(session, None, now, decision=decision)
                pause_source = "规则转人工后暂停"
                continue
            remember_turn(session, content, decision, now)
            if decision.topic in {"确认或致谢", "确认或补充"}:
                context_counts["确认或致谢"] += 1
            elif decision.topic in {"资料补充", "敏感资料"}:
                context_counts["资料补充静默"] += 1
            else:
                context_counts["保留待核实"] += 1
            continue
        if decision.topic != baseline.topic:
            context_counts["上文改变分类"] += 1
            if baseline.content is None and decision.content is not None:
                context_counts["其中单句未命中"] += 1
        paid_at = payment_context_at(content, now, session.get("lastPaymentAt"))
        if paid_at is None:
            session.pop("lastPaymentAt", None)
        else:
            session["lastPaymentAt"] = paid_at
        if baseline.check_renewal and (not decision.check_renewal or paid_at is not None):
            context_counts["上文避免续费检查"] += 1
        if decision.handoff:
            context_counts["模拟转人工提示"] += 1
            record_handoff(session, None, now, decision=decision)
            pause_source = "规则转人工后暂停"
        elif isinstance(decision.content, str):
            repeat = is_repeat(session, decision, now)
            remember_turn(session, content, decision, now, repeat=repeat)
            if repeat:
                context_counts["同类回复限频"] += 1
                continue
            context_counts["模拟普通回复"] += 1
            record_reply(session, decision, now)
    if text_count:
        context_counts["可分析客户文字"] += text_count
        context_counts["单句未匹配"] += missed
        context_counts["含未匹配文字的会话"] += int(missed > 0)
        context_counts["客户文字全部未匹配的会话"] += int(missed == text_count)


_FAILURE_OR_CHASE = re.compile(
    r"(?<!没有)(?<!未)(?:失败|超时)|没(?:有)?(?:反应|到账|生效|解决|恢复)|打不开|连不上|用不了"
    r"|(?:还是|仍然|依旧|依然|试了|试过了).{0,8}(?:不行|没用|没有|不对|没好|一样|不可以)"
    r"|催(?:一下|办|促)|还在等|等了.{1,8}(?:分钟|小时|天)|尽快(?:处理|解决|回复)"
    r"|(?:怎么|为什么|一直|还|都)(?:没(?:有)?|不)(?:人)?(?:回复|处理|理我)|处理到哪|进度怎么样"
)


def review_batches(history, rules, report):
    """Count text batches only. Attachments still delimit batches and inform follow-ups."""
    visible = [item for item in history if _keep_for_replay(item)]
    signals = report["待人工复核线索（非错误数）"]
    sent = {}
    for row in replay_session(visible, rules, delay=report["合并等待秒数"]):
        parts = [visible[i]["content"] for i in row["indices"]
                 if visible[i]["type"] == "text" and isinstance(visible[i].get("content"), str)]
        if not parts:
            continue
        report["客户文字批次"] += 1
        report["合并批次"] += int(len(parts) > 1)
        if any(is_resolved(part) for part in parts):
            sent.clear()
        if row["handoff"]:
            report["转人工"] += 1
            report["转人工按主题（含静默）"][row["topic"]] += 1
        if row["reply"] is not None:
            report["拟发送答复（含转人工）"] += 1
            key = compact(row["reply"])
            stamp = row["timestamp"]
            if key in sent and stamp - sent[key] < 7_200_000:
                repeats = report["2小时内再次拟发送相同话术（含10分钟内）"]
                repeats["转人工确认" if row["handoff"] else "普通答复"] += 1
                if stamp - sent[key] < 600_000:
                    signals["10分钟内再次拟发送相同话术"] += 1
            sent[key] = stamp
        elif row["handoff"]:
            report["静默转人工"] += 1
            report["静默转人工按主题"][row["topic"]] += 1
        elif row["repeat"]:
            report["重复被拦"] += 1
            if _FAILURE_OR_CHASE.search(compact("".join(parts))):
                signals["重复被拦且含失败或催办"] += 1
        elif row["outcome"] == "paused":
            report["暂停"] += 1
        elif row["outcome"] == "handled":
            report["确认或致谢静默"] += 1
        else:
            report["未答待人工"] += 1
            report["未答待人工按主题"][row["topic"]] += 1


def audit(client, config, start, end):
    base = "https://api.crisp.chat/v1/website/" + config["crisp"]["website"]
    rules = config.get("autoreply") or {}
    delay = float((config.get("conversation") or {}).get("mergeDelaySeconds", 2))
    if not math.isfinite(delay) or delay < 0:
        raise ValueError("合并等待秒数须为非负有限数值")
    batches = {
        "统计口径": "按历史消息时间模拟秒级合并，忽略占位文字，保留可识别的人工介入时间，附件只用于判断上下文。"
                    "假设关闭 AI，不核验套餐，不模拟网络或投递延迟。复核线索不代表线上回复质量。",
        "合并等待秒数": delay,
        "客户文字批次": 0, "合并批次": 0, "拟发送答复（含转人工）": 0, "转人工": 0, "静默转人工": 0,
        "暂停": 0, "重复被拦": 0, "确认或致谢静默": 0, "未答待人工": 0,
        "转人工按主题（含静默）": Counter(), "静默转人工按主题": Counter(), "未答待人工按主题": Counter(),
        "2小时内再次拟发送相同话术（含10分钟内）": {"普通答复": 0, "转人工确认": 0},
        "待人工复核线索（非错误数）": {
            "10分钟内再次拟发送相同话术": 0,
            "重复被拦且含失败或催办": 0,
        },
    }
    counts, topics, context_counts = Counter(), Counter(), Counter({"可分析客户文字": 0})
    signals = Counter()
    start_ms, end_ms = round(start.timestamp() * 1000), round(end.timestamp() * 1000)
    # List first so incoming updates have less time to move sessions between pages.
    sessions = list(conversations(client, base, start))
    counts["遍历会话"] = len(sessions)
    for session_id in sessions:
        url = f"{base}/conversation/{session_id}/messages"
        history = list(messages(client, url, start_ms, end_ms, counts))
        review_session(history, rules, counts, topics, context_counts, signals)
        review_batches(history, rules, batches)
    return {
        "开始时间": start.astimezone(BEIJING).isoformat(),
        "截止时间（不含）": end.astimezone(BEIJING).isoformat(),
        "统计": dict(counts),
        "回放范围": "逐条模拟规则和会话记忆，另按消息时间估算实时合并效果。两者均不模拟 AI 回答、账户核验或实际投递。",
        "历史答复待复核线索（非错答数）": dict(signals),
        "按时间顺序模拟（不核验套餐）": dict(context_counts),
        "按会话合并回放": batches,
        "单条客户文字匹配结果": dict(topics.most_common()),
    }


def main():
    start, end = review_window()
    config = yaml.safe_load(Path("config.yml").read_text(encoding="utf-8"))
    with requests.Session() as client:
        client.auth = (config["crisp"]["id"], config["crisp"]["key"])
        client.headers["X-Crisp-Tier"] = "plugin"
        retries = Retry(total=3, backoff_factor=1, status_forcelist=(500, 502, 503, 504))
        client.mount("https://", HTTPAdapter(max_retries=retries))
        try:
            report = audit(client, config, start, end)
        except (requests.RequestException, RuntimeError, KeyError, ValueError, TypeError) as error:
            # Do not print exceptions that may contain conversation URLs or message data.
            reason = str(error) if type(error) is RuntimeError else type(error).__name__
            print(f"遍历未完成（{reason}），未生成统计。", file=sys.stderr)
            return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
