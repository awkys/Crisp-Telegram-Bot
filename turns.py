"""Pure selection and cooldown for one customer turn, shared by live delivery and review."""

import re
from dataclasses import dataclass
from hashlib import blake2s

from dialogue import decide_turn, is_device_detail, is_resolved, quoted_reply, remember_turn
from support import (
    APPLE_TOPICS, NETWORK_TOPICS, REPEAT_SECONDS, Reply, compact, detail_only, private_reply,
)

EMAIL_PATTERN = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
MULTI_MISS_REPLY = Reply("连续未解决", "已收到您前面的消息，工作人员会结合上文跟进，您不用重复发送。", handoff=True)


def skip_model(content):
    if len(content) > 2000:
        return "消息较长，已跳过模型"
    if re.fullmatch(r"(?:麻烦|请|能否|可以)?帮我看(?:一下|看)(?:吗)?[。!?]*", compact(content)):
        return "需要查看实际账户或页面，已跳过模型"
    if re.fullmatch(r"(?:(?:也|还是|仍然|依然|都)?(?:不行|没用|不可以)|\d{1,3})[啊呀。!?,…]*", compact(content)):
        return "缺少排查上文，已跳过模型"
    if (EMAIL_PATTERN.search(content) or re.search(
            r"@|://|密码|口令|重置链接|验证码|订阅链接|密钥|授权码|\d{4,}|(?:token|password|passcode|otp)\b",
            compact(content))):
        return "可能含私密信息，已跳过模型"
    return None


def _signature(decision):
    # Do not cache generated text or site-specific URLs in the conversation.
    return blake2s(compact(decision.content).encode(), digest_size=16).digest()


def is_repeat(session, decision, now):
    if decision.handoff or not decision.content or not session.get("lastAutoReply"):
        return False
    history = session.get("recentReplies")
    if not history:
        topic, sent = session["lastAutoReply"]
        return topic == decision.topic and 0 <= now - sent < REPEAT_SECONDS
    sent = history.get(_signature(decision))
    return sent is not None and 0 <= now - sent < REPEAT_SECONDS


def record_reply(session, decision, now):
    history = session.get("recentReplies", {}) if session.get("lastAutoReply") else {}
    recent = {key: sent for key, sent in history.items() if 0 <= now - sent < REPEAT_SECONDS}
    recent[_signature(decision)] = now
    session["recentReplies"] = dict(list(recent.items())[-8:])
    session["lastAutoReply"] = (decision.topic, now)


_PRIVATE_TOPICS = APPLE_TOPICS | {
    "敏感资料", "登录提醒", "商店验证提示", "商店退出", "商店验证", "账号入口核实",
    "误登系统账号", "个人苹果账号", "商店复查", "登录安全核实", "登录位置核实", "登录安全复查",
    "登录位置确认",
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
              "下载方式核对", "导入状态核对", "线路列表"}
_CORRECTION = re.compile(r"^(?:不对[,!。]?|不是[,!。]?|我说的是|我指的是|我问的是|说错了|另外|还有个问题)")
# A rephrasing in a single burst is still the first question. Require evidence
# of an attempted remedy or a real prior turn for these specific follow-ups.
_REASK = {
    "密码链接核实": {"密码链接排查"}, "密码邮件核实": {"网站密码"}, "开票核实": {"订单凭证"},
    "商店复查": {"商店登录", "商店加载"}, "启动复查": {"启动排查", "安装后打不开", "电脑启动"},
    "网络复查": {"连接故障", "速度与选线", "卡", "网络中断", "线路范围"},
    "导入复查": {"导入状态核对"},
}
_RETRY_EVIDENCE = re.compile(
    r"换了|试过|试了|怎么(?:弄|试|操作|换节点)都|尝试|重启|重装|切换|换到|换成|刷新了|更新了|"
    r"重复|重新|再问|最新|锁定|被锁|禁用|到底|验证失败|未知错误|重置密码|登录失败|密码错误"
)


def _without_preview_failure(step, best, questions, part, session, rules, now):
    """A second description may depend on an answer that hasn't been sent yet."""
    if not (step.handoff and best and best.topic in _REASK.get(step.topic, ())):
        return step
    short = compact(part)
    evidence = short.replace("重置密码", "") if step.topic in {"密码邮件核实", "密码链接核实"} else short
    if _RETRY_EVIDENCE.search(evidence):
        return step
    if step.topic == "网络复查" and not re.search(r"^(?:现在|目前|我这边|节点|网络|网速|线路|客户端|,){0,3}"
                                            r"(?:还是|一样|依然|仍然|依旧|仍旧)", short):
        return step
    actual = decide_turn(part, session, rules, now)
    if actual.handoff:
        return step
    if step.topic == "密码邮件核实":
        merged = decide_turn("\n".join([*questions, part]), session, rules, now)
        return merged if merged.topic == "网站密码" else step
    if step.topic in {"密码链接核实", "开票核实"}:
        return actual if actual.topic == best.topic else step
    if step.topic == "导入复查" and actual.topic != "导入状态核对":
        return step
    return best


@dataclass(frozen=True)
class BatchPlan:
    decision: Reply
    start: int = 0

    def content(self, parts):
        return "\n".join(part for part in parts[self.start:] if not quoted_reply(part))

    def apply_boundary(self, session, parts, now):
        # Commit only once, after checking for manual intervention and retries.
        if self.start:
            remember_turn(session, parts[self.start - 1], Reply("确认或致谢", None, silent=True), now)


def plan_turn(parts, session, rules, now):
    """Return a single decision. A virtual turn can clarify a fragment, never trigger delivery."""
    return plan_batch(parts, session, rules, now).decision


def plan_batch(parts, session, rules, now, *, redact=False):
    """Keep the boundary used by the preview for both delivery and offline replay."""
    if redact:
        return BatchPlan(private_reply(compact("".join(parts))))
    plan = _select_turn(parts, session, rules, now)
    if plan.start:
        return plan
    decision = plan.decision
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
        text = compact(plan.content(parts))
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
    if best and best.topic == "速度与选线" and combined.topic == "卡":
        return best
    # A complete, newer question wins over a generic keyword in the opening
    # sentence. Device, carrier and payment details just qualify that question.
    tail = compact(questions[-1])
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
