"""Pure selection and cooldown for one customer turn, shared by live delivery and review."""

import re
from dataclasses import dataclass, replace
from hashlib import blake2s
from typing import Optional

from apple_accounts import APPLE_REPLY, STORE_SAFETY, TUTORIAL_STEPS, UPDATE_NOTICE
from dialogue import DOWNLOAD_LOGIN_CHECK, SHARED_ACCESS, decide_turn, is_device_detail, is_resolved, quoted_reply, remember_turn
from handoff_followup import SITE_ACCOUNTS, SITE_NUDGE
from navigation import EntryReply, EntryRequest, entry_request
from network_followup import NETWORK_CLARIFICATIONS, UPDATE_CHECK
from support import (
    APPLE_TOPICS, CONTEXT_SECONDS, IMAGE_CONTEXT_SECONDS, LOGIN_NOTICE_SECONDS, NETWORK_TOPICS, REPEAT_SECONDS,
    STAFF_FOLLOW_UP_SECONDS, STORE_LOGIN_REPLY, STORE_REVIEW, Reply, compact, detail_only, later_login_warning,
    network_test_clarification, private_reply,
)

EMAIL_PATTERN = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
MULTI_MISS_REPLY = Reply("连续未解决", "已收到您前面的消息，工作人员会结合上文跟进，您不用重复发送。", handoff=True)
_UPDATE_APP = Reply("苹果账号", "更新应用时，如果提示验证之前下载时的账号，请先取消，不要反复尝试。"
                    f"{TUTORIAL_STEPS}{UPDATE_NOTICE}{STORE_SAFETY}请只说明更新时的提示文字。")
_UPDATE_AGAIN = Reply("苹果账号", "请先看 App Store 要求验证的是不是当初下载时的账号。"
                      "如果是原账号，换一个账号可能仍无法更新，先不要卸载应用。"
                      f"若只是查看新的下载账号，{TUTORIAL_STEPS}{UPDATE_NOTICE}{STORE_SAFETY}")
_ACCOUNT_STEP = Reply("苹果账号", "您是找不到 iOS 教程，还是刷新后看不到账号，或是 App Store 登录失败？"
                      f"付费后请在原网站的「使用教程」里刷新 iOS 教程。{UPDATE_NOTICE}"
                      "只需说明卡在哪一步，请勿发送账号或密码。")
_ACCOUNT_REFRESH = Reply("苹果账号", f"{UPDATE_NOTICE}上次看到的账号可能已更换。"
                         "已付费请登录原网站，在「使用教程」里重新打开并刷新 iOS 教程，无需重复购买。"
                         f"{STORE_SAFETY}若仍无法使用，请只说明错误提示，不要发送账号或密码。")
_NETWORK_STEP = Reply("网络信息补充", "请看客户端当前显示的是没有节点、全部超时，还是显示已连接却无法访问？"
                      "已提供的设备和网络信息不用重发。")
_DEVICE_STEP = Reply("设备对比", "这台设备连接时有什么报错？如果还有其他设备，请告诉我在同一网络、"
                     "同一节点下是否也连不上。已经对比过的话，直接说结果即可。")
_CLIENT_STATUS = Reply("网络信息补充", "请打开客户端，告诉我点连接后显示的错误文字。"
                       "如果看不出原因，也可以发只保留连接状态的截图，遮住账号、订阅链接和二维码。")


def skip_model(content):
    if len(content) > 2000:
        return "消息较长，已跳过模型"
    if (len(content) > 100 and re.search(r"\b(?:your team|your business|your company)\b", content, re.I)
            and re.search(r"\bfree\s*[,!:–-]?\s*\$0\b|\b(?:book|schedule) a demo\b", content, re.I)):
        return "疑似推广信息，已跳过模型"
    if re.fullmatch(r"(?:麻烦|请|能否|可以)?帮我看(?:一下|看)(?:吗)?[。!?]*", compact(content)):
        return "需要查看实际账户或页面，已跳过模型"
    if re.fullmatch(r"(?:(?:也|还是|仍然|依然|都)?(?:不行|没用|不可以)|\d{1,3})[啊呀。!?,…]*", compact(content)):
        return "缺少排查上文，已跳过模型"
    if re.fullmatch(r"[a-zA-Z0-9_-]{1,3}|[a-zA-Z0-9_-]{16,}", content.strip()):
        return "缺少问题描述，已跳过模型"
    if (EMAIL_PATTERN.search(content) or re.search(
            r"@|://|密码|口令|重置链接|验证码|订阅链接|密钥|授权码|\d{4,}|(?:token|password|passcode|otp)\b",
            compact(content))):
        return "可能含私密信息，已跳过模型"
    return None


def _signature(decision):
    # The same portal with an extra App tip is still a duplicate delivery.
    if isinstance(decision, EntryReply) and decision.sent and decision.topic in {"网站主站", "网站备用入口"}:
        return blake2s(decision.sent[-1].encode(), digest_size=16).digest()
    return blake2s(compact(decision.content).encode(), digest_size=16).digest()


