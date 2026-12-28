"""Read-only Crisp review. No bot imports, attachments, chat exports or AI calls."""

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from support import (
    BOT_NICKNAME, IMAGE_CONTEXT_SECONDS, MANUAL_PAUSE_SECONDS, REPEAT_SECONDS,
    context_topic, operator_topic, route,
)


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
    while True:
        # Filter on last update, including older conversations that resumed in the window.
        batch, more = read_page(
            client, f"{base}/conversations/{page}", per_page=50, filter_inbox_id="all",
            order_date_updated=1, filter_date_start=start.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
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
            key = (timestamp, item["fingerprint"])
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


def review_session(items, rules, counts, topics, context_counts):
    """Compare standalone matching with a time-ordered simulation, one session at a time."""
    previous, sent, image_until, manual_until = None, 0, 0, 0
    staff_topic = None
    text_count = missed = 0
    for item in sorted(items, key=lambda message: message["timestamp"]):
        counts["记录"] += 1
        stamp = item["timestamp"]
        if item["from"] == "operator":
            if item["type"] == "text":
                counts["客服文字（含机器人）"] += 1
            if (item["type"] in {"text", "file", "animation", "audio"}
                    and (item.get("user") or {}).get("nickname") != BOT_NICKNAME):
                manual_until = stamp + MANUAL_PAUSE_SECONDS * 1000
                staff_topic = operator_topic(item.get("content"))
                previous = None
                image_until = 0
            continue
        if item["from"] != "user":
            continue
        content = item.get("content")
        if item["type"] == "file" and isinstance(content, dict) and str(content.get("type")).startswith("image/"):
            image_until = stamp + IMAGE_CONTEXT_SECONDS * 1000
        if item["type"] != "text" or not isinstance(content, str):
            continue
        baseline = route(content, rules)
        counts["客户文字"] += 1
        topics[baseline.topic] += 1
        counts["规则命中"] += int(baseline.content is not None)
        unmatched = baseline.topic == "未匹配"
        missed += int(unmatched)
        if not text_count:
            counts["含客户文字的会话"] += 1
            context_counts["首条客户文字命中"] += int(baseline.content is not None)
            context_counts["未匹配首问"] += int(unmatched)
        text_count += 1
        if stamp < manual_until:
            context_counts["人工暂停期内的文字"] += 1
            context_counts["暂停期内未匹配"] += int(unmatched)
            continue
        topic = context_topic(stamp / 1000, previous, sent / 1000, manual_until / 1000, staff_topic)
        decision = route(content, rules, topic, stamp < image_until)
        if unmatched:
            if decision.content is not None:
                context_counts["上文补足未匹配"] += 1
            else:
                context_counts["暂停期外仍未匹配"] += 1
        if decision.silent:
            context_counts["资料补充静默" if decision.topic in {"资料补充", "敏感资料"} else "确认或致谢"] += 1
            continue
        if decision.topic != baseline.topic:
            context_counts["上文改变分类"] += 1
            if baseline.content is None and decision.content is not None:
                context_counts["其中单句未命中"] += 1
        if baseline.check_renewal and not decision.check_renewal:
            context_counts["上文避免续费检查"] += 1
        if decision.handoff:
            manual_until = stamp + MANUAL_PAUSE_SECONDS * 1000
            previous = None
            staff_topic = None
            image_until = 0
        elif isinstance(decision.content, str):
            if previous == decision.topic and stamp - sent < REPEAT_SECONDS * 1000:
                context_counts["同类回复限频"] += 1
                continue
            previous, sent = decision.topic, stamp
    if text_count:
        context_counts["单句未匹配"] += missed
        context_counts["含未匹配文字的会话"] += int(missed > 0)
        context_counts["客户文字全部未匹配的会话"] += int(missed == text_count)


def audit(client, config, start, end):
    base = "https://api.crisp.chat/v1/website/" + config["crisp"]["website"]
    rules = config.get("autoreply") or {}
    counts, topics, context_counts = Counter(), Counter(), Counter()
    start_ms, end_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
    # List first so incoming updates have less time to move sessions between pages.
    sessions = list(conversations(client, base, start))
    counts["遍历会话"] = len(sessions)
    for session_id in sessions:
        url = f"{base}/conversation/{session_id}/messages"
        review_session(messages(client, url, start_ms, end_ms, counts), rules, counts, topics, context_counts)
    return {
        "开始时间": start.astimezone().isoformat(),
        "截止时间（不含）": end.astimezone().isoformat(),
        "统计": dict(counts),
        "按时间顺序模拟（不核验套餐）": dict(context_counts),
        "单条客户文字匹配结果": dict(topics.most_common()),
    }


def main():
    parser = argparse.ArgumentParser(description="只读统计 Crisp 近期会话及本地规则覆盖情况")
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    if args.days <= 0:
        parser.error("--days 必须为正整数")
    config = yaml.safe_load(Path("config.yml").read_text(encoding="utf-8"))
    end = datetime.now(timezone.utc).replace(microsecond=0)
    start = end - timedelta(days=args.days)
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
