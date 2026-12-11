import json
import random
import re
from html import escape

import requests


def pick_apple_account(page):
    # The share page embeds its records in ad='[...]' before rendering the cards.
    match = re.search(r"\bad\s*=\s*'\s*(?=\[)", page)
    if not match:
        raise ValueError("未找到苹果账号列表")
    records, _ = json.JSONDecoder().raw_decode(page, match.end())

    candidates = []
    for record in records:
        # The page maps 0/1/2/3 to 正在检测/状态正常/状态异常/等待检测.
        if not isinstance(record, dict) or str(record.get("status")) != "1":
            continue
        username = record.get("username")
        password = record.get("password")
        if not all(isinstance(value, str) and value.strip() for value in (username, password)):
            continue
        candidates.append((username.strip(), password))
    return random.choice(candidates) if candidates else None


def apple_account_notice(share_url):
    """Build the private Telegram note without logging the share URL or credentials."""
    try:
        response = requests.get(share_url, timeout=(5, 8))
        response.raise_for_status()
        account = pick_apple_account(response.text)
    except (requests.RequestException, ValueError):
        return "🍎 苹果账号分享页读取失败，请客服打开链接核实。"
    if not account:
        return "🍎 暂无状态正常且信息完整的苹果账号，请客服稍后核实。"

    username, password = account
    return (
        "🍎 <b>苹果账号（仅客服可见，状态正常）</b>\n"
        f"账号：<code>{escape(username)}</code>\n"
        f"密码：<code>{escape(password)}</code>"
    )