_UPDATE_SIGNATURE = _signature(_UPDATE_APP)
_ACCOUNT_SIGNATURE = _signature(Reply("苹果账号", APPLE_REPLY))
_CLARIFICATIONS = {_signature(prompt) for prompt in
                   (_ACCOUNT_STEP, _ACCOUNT_REFRESH, _UPDATE_AGAIN, _NETWORK_STEP, _DEVICE_STEP,
                    _CLIENT_STATUS, *NETWORK_CLARIFICATIONS)}


def is_repeat(session, decision, now):
    if decision.handoff or not decision.content or not session.get("lastAutoReply"):
        return False
    history = session.get("recentReplies")
    if not history:
        topic, sent = session["lastAutoReply"]
        return topic == decision.topic and 0 <= now - sent < REPEAT_SECONDS
    key = _signature(decision)
    sent = history.get(key)
    if sent is None:
        return False
    # Don't keep asking the same clarification while still waiting for it.
    # A different answer, new topic or resolution ends this longer cooldown.
    waiting = (session["lastAutoReply"] == (decision.topic, sent)
               and (decision.topic == "确认网站" or key in _CLARIFICATIONS))
    return 0 <= now - sent < (CONTEXT_SECONDS if waiting else REPEAT_SECONDS)


def record_reply(session, decision, now):
    if decision.topic not in {"问候", "在线咨询", "登录提醒", "商店退出", "登录位置确认", "进度核实"}:
        session.pop("loginNotice", None)
    # Automated guidance is not a staff response. Only staff intervention, a
    # different handoff or a resolved case ends a pending request for a human.
    history = session.get("recentReplies", {}) if session.get("lastAutoReply") else {}
    # Only these fixed tutorial responses are useful across an account rotation.
    recent = {key: sent for key, sent in history.items()
              if 0 <= now - sent < (STAFF_FOLLOW_UP_SECONDS if key in (_UPDATE_SIGNATURE, _ACCOUNT_SIGNATURE)
                                    else CONTEXT_SECONDS)}
    key = _signature(decision)
    # Reassigning an existing key would keep its old eviction position.
    recent.pop(key, None)
    recent[key] = now
    session["recentReplies"] = dict(list(recent.items())[-8:])
    session["lastAutoReply"] = (decision.topic, now)


_PRIVATE_TOPICS = APPLE_TOPICS | {
    "敏感资料", "登录提醒", "商店验证提示", "商店退出", "商店验证", "账号入口核实",
    "误登系统账号", "个人苹果账号", "商店复查", "登录安全核实", "登录位置核实", "登录安全复查",
    "登录位置确认", "系统验证确认", "登录复查", "账号购买核对", "多账号确认",
}


def private_account(question, decision):
    return decision.topic in _PRIVATE_TOPICS or bool(
        re.search(r"(?:苹果|共享|美区|外区|下载|商店|apple)(?:账[号户]|id)|appstore", compact(question))
    )


def contains_secret(parts):
    # Check the full burst and individual boundaries. In "email / password /
    # help" the password is not the final field of the combined message.
    def sensitive(raw):
        detail = detail_only(compact(raw), None, raw)
        return detail and detail.topic == "敏感资料"

    return sensitive("\n".join(parts)) or any(
        sensitive(left + "\n" + right) for left, right in zip(parts, parts[1:])
    )


def urgent_request(decision):
    return decision.topic in {"人工", "误登系统账号"} or decision.topic == "敏感资料" and decision.handoff


_SOCIAL = {"问候", "在线咨询", "确认或致谢", "确认或补充"}
_SUPPLEMENT = {"已购买", "资料补充", "网络信息补充", "问题澄清"}
_NEXT_STEP = {"购买后查看", "开通前查看", "商店登录", "账号更新时间", "导入未跳转",
              "安装后导入", "导入后连接", "教程位置", "导入步骤", "排查结果确认",
              "定位下载", "电脑启动", "连接加载", "启动排查", "线路范围", "网页访问排查", "热点导入",
              "购买入口", "商店加载", "导入保存", "配置授权", "苹果下载条件", "版本核对",
              "下载方式核对", "导入状态核对", "线路列表", "应用下载"}
_CORRECTION = re.compile(r"^(?:不对[,!。]?|不是[,!。]?|我说的是|我指的是|我问的是|说错了|另外|还有个问题)")
# A rephrasing in a single burst is still the first question. Require evidence
# of an attempted remedy or a real prior turn for these specific follow-ups.
_REASK = {
    "密码链接核实": {"密码链接排查"}, "密码邮件核实": {"网站密码"}, "开票核实": {"订单凭证"},
    "商店复查": {"商店登录", "商店加载"}, "启动复查": {"启动排查", "安装后打不开", "电脑启动"},
    "网络复查": {"连接故障", "速度与选线", "卡", "网络中断", "线路范围", "网页访问排查"},
    "导入复查": {"导入状态核对", "导入失败"},
}
_RETRY_EVIDENCE = re.compile(
    r"换了|试过|试了|怎么(?:弄|试|操作|换节点)都|尝试|重启|重装|切换|换到|换成|刷新了|更新了|"
    r"重复|重新|再问|最新|锁定|被锁|禁用|到底|验证失败|未知错误|重置密码|登录失败|密码错误"
)


