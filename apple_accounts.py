"""Local guidance only. The purchase site's iOS tutorial manages Apple accounts."""

import re


UPDATE_NOTICE = "教程里的苹果账号每30分钟自动更新一次。"
TUTORIAL_STEPS = (
    "套餐付费后，请用购买时的邮箱登录原网站，打开「使用教程」里的 iOS 教程，"
    "刷新教程页面即可查看最新苹果账号。"
)
STORE_SAFETY = "请仅在 App Store 登录，下载完成后退出，不要登录系统设置或 iCloud。"
APPLE_REPLY = f"您好，{TUTORIAL_STEPS}\n{UPDATE_NOTICE}已付费无需重复购买。\n{STORE_SAFETY}"

# Matches the normalized customer text from support.compact, independently of
# legacy server configuration. Avoid treating an order ID as an Apple ID.
ACCOUNT_REFERENCE = re.compile(
    r"(?:apple|苹果|美区|非国区|外区|海外|国外|苹果商店|appstore|应用商店|商店)的?(?:id|账[号户])"
    r"|appstore的?(?:美国|美区|非国区|外区|海外)的?(?:id|账[号户])"
    r"|(?:共享|下载用的|下载用|小火箭)(?:苹果)?(?:id|账号)"
    r"|(?:苹果|apple|appstore|美区|小火箭).{0,8}(?:共享号|备用号|账号密码|外服id)"
    r"|(?:无法登录|登录不了|登不上|登录不上|验证失败|未知错误)appstore"
    r"|appstore.{0,10}(?:无法登录|登录不了|登不上|登录不上|验证失败|未知错误|被锁|禁用)"
)
ACCOUNT_FOLLOW_UP = re.compile(
    r"(?:(?:这|那)?(?:[一二两三四五六七八九十几\d]+个|些))?"
    r"(?:共享)?(?:账号|号)都(?:这样|用不了|不能用|不行)了*"
    r"|(?:还有|有没有)(?:别的|其他|其它)(?:账号|号)[吗么]?"
)


def matches_apple_request(text):
    standalone = re.sub(r"^(?:你好|您好)[,.!?。]*", "", text).rstrip(",.!?。…")
    return bool(ACCOUNT_REFERENCE.search(text) or ACCOUNT_FOLLOW_UP.fullmatch(standalone))
