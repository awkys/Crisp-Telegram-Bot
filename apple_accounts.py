import json
import random
import re
from html import escape
from unicodedata import normalize

import requests


# Older configurations also mapped generic login and order terms to the share page.
GENERIC_KEYWORDS = set(
    "锁定|登不|id|被锁|中国区|禁用|失效|登陆|备用|异常|登不上|登陆不上|未知错误|验证失败".split("|")
)
APPLE_CONTEXT = re.compile(r"苹果|美区|海外账号|apple\s*id|app\s*store|小火箭|shadowrocket", re.I)
APPLE_ACCOUNT_REFERENCE = re.compile(
    r"(?:apple|苹果)\s*(?:id|账号|账户)"
    r"|商店\s*id"
    r"|app\s*store\s*(?:的\s*)?(?:(?:美国区?|美区|外区|非国区|海外)\s*(?:的\s*)?)?(?:id|账号|账户)"
)
ACCOUNT_FOLLOW_UP = re.compile(
    r"(?:(?:这|那)?(?:[一二两三四五六七八九十几\d]+个|些))?"
    r"(?:共享)?(?:账号|号)都(?:这样|用不了|不能用|不行)了*"
    r"|(?:还有|有没有)(?:别的|其他|其它)(?:账号|号)[吗么]?"
)
SHARE_PAYLOAD = re.compile(
    r"""<script\b(?=[^>]*\s+id\s*=\s*["']payload["'])"""
    r"""(?=[^>]*\s+type\s*=\s*["']application/json["'])[^>]*>(.*?)</script\s*>""",
    re.IGNORECASE | re.DOTALL,
)


def matches_apple_request(content, keywords):
    text = normalize("NFKC", content).casefold().replace("帐号", "账号").replace("帳號", "账号").strip()
    standalone = re.sub(r"^(?:你好|您好)[\s,.!?。]*", "", text).rstrip(" \t\n,.!?。…")
    if APPLE_ACCOUNT_REFERENCE.search(text) or ACCOUNT_FOLLOW_UP.fullmatch(standalone):
        return True

    terms = {
        term.replace("帐号", "账号").replace("帳號", "账号")
        for term in normalize("NFKC", keywords).casefold().split("|")
    }
    if standalone not in {"未知错误", "验证失败"} and not APPLE_CONTEXT.search(text):
        terms -= GENERIC_KEYWORDS
    return any(term and term in text for term in terms)


def pick_apple_account(page):
    payload = SHARE_PAYLOAD.search(page)
    if payload:
        records = json.loads(payload.group(1))
    else:
        # Older share pages embed the records in an ad='[...]' assignment.
        match = re.search(r"\bad\s*=\s*'\s*(?=\[)", page)
        if not match:
            raise ValueError("未找到苹果账号列表")
        records, _ = json.JSONDecoder().raw_decode(page, match.end())
    if not isinstance(records, list):
        raise ValueError("苹果账号列表格式错误")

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


def build_apple_reply(rule):
    """Use one draw for both the plain-text Crisp reply and its Telegram preview."""
    try:
        response = requests.get(rule["appleShareUrl"], timeout=(5, 8))
        response.raise_for_status()
        account = pick_apple_account(response.text)
    except (requests.RequestException, ValueError):
        reason = "苹果账号分享页读取失败"
    else:
        if account:
            username, password = account
            # Existing installations may still have the old link-based wording.
            intro = rule["message"].strip().replace(
                "登录以下网站的苹果账号", "请仅在 App Store 登录以下苹果账号"
            )
            reply = f"{intro}\n\n账号：{username}\n密码：{password}"
            preview = (
                f"{escape(intro)}\n\n账号：<code>{escape(username)}</code>\n"
                f"密码：<code>{escape(password)}</code>"
            )
            return reply, preview
        reason = "暂无状态正常且信息完整的苹果账号"

    reply = "你好，暂时无法获取可用的苹果账号，请稍后再试。"
    return reply, f"{reply}\n\n🍎 {reason}，请客服核实。"