def _without_preview_failure(step, best, questions, part, session, rules, now):
    """A second description may depend on an answer that hasn't been sent yet."""
    if not (step.handoff and best and not best.handoff):
        return step
    short = compact(part)
    if (step.topic == "用量核实" and best.topic == "续费后流量"
            and not re.search(r"流量|重置日|额度", short)
            and decide_turn(part, session, rules, now).topic != step.topic):
        # Confirming a recent purchase in the initial burst isn't a failed
        # quota check. An actual missed reset or charge dispute still wins.
        return best
    if (step.topic == "网络复查" and best.topic == "迁移后导入"
            and re.fullmatch(r"(?:还|还是|仍然|依然|也|又|一直)?(?:不稳定|不能用|用不了|不行|连接?不上|无法连接)了?[啊呀。!]*", short)
            and not decide_turn(part, session, rules, now).handoff):
        # The move and its symptoms can arrive in the same burst. The customer
        # hasn't seen our import instructions yet. Keep real failed attempts.
        merged = decide_turn("\n".join([*questions, part]), session, rules, now)
        if merged.topic == "迁移后导入" and not merged.handoff:
            return merged
    if (step.topic == "登录安全复查" and best.topic == "登录提醒"
            and re.fullmatch(r"(?:我|我的|现在|登录|这个|那个|苹果|apple|共享|appstore|商店|id|账[号户]|"
                             r"之后|后|了|还是|一直|仍然|依然|就是|,){0,10}"
                             r"(?:退出不了|退出失败|无法退出|退不出来?|登出不了)了?(?:[,。]?怎么办)?[啊呀。!?]*", short)
            and not decide_turn(part, session, rules, now).handoff):
        # A second description in one burst is not a failed security remedy.
        # Explicit device removal, verification failures and alerts stay urgent.
        return best
    if (step.topic in {"仍未解决", "登录复查"}
            and best.topic in NETWORK_TOPICS | APPLE_TOPICS | {"登录排查", "网站登录", "登录异常"}
            and re.fullmatch(r"(?:还是|依然|仍然|依旧|仍)?(?:不行|没用|不可以|登不上|登录不上|登录不了|连接?不上|无法连接)[啊呀呢。!]*", short)):
        # Check the whole burst for real attempts, including a separate middle
        # message. The preview alone is not evidence that advice was given.
        evidence = compact("".join(questions))
        if (_RETRY_EVIDENCE.search(evidence)
                or re.search(r"换|更新|刷新|操作|照做|按照|你发的|试完|试用|用过|点过|导入(?:了|过|完)", evidence)
                or sum(not is_device_detail(q) for q in questions) > 1
                or decide_turn(part, session, rules, now).handoff):
            return step
        actual = decide_turn("\n".join([*questions, part]), session, rules, now)
        return actual if actual.content and not actual.handoff else step
    if (step.topic == "网络复查" and best.topic == "网络对照结果"
            and re.fullmatch(r"(?:所有|全部)?(?:节点|线路)?(?:都|全部|全都)(?:显示|是)?(?:超时|timeout)了?[。!]*", short)
            and not re.search(r"换|切|试|测过|重启|热点|流量|wi-?fi|两边|两种网络", compact("".join(questions)))
            and not decide_turn(part, session, rules, now).handoff):
        # “timeout / 都超时” can describe the same list of nodes. No
        # comparison of Wi-Fi and mobile data was requested during preview.
        return best
    if best.topic not in _REASK.get(step.topic, ()):
        return step
    evidence = short.replace("重置密码", "") if step.topic in {"密码邮件核实", "密码链接核实"} else short
    if _RETRY_EVIDENCE.search(evidence):
        return step
    if step.topic == "网络复查" and not re.match(
        r"(?:现在|目前|我这边|节点|网络|网速|线路|客户端|,){0,3}(?:还是|一样|依然|仍然|依旧|仍旧)"
        r"|(?:用[哪那]个|所有|全部)(?:节点|线路)都", short
    ):
        return step
    actual = decide_turn(part, session, rules, now)
    if actual.handoff:
        return step
    if step.topic == "密码邮件核实":
        merged = decide_turn("\n".join([*questions, part]), session, rules, now)
        return merged if merged.topic == "网站密码" else step
    if step.topic in {"密码链接核实", "开票核实"}:
        return actual if actual.topic == best.topic else step
    if step.topic == "导入复查" and best.topic == "导入失败" and re.fullmatch(
        r"(?:还是|依旧|仍然|依然|仍)(?:报错|出错|提示错误)了?[啊呀呢。!]*", short
    ):
        return best
    if step.topic == "导入复查" and actual.topic != "导入状态核对":
        return step
    return best


@dataclass(frozen=True)
class BatchPlan:
    decision: Reply
    start: int = 0
    entry: Optional[EntryRequest] = None

    def content(self, parts):
        return "\n".join(part for part in parts[self.start:] if not quoted_reply(part))

    def apply_boundary(self, session, parts, now):
        # Commit only once, after checking for manual intervention and retries.
        if self.decision.topic == "未匹配":
            session.pop("staffPortal", None)
        if self.start:
            remember_turn(session, parts[self.start - 1], Reply("确认或致谢", None, silent=True), now)


def plan_turn(parts, session, rules, now):
    """Return a single decision. A virtual turn can clarify a fragment, never trigger delivery."""
    return plan_batch(parts, session, rules, now).decision


def _login_followup(session, decision, content, now):
    """A second alert still needs attention even if we already sent the warning."""
    topic, sent = session.get("loginNotice", (None, 0))
    if not topic or not 0 <= now - sent < LOGIN_NOTICE_SECONDS:
        return None
    if decision.handoff and decision.topic == topic == "登录安全复查":
        return Reply(topic, None, silent=True, handoff=True)
    if decision.handoff or decision.topic in {"敏感资料", "资料补充"}:
        return None
    text = compact(content)
    if topic in {"登录安全复查", "登录位置核实"} and decision.topic in {"登录提醒", "商店退出", "未匹配", "登录位置确认"}:
        warning = later_login_warning(text)
        if warning and warning.handoff:
            if warning.topic == topic:
                return Reply(topic, None, silent=True, handoff=True)
            return warning
    if (topic == "商店复查" and decision.topic == "商店登录"
            and re.search(r"(?:海外|共享|苹果|apple|商店).{0,10}(?:登录不了|登不上|无法登录)", text)):
        return Reply("商店登录", "先不要反复尝试或改密码。请只说明 App Store 的提示是账号锁定、验证失败，还是要求验证码。"
                     "已提供过的提示不用重复发送。不要在系统设置里登录，也不要发送验证码。")
    if (topic == "登录复查" and now - sent < STAFF_FOLLOW_UP_SECONDS
            and sent <= session.get("lastImageAt", -1) <= now and re.fullmatch(r"[?]{1,4}", text)):
        return Reply(topic, None, silent=True, handoff=True)
    if re.fullmatch(r"(?:请问|麻烦|可以)?(?:能不能|能否|可以)?(?:帮我)?(?:解决|处理)一下(?:吗|了)?[。!?]*", text):
        return Reply("进度核实", "我会提醒工作人员继续核实之前的登录问题。已提供过的信息不用重发，请勿发送密码或验证码。", handoff=True)
    return None


def _same_question(session, topic, text, now):
    """Narrow follow-ups to the same explicitly named problem, without restoring old dialogue."""
    if topic == "登录提醒":
        warning = later_login_warning(text)
        if warning and warning.handoff:
            return warning
    if topic == "登录排查":
        if (0 <= now - session.get("lastImageAt", float("-inf")) < IMAGE_CONTEXT_SECONDS
                and re.search(r"账[号户].{0,6}(?:登录?不上|登录?不了|被锁|锁定)", text)
                and not re.search(r"如果|假如|要是|并非|不是|没有试", text)):
            return Reply("登录复查", "先不用再换账号或重发截图。我会请工作人员结合前面的报错核实登录问题。"
                         "请勿发送密码或验证码。", handoff=True)
        if re.fullmatch(r"(?:这|这些|几个|两个|所有)?账[户号]都(?:不行|登不上|登录不了)[啊呀了!。]*", text):
            return Reply("登录排查", "几个账号出现的是同一种报错吗？请只告诉我出错的页面和提示文字，"
                         "例如账号锁定或验证失败。不要发账号或密码。")
    if topic == "订单凭证" and re.fullmatch(r"(?:请问|我的|这个|订单|怎么|能否|可以|申请|要|想){0,7}开(?:发)?票[吗呢。!?]*", text):
        return Reply("开票核实", "我会请工作人员核实这笔订单能否开票。请只说明下单的网站，"
                     "已发过的资料无需重发，请勿发送身份证件或银行卡信息。", handoff=True)
    if topic == "校园网络" and "订阅" in text and re.search(r"解析不|无法解析|域名失效", text):
        return Reply("导入状态核对", "请先在手机热点下，从原网站教程重新导入当前订阅，旧地址不用再试。"
                     "如果新订阅在热点下仍提示域名解析失败，请只发打码后的报错，不要发送订阅地址。")
    return None


def _later_reask(session, decision, content, now):
    """After the short cooldown, advance a recently delivered instruction once."""
    if not decision.content or decision.handoff or not session.get("lastAutoReply"):
        return None
    text = compact(content)
    previous, last_at = session["lastAutoReply"]
    if (decision.topic in {"问候", "在线咨询"} and previous in NETWORK_TOPICS
            and CONTEXT_SECONDS <= now - last_at < STAFF_FOLLOW_UP_SECONDS and re.fullmatch(r"[你您]好[!。?]*", text)):
        return Reply("问候", "您好，是刚才的连接问题还没解决，还是有新的问题？已经提供过的设备信息不用重发。")
    if (previous == decision.topic == "账号切换" and CONTEXT_SECONDS <= now - last_at < 2 * STAFF_FOLLOW_UP_SECONDS
            and re.fullmatch(r"还?有(?:没有)?(?:其[他它]|别的)账[户号](?:能|可以)?登录?吗[?。!]*", text)):
        return Reply("账号切换", "请问是网站登录失败，还是 App Store 下载时需要换账号？"
                     f"如果是下载账号，{TUTORIAL_STEPS}{UPDATE_NOTICE}{STORE_SAFETY}")
    if previous == decision.topic and CONTEXT_SECONDS <= now - last_at < STAFF_FOLLOW_UP_SECONDS:
        follow = _same_question(session, previous, text, now)
        if follow:
            return follow
        # Never extend general dialogue memory past ten minutes. A repeated
        # failure affecting all shared accounts is actionable on its own.
        if (previous == "商店登录" and re.search(r"共享账[号户].{0,6}(?:全|都).{0,5}(?:被锁|锁定|登录不了|登不上)", text)
                and not re.search(r"假如|如果|万一|要是|不是|还没试|没试过|已解决|能用了", text)):
            return STORE_REVIEW
        if previous == "连接故障" and re.fullmatch(r"(?:根本|一直|完全|还是)(?:用不了|无法使用)[啊呀了。!]*", text):
            return Reply("网络信息补充", "请告诉我当前客户端显示的是没有节点、全部超时，还是已连接但网页打不开？"
                         "发截图时请遮挡账号、订阅链接和二维码。")
    sent = session.get("recentReplies", {}).get(_signature(decision))
    if decision.topic in {"问候", "在线咨询"}:
        state = session.get("dialogue")
        waiting = _recent_receipt(session, now) == "人工"
        if (state and state.step in {"安装后打不开", "启动排查", "电脑启动"} and 0 <= now - state.at < CONTEXT_SECONDS
                and (sent is not None and REPEAT_SECONDS <= now - sent < CONTEXT_SECONDS
                     or waiting)):
            return Reply("启动排查", "还卡在打开软件这一步吗？请告诉我是点击没反应、闪退还是出现了报错。")
    if sent is None or not REPEAT_SECONDS <= now - sent < CONTEXT_SECONDS:
        return None
    if decision.topic == "连接故障":
        if re.search(r"超时|timeout", text):
            return Reply("网络对照结果", "请看同一节点在 Wi-Fi 和手机热点下的测试结果，是两边都超时，还是只在一个网络下超时？"
                         "已试过的步骤不用重复做。")
        if re.search(r"没(?:有)?网|无法上网|断网", text):
            return Reply("网页访问排查", "关闭客户端后原网络能恢复吗？开启后是所有网页都打不开，还是只有部分应用无法使用？")
        if re.search(r"(?:手机|电脑|平板|iphone|ipad|安卓|windows|mac)(?:上|端)?"
                     r"(?:也(?:是)?|却)?(?:连接?不上|无法连接)", text):
            return _DEVICE_STEP
        return _NETWORK_STEP
    if decision.topic == "导入失败":
        if re.search(r"ssl|tls|证书", text):
            return Reply("导入状态核对", "请检查系统日期和时间是否正确，不要关闭证书校验。"
                         "请告诉我换用手机热点后是否仍有同一证书错误，勿发送订阅地址。")
        return Reply("导入状态核对", "导入时是没有跳转到客户端，还是订阅已出现但更新失败？"
                     "若两种网络都试过，请直接告诉我报错文字，勿发送订阅地址或二维码。")
    if decision.topic == "更新订阅":
        return Reply("更新订阅", "请先在原网站核对套餐有效期。如果套餐有效但旧配置过期，"
                     "按对应系统教程最后一步重新导入订阅即可，客户端能打开就不用重装。")
    if decision.topic == "注册网址" and re.search(r"没反应|点不动|没响应", text):
        return Reply("注册", "请在系统浏览器里重试一次。点注册后是按钮没有响应、提示错误，还是没有收到验证邮件？"
                     "请只说明现象，不要发验证码。")
    if decision.topic == "联系方式" and "邮箱" in text:
        return Reply("联系方式", "我还不能确认该站是否有长期有效的客服邮箱。请只回复购买网站的名称，"
                     "方便核对该站公布的联系方式。无需提供您的邮箱。")
    return None


def _blocked_followup(session, decision, content, now):
    """New evidence can produce the same template even across a topic change."""
    if (decision.topic in {"资料补充", "未匹配", "待核实", "导入状态核对"}
            and getattr(session.get("dialogue"), "step", None) == UPDATE_CHECK.topic):
        # A screenshot reference is actionable after a delivered error prompt.
        # It does not prove an attachment was received, or what it depicts.
        sent = session.get("recentReplies", {}).get(_signature(UPDATE_CHECK))
        text = compact(content).strip("。!,")
        pointer = r"(?:报错|错误)?截图(?:就是|就在|是|在)上面的?了?"
        if (sent is not None and 0 <= now - sent < CONTEXT_SECONDS
                and (re.fullmatch(pointer + r"|截图(?:已经?|之前)?发过了", text)
                     or decision.topic == "资料补充" and re.search(pointer + r"$", text))):
            return Reply("截图核实", "我会请工作人员结合您提到的截图核实订阅更新错误。"
                         "已提供的资料不用重发，请勿发送订阅链接或二维码。", handoff=True)
    if decision.topic == "连接故障" and decision.content and not decision.handoff:
        # The device came after the checklist. Don't ask for the node state
        # again just because the two-minute delivery cooldown expired.
        state = session.get("dialogue")
        sent = session.get("recentReplies", {}).get(_signature(decision))
        if (state and state.device and 0 <= now - state.at < CONTEXT_SECONDS
                and re.fullmatch(r"(?:连接?不上|无法连接)了?[。!?]*", compact(content))):
            if state.step == "网络信息补充" and is_repeat(session, _CLIENT_STATUS, now):
                return _CLIENT_STATUS
            if (sent is not None and 0 <= now - sent < CONTEXT_SECONDS
                    and (state.step == "网络信息补充" or state.step == "连接故障" and state.at > sent)):
                return _CLIENT_STATUS
        return None
    if decision == DOWNLOAD_LOGIN_CHECK and getattr(session.get("dialogue"), "step", None) == "下载方式核对":
        sent = session.get("recentReplies", {}).get(_signature(STORE_LOGIN_REPLY))
        if sent is not None and 0 <= now - sent < CONTEXT_SECONDS:
            return Reply("商店复查", "先不用继续换账号。我会请工作人员核实下载账号的登录问题。"
                         "如有新的 App Store 报错，只需补充打码后的提示，请勿发送账号、密码或验证码。", handoff=True)
    if decision.topic == "登录提醒" and decision.content and not decision.handoff:
        sent = session.get("recentReplies", {}).get(_signature(decision))
        if sent is not None and 0 <= now - sent < CONTEXT_SECONDS:
            return later_login_warning(compact(content))
    if decision.topic != "迁移后导入" or not is_repeat(session, decision, now):
        return None
    text = compact(content)
    if re.fullmatch(
        r"(?:之前|原来|以前)(?:那个|旧站|老站)?还?能用[,。]?(?:转移|迁移)(?:之后|以后|后)"
        r"(?:就|又|却|还是)?(?:不能用|用不了|连不上|连接不上)了?[。!?]*", text
    ):
        return Reply("迁移后导入", "请先别重复付款。新站的套餐页能看到有效套餐吗？"
                     "如果能，请告诉我新订阅有没有出现在客户端里。如果看不到套餐，请回复「新站没有套餐」。")
    return None


def _recent_receipt(session, now):
    topic, at = session.get("handoffReceipt", (None, 0))
    return topic if 0 <= now - at < STAFF_FOLLOW_UP_SECONDS else None


_STAFF_NUDGE = re.compile(
    r"(?:请|麻烦|帮我|转接?|一下|找|有没有|有|人工|客服|真人|在吗|吗|呢|[。!,?]){1,12}"
    r"(?:(?:管管我|理理我|回复我)(?:行吗|可以吗|好吗)?[。!?]*)?"
    r"|(?:你好|您好|请问)?[,。]?(?:你们)?(?:人呢|有回复吗|怎么还?不回(?:复)?我?|为什么回复(?:都)?这么慢呢?"
    r"|(?:可以|能不能|请)?(?:尽快|快点)回复我吗?)[啊呀呢。!?]*"
)
_PROGRESS_ONLY = re.compile(r"(?:已经?|之前|刚才|早就)?(?:发过了?|发了|提交了|提供了)(?:呀|啊|了)?"
                            r"|(?:现在)?(?:可以了吗|好了没|进度怎么样了|处理完了吗)")


def _pending_reminder(session, decision, content, receipt):
    """Keep a staff alert while suppressing only the redundant acknowledgement."""
    if not decision.handoff or decision.silent:
        return False
    text = compact(content)
    if decision.topic in {"人工", "催办"} and _STAFF_NUDGE.fullmatch(text):
        # A direct request immediately after an automatic escalation may be
        # asking whether a human is actually involved. Confirm it once.
        if (receipt not in {"人工", "催办"} and not session.get("lastAutoReply")
                and re.fullmatch(r"(?:请|帮我|麻烦)?(?:转接?)?人工(?:客服|服务)?[。!]*", text)):
            return False
        return receipt not in {"登录安全复查", "登录位置核实", "登录安全核实", "误登系统账号"}
    if decision.topic == "进度核实" and _PROGRESS_ONLY.fullmatch(text.rstrip("。!?")):
        return True
    # A fresh answer after the receipt could be a different troubleshooting step.
    return (decision.topic in {"仍未解决", "跟进核实"} and not session.get("lastAutoReply")
            and re.fullmatch(r"(?:还是|仍然|依然|仍旧)(?:不行|没用|没好|不可以)[啊呀呢。!?]*", text))


def plan_batch(parts, session, rules, now, *, redact=False, site=None):
    """Keep the boundary used by the preview for both delivery and offline replay."""
    if redact:
        return BatchPlan(private_reply(compact("".join(parts))))
    plan = _select_turn(parts, session, rules, now)
    content = plan.content(parts)
    receipt = None if plan.start else _recent_receipt(session, now)
    if receipt:
        if _pending_reminder(session, plan.decision, content, receipt):
            return BatchPlan(Reply(plan.decision.topic, None, handoff=True, silent=True))
        if receipt == "人工" and plan.decision.topic in {"问候", "在线咨询"}:
            waiting = Reply("问候", "您好，您之前已申请人工服务。可以继续补充遇到的问题，已提供的资料不用重发。")
            if not session.get("lastAutoReply") or is_repeat(session, waiting, now):
                return BatchPlan(waiting)
    if not plan.start and session.get("loginNotice"):
        follow = _login_followup(session, plan.decision, content, now)
        if follow:
            return BatchPlan(follow)
    request = None if private_account(content, plan.decision) else entry_request(
        content, plan.decision, None if plan.start else session.get("dialogue"), now,
        staff_portal=None if plan.start else session.get("staffPortal"),
        pending_transfer=(not plan.start and session.get("staffTopic") == "人工待迁移"
                          and now >= session.get("manualUntil", 0)),
    )
    if isinstance(request, EntryRequest):
        return BatchPlan(request.render(site), plan.start, request)
    if request:
        return BatchPlan(request, plan.start)
    if plan.start:
        return plan
    decision = plan.decision
    if decision == SITE_NUDGE:
        sent = session.get("recentReplies", {}).get(_signature(SITE_NUDGE))
        if sent is not None and 0 <= now - sent < CONTEXT_SECONDS:
            return BatchPlan(Reply("原站核实", "我会请工作人员帮您核对原站入口。无需重复发送网址、账号或支付资料。", handoff=True))
        # Keep a pending request for a backup address across the clarification.
        if getattr(session.get("dialogue"), "entry", None):
            return BatchPlan(EntryReply(decision.topic, decision.content))
    if decision.topic == "苹果账号" and re.search(
        r"更新(?:一下|下)?(?:app|应用|软件|小火箭)|没有(?:国外|海外|外区|美区)账号(?:无法|不能)更新", compact(content)
    ):
        sent = session.get("recentReplies", {}).get(_UPDATE_SIGNATURE)
        if (sent is not None and REPEAT_SECONDS <= now - sent < STAFF_FOLLOW_UP_SECONDS
                or is_repeat(session, _UPDATE_AGAIN, now)):
            return BatchPlan(_UPDATE_AGAIN)
        return BatchPlan(_UPDATE_APP)
    later = _blocked_followup(session, decision, content, now) or _later_reask(session, decision, content, now)
    if later:
        # A follow-up can itself be a repeat. Check for an actual failed
        # attempt before delivery suppresses an identical clarification.
        decision = replace(later, check_renewal=decision.check_renewal and not later.handoff)
        plan = BatchPlan(decision)
    if (decision.topic == "苹果账号" and re.fullmatch(r"(?:需要|想要|给我)?(?:一个)?(?:苹果|apple)(?:id|账[户号])[?。!]*", compact(content))
            and not is_repeat(session, decision, now)):
        # A later re-ask deserves a concrete next step. Keep immediate duplicates
        # on the original cooldown and never assume that the customer has paid.
        last_topic, sent = session.get("lastAutoReply", (None, 0))
        prior = session.get("recentReplies", {}).get(_signature(decision))
        if (decision.content == APPLE_REPLY and prior is not None
                and 30 * 60 <= now - prior < STAFF_FOLLOW_UP_SECONDS):
            return BatchPlan(_ACCOUNT_REFRESH)
        if (last_topic == "苹果账号" and 0 <= now - sent < CONTEXT_SECONDS
                or last_topic == "苹果账号" and CONTEXT_SECONDS <= now - sent < STAFF_FOLLOW_UP_SECONDS and prior == sent
                or prior is not None and REPEAT_SECONDS <= now - prior < CONTEXT_SECONDS):
            return BatchPlan(_ACCOUNT_STEP)
    if decision.topic in {"问候", "在线咨询"} and is_repeat(session, decision, now):
        # A single greeting, even repeated in one batch, isn't a support issue.
        # A second nudge after a clarification and an actual greeting is.
        state = session.get("dialogue")
        last_topic, sent = session["lastAutoReply"]
        if (state and state.step in {"问题澄清", "下载方式核对"}
                and last_topic in {"问候", "在线咨询"} and 0 <= now - state.at < REPEAT_SECONDS
                and state.at <= sent):
            return BatchPlan(MULTI_MISS_REPLY)
    # Only an actually delivered answer can be a failed remedy. Do not count
    # intermediate predictions made while reading a burst as failed advice.
    if (decision.topic in NETWORK_TOPICS | APPLE_TOPICS | {"下载速度", "启动排查", "定位下载"}
            and is_repeat(session, decision, now)):
        text = compact(content)
        if decision.topic in NETWORK_TOPICS and re.search(r"失败|超时|timeout|不行|连接?不上|无法连接|没用|用不了|打不开", text):
            clarification = network_test_clarification(text)
            if clarification:
                return BatchPlan(clarification)
        if (re.search(r"(?:照做了|试过了?|试了|操作过了?|还是|依然|仍然|依旧).{0,18}"
                      r"(?:失败|没有反应|没反应|超时|没用|不行|连不上|用不了|打不开|登不上|找不到|不对)", text)
                and not re.search(r"如果|要是|万一|假如|还没试|没有试|没试过|会不会|已解决|能用了", text)):
            return BatchPlan(Reply("重复排查核实", "先不用重复前面的操作。工作人员会结合已尝试的步骤继续核实。"
                                   "如有新报错，请只补充打码后的提示，遮挡账号、密码、验证码和订阅信息。", handoff=True))
    return plan


def _select_turn(parts, session, rules, now):
    if len(parts) == 1:
        return BatchPlan(decide_turn(parts[0], session, rules, now))

    if contains_secret(parts):
        return BatchPlan(private_reply(compact("".join(parts))))

    preview = dict(session)
    best = None
    questions = []
    start = 0
    last = None
    for index, part in enumerate(parts):
        if quoted_reply(part):
            continue
        if questions and compact(questions[-1]) == compact(part):
            continue
        step = decide_turn(part, preview, rules, now)
        if step.topic == "敏感资料":
            return BatchPlan(private_reply(compact("".join(parts))))
        step = _without_preview_failure(step, best, questions, part, {} if start else session, rules, now)
        if step.silent and is_resolved(part):
            start = index + 1
            best = None
            questions.clear()
            remember_turn(preview, part, step, now)
            continue
        if step.topic in _SOCIAL:
            continue
        questions.append(part)
        last = step
        if step.content and (not best or not best.handoff) and not (
            best and not step.handoff and (step.topic in _SUPPLEMENT or is_device_detail(part))
        ):
            best = step
        remember_turn(preview, part, step, now)
        if step.content:
            preview["lastAutoReply"] = (step.topic, now)
    if not questions:
        if start:
            return BatchPlan(Reply("确认或致谢", None, silent=True))
        tail = next((p for p in reversed(parts) if not quoted_reply(p)), parts[-1])
        return BatchPlan(decide_turn(tail, session, rules, now))
    if len(questions) == 1:
        return BatchPlan(last, start)
    combined = decide_turn("\n".join(questions), {} if start else session, rules, now)
    decision = _choose_reply(questions, best, last, combined)
    return BatchPlan(decision, 0 if decision.topic == "敏感资料" else start)


def _choose_reply(questions, best, last, combined):
    if combined.topic == "敏感资料" or combined.handoff:
        return combined
    if combined.topic == "版本核对" and best and best.topic == "客户端核实":
        # The customer named the app before receiving a version check.
        return combined
    if best and best.handoff:
        return best
    # When a customer reports the charge status in the same burst, prefer the
    # specific result to a generic payment error inferred from the whole text.
    if (best is last and last.topic in {"支付状态确认", "未扣款"}
            and combined.topic in {"支付失败", "付款未生效"}):
        return last
    if best and best.topic == "速度与选线" and combined.topic == "卡":
        return best
    if best and best.topic == "设备对比" and combined.topic in {"网络切换", "全局", "连接故障"}:
        return best
    # A complete, newer question wins over a generic keyword in the opening
    # sentence. Device, carrier and payment details just qualify that question.
    tail = compact(questions[-1])
    # A specific follow-up may be clearer than the keywords in the combined text.
    if best is last:
        if (last == SHARED_ACCESS and combined.topic in APPLE_TOPICS
                or last.topic == "商店登录入口" and combined.topic == "苹果账号"
                or last == SITE_ACCOUNTS and combined.topic == "旧站权益"):
            return last
        if (last.topic == combined.topic == "流量与周期" and re.search(r"[一1][日号]", tail)
                or last.topic == "首次使用" and combined.topic in {"使用教程", "首次使用"} and "下载" in tail
                or combined.topic in {"商店验证提示", "登录提醒"} and last.topic == "系统验证确认"
                or combined.topic == "商店验证提示" and last.topic in {"商店验证", "网站登录"}
                or last.topic == combined.topic == "商店验证提示" and "未知" in tail):
            return last
    if combined.topic == "苹果" and not all(is_device_detail(part) for part in questions):
        if last.topic == "问题澄清":
            return last
        if any(is_device_detail(part) for part in questions):
            return Reply("待核实", None, silent=True)
    if last.topic == "未匹配" and best and not is_device_detail(tail):
        if _CORRECTION.search(tail) and combined.topic == "网站密码":
            return combined
        if _CORRECTION.search(tail) or (
            best.topic == combined.topic and (len(tail) >= 8 or "?" in tail or re.search(r"没(?:有)?付费|没买", tail))
        ):
            return Reply("待核实", None, silent=True)
    if best and (best.topic in _NEXT_STEP
                 or combined.topic in APPLE_TOPICS and best.topic not in APPLE_TOPICS | {"苹果", "使用教程"}
                 or best.topic in NETWORK_TOPICS and combined.topic == "已购买"
                 or best.topic in {"登录排查", "网站登录", "登录异常"} and combined.topic == "已购买"
                 or best is last and _CORRECTION.search(tail) and combined.topic not in _NEXT_STEP):
        return best
    if combined.topic in {"未匹配", "问候", "在线咨询", "问题澄清"} and best:
        return best
    return combined
