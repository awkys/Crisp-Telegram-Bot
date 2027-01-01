"""Pure customer-message routing. No network, database or credential lookups."""

import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from unicodedata import normalize

import yaml

from apple_accounts import APPLE_REPLY, STORE_SAFETY, TUTORIAL_STEPS, UPDATE_NOTICE, matches_apple_request


MANUAL_PAUSE_SECONDS = 600
LOGIN_NOTICE_SECONDS = 2 * 3600
STAFF_FOLLOW_UP_SECONDS = 3600
STAFF_REQUEST_SECONDS = 24 * 3600
TRANSFER_REQUEST_SECONDS = 72 * 3600
CONTEXT_SECONDS = 600
REPEAT_SECONDS = 120
IMAGE_CONTEXT_SECONDS = 180
BOT_NICKNAME = "智能客服"


def is_operator_reply(item):
    """Crisp echoes the bot's own messages alongside human replies."""
    return (item.get("from") == "operator"
            and item.get("type") in {"text", "file", "audio", "animation", "image"}
            and (item.get("user") or {}).get("nickname") != BOT_NICKNAME)


def is_image(item):
    """Recognize screenshots by event type or MIME, independently of a usable URL."""
    content = item.get("content")
    mime = content.get("type") if isinstance(content, dict) else content
    return item.get("type") == "image" or item.get("type") == "file" and (
        mime == "image" or str(mime).startswith("image/")
    )


def operator_topic(content):
    """Extract only the kind of follow-up expected by staff, never names or values."""
    if not isinstance(content, str):
        return None
    text = compact(content)
    if re.search(r"密码.{0,6}(?:改成|设置成|改为|要什么)|(?:发|给).{0,5}新密码", text):
        return "人工密码核实"
    # Only a staff confirmation can establish completion across messages.
    if (not re.search(r"[?]|吗|是否|如果|等到|还没|没有|未|不能|不支持|无法|暂不|失败", text)
            and re.match(r"^(?:你好|您好|好的|已经给您|给你|帮您|帮你|套餐|会员|[,。!]){0,5}"
                         r"(?:已(?:经)?(?:为您|给你|帮你)?(?:转移|迁移)|(?:转移|迁移)(?:完成|好了|完了))"
                         r"(?:了|到|好|完成|套餐|会员|[,。!]|$)", text)):
        return "人工已迁移"
    if re.search(r"(?:已|完成|不用|不能|不支持|无法|不给你|不可以|不需要).{0,4}(?:转移|迁移)|(?:转移|迁移)(?:好|完|了)", text):
        return None
    if re.search(r"(?:注册|帮你|给你|帮您|给您).{0,18}(?:转移|迁移)", text):
        return "人工待迁移"
    if re.search(r"优惠码|邀请返现|邀请奖励|不做活动", text):
        return "人工优惠说明"
    if re.search(r"微信.{0,8}(?:打开|登录|注册)|浏览器.{0,8}(?:登录|注册|打开)", text):
        return "人工浏览器排查"
    if re.search(r"(?:客户端|节点|软件).{0,12}(?:截[图屏]|拍照)|截图.{0,8}(?:客户端|节点)", text):
        return "人工待客户端截图"
    if re.fullmatch(r"(?:请|点击?|点一下|试试)?一键导入(?:订阅|节点)?[。!]*", text):
        return "人工指导导入"
    if re.fullmatch(r"(?:请|先|再|然后|把|设置为?|打开|开启|点击?|客户端里){1,5}系统代理(?:开关)?[。!]*", text):
        return "人工指导系统代理"
    if re.fullmatch(r"(?:我|已|已经|帮您|给你|给您|帮你){0,3}重置(?:了|好了|完成了?)[,。]?(?:再试试|重试一下)?[。!]*", text):
        return "人工已重置"
    if re.search(r"哪个城市|地区吗|校园网|联通|移动吗|电信|运营商|节点|热点|wi[-‐]?fi|重新导入|系统代理|(?:换|用)(?:手机)?流量导入"
                 r"|(?:再|重新)连接试试|全局路由.{0,8}(?:配置|规则)模式", text):
        return "人工网络排查"
    if re.search(r"登录|验证|绑定|商店|账号|账户|注册邮箱|下载.{0,9}退出", text):
        return "人工账号排查"
    if re.search(r"试试|再试|重启|截图|客户端|重置", text):
        return "人工已指导"
    return None


def active_staff_topic(session, now):
    """Return the last staff request while its original context is still valid."""
    deadline = session.get("manualUntil")
    topic = session.get("staffTopic")
    if not deadline or not topic:
        return None
    limit = TRANSFER_REQUEST_SECONDS if topic == "人工待迁移" else STAFF_REQUEST_SECONDS
    return topic if now < deadline - MANUAL_PAUSE_SECONDS + limit else None


def follow_staff_topic(text, previous):
    """A brief acknowledgement doesn't replace the previous instruction."""
    if isinstance(text, str) and re.fullmatch(r"(?:好的?|收到|嗯+|稍等(?:一下)?|知道了|没问题|ok)[。!~]*", compact(text)):
        return previous
    return operator_topic(text)


LOGIN_NOTICES = {"登录安全复查", "登录复查", "登录位置核实", "商店复查"}


def record_handoff(session, text, now, *, decision=None):
    # Keep only the type and time of a delivered login notice. A staff reply
    # or a different escalation supersedes it. Silent nudges never renew it.
    if decision and decision.topic in LOGIN_NOTICES:
        if not decision.silent:
            session["loginNotice"] = (decision.topic, now)
    elif not decision or decision.topic != "进度核实":
        session.pop("loginNotice", None)
    # A notification without a customer-visible receipt never starts or
    # extends the receipt window. An actual operator reply ends it.
    if not decision:
        session.pop("handoffReceipt", None)
    elif not decision.silent and decision.content:
        session["handoffReceipt"] = (decision.topic, now)
    session["staffTopic"] = follow_staff_topic(text, active_staff_topic(session, now))
    session["manualRevision"] = session.get("manualRevision", 0) + 1
    session["manualUntil"] = now + MANUAL_PAUSE_SECONDS
    for key in ("dialogue", "recentReplies", "lastMissAt", "lastAutoReply", "lastImageAt", "lastPaymentAt", "staffPortal"):
        session.pop(key, None)


def pause_automation(session, operator_text=None):
    record_handoff(session, operator_text, time.monotonic())


def context_topic(now, last_topic, sent, manual_until, staff_topic=None):
    """Timestamps are in seconds. After a pause, retain no customer or operator text."""
    if (staff_topic == "人工密码核实" and manual_until
            and now - manual_until + MANUAL_PAUSE_SECONDS < STAFF_REQUEST_SECONDS
            and last_topic in {None, "问候", "在线咨询"}):
        return staff_topic
    # A greeting alone doesn't supersede a pending instruction from staff.
    if manual_until and now >= manual_until and staff_topic and (
        not last_topic or staff_topic in {"人工待迁移", "人工已迁移", "人工指导导入", "人工网络排查"}
        and last_topic in {"问候", "在线咨询"}
    ):
        age = now - manual_until + MANUAL_PAUSE_SECONDS
        limit = TRANSFER_REQUEST_SECONDS if staff_topic == "人工待迁移" else STAFF_REQUEST_SECONDS
        if age < limit:
            return staff_topic
    if last_topic and now - sent < CONTEXT_SECONDS:
        return last_topic
    if manual_until and 0 <= now - manual_until < STAFF_FOLLOW_UP_SECONDS:
        return "人工跟进"
    if last_topic in {"导入失败", "连接故障", "网络中断", "速度与选线", "网页访问排查", "下载安装", "商店登录", "登录排查", "账号切换", "苹果账号"} and now - sent < STAFF_FOLLOW_UP_SECONDS:
        return "先前排查"
    return None


@dataclass(frozen=True)
class Reply:
    topic: str
    content: Optional[str]
    check_renewal: bool = False
    handoff: bool = False
    silent: bool = False


def load_faq(path):
    """Supplemental answers may send text or ask for staff, never grant access."""
    entries = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(entries, dict):
        raise ValueError("补充客服规则应为按主题排列的映射")
    results = {}
    for topic, entry in entries.items():
        if not isinstance(topic, str) or not topic.strip() or not isinstance(entry, dict):
            raise ValueError("无效的补充客服规则")
        pattern, reply, handoff = entry.get("pattern"), entry.get("reply"), entry.get("handoff", False)
        if (not isinstance(pattern, str) or not isinstance(reply, str) or not reply.strip()
                or not isinstance(handoff, bool) or set(entry) - {"pattern", "reply", "handoff"}):
            raise ValueError(f"补充客服规则格式错误 {topic}")
        regex = re.compile(pattern)
        if regex.search(""):
            raise ValueError(f"补充客服规则不能匹配空消息 {topic}")
        results[topic] = (regex, Reply(topic, reply.strip(), handoff=handoff))
    return results


FAQ = load_faq(Path(__file__).with_name("support_faq.yml"))
EXPIRY_DISPUTE = FAQ.get("到期争议")
SUPPLEMENTAL = tuple(entry for topic, entry in FAQ.items() if topic != "到期争议")


def compact(text):
    text = normalize("NFKC", text).casefold()
    text = re.sub(r"\s+", "", text).replace("帳號", "账号").replace("帐号", "账号").replace("登陆", "登录")
    return re.sub(r"(苹果|apple)i['’]d(?![a-z])", r"\1id", text)


def is_placeholder(content):
    """Crisp can return historical text as lowercase x's with spaces preserved."""
    return isinstance(content, str) and "x" in content and re.fullmatch(r"[x\s]+", content) is not None


DOWNLOAD_ACCOUNT = r"(?:账[号户]和?密码|(?:苹果|美区|apple|appstore|商店|共享|外区|下载)(?:id|账[号户])|账户登录下载)"
PERSONAL_APPLE_HELP = "如果是您个人的 Apple 账号，请通过 Apple 官方的账号恢复流程重置密码或联系 Apple 支持。网站客服无法代为重置，请勿发送密码、验证码或恢复密钥。"
_REFUND_ACTION = r"(?:退款|退费|退订|取消订单|退钱|费用退回|退回(?:钱款?|费用|款项))"
_DECLINED_REFUND = re.compile(r"(?:不想要?|不要|不用|不需要|无需|别|不是要?)(?:你们?|您)?"
                              r"(?:再|帮我|给我|办理|申请|将|把){0,3}" + _REFUND_ACTION)
_REFUND_REQUEST = re.compile(r"(?:申请|我要|我想|请|帮我|给我|麻烦)(?:办理|给我|帮我|将|把)?" + _REFUND_ACTION)


def _requests_refund(text):
    # A condition can span clauses. A separate complaint such as “怎么还不行”
    # should not turn a direct refund request into a question about the process.
    if re.search(r"假如|如果|(?<!主)要是|取消申请|撤销申请|撤回申请", text):
        return False
    if re.fullmatch(r"(?:退款|退费|退钱)[!。]*", text):
        return True
    for clause in re.split(r"[,。!?;]", text):
        # Asking staff to act is distinct from asking if refunds are possible.
        if re.search(r"(?:可以|能否|能不能|可否|能)(?:帮我|给我)(?:申请|办理)?" + _REFUND_ACTION + r"[吗么]?$", clause):
            return True
        request = _REFUND_REQUEST.search(clause)
        if not request:
            continue
        if re.search(r"(?:如何|怎么|怎样|哪里|能否|是否|能不能|可以|能)(?:自己|去|才|办理|直接|在网站){0,2}$",
                     clause[:request.start()]):
            continue
        if not re.search(r"怎么|如何|怎样|需要|多久|会不会|可以|吗", clause[request.end():]):
            return True
    return False


_WRONG_SYSTEM_LOGIN = Reply(
    "误登系统账号", "请先停止反复登录，不要抹掉设备，也不要发送密码或验证码。"
    "若系统设置顶部显示陌生账号或设备出现激活锁，请联系 Apple 官方支持。"
    "工作人员会结合打码后的提示协助核实。", handoff=True,
)
_LOGIN_REVIEW = Reply(
    "登录安全复查", "请先取消非本人发起的登录请求，不要提供密码或验证码。请说明提示出现的位置，"
    "以及系统设置顶部显示的是不是您自己的账号。若显示陌生账号，请勿抹掉设备。"
    "客服不能代您移除受信任设备，我会请人工核实。若有截图，请先遮挡账号和个人信息。", handoff=True,
)
_EXIT_FAILURE = r"(?:退出不了|退出失败|无法退出|退不出来?|登出不了)"
_LOGIN_WARNINGS = {"登录提醒", "商店退出", "登录安全核实", "登录位置确认"}
_SYSTEM_LOCATION = r"(?:苹果设置|系统设置|手机设置|icloud)"
_SYSTEM_DENIAL = re.compile(
    r"(?:没(?:有)?|不是|并非|未曾|从未|并未|未|非|不在|不要|不能)(?:在|到)?"
    r"(?:登(?:录|入|到|在|错)?(?:过|了|到|在){0,2})?" + _SYSTEM_LOCATION
    + r"|" + _SYSTEM_LOCATION + r"(?:里|顶部|里面)?(?:没(?:有)?|不是|并非|未曾|从未|并未|未)"
    r"(?:在|用|显示|登(?:录|入)?)(?:了|过)?"
    r"|" + _SYSTEM_LOCATION + r"(?:里|顶部|里面)?(?:显示|登录)?的?(?:还是|一直是|是|都是)"
    r"(?:我?自己|本人)的?(?:账号|账户|id)?"
)
_TRUSTED_DEVICE = r"(?:受信任?|信任)的?设备"
_ALERT = re.compile(r"弹(?:出|窗|提示|通知)|(?:时不时|一直|老是|还在|还是|还|仍然|依然)(?:会)?(?:给我)?弹"
                    r"|登录请求|异地登录|异常登录|登录提示")
_EXITED = re.compile(r"已(?:经)?退出|退出(?:了|过|后|来|商店|appstore|但)|退出来|退了|退出(?:且|并)登回了自己的")


def _foreign_id_request(text):
    """A shared ID mentioned during phone verification is not a site account."""
    if not (re.search(r"(?:陌生|别人|共享)(?:的|苹果|apple){0,2}(?:id|账[户号])", text)
            and re.search(r"绑(?:定)?了?.{0,8}(?:手机|号码)|验证码|受信任设备", text)):
        return None
    target = r"(?:这个|那个|陌生的?|共享的?)?(?:apple|苹果)?(?:id|账号)"
    removal = r"(?:注销|移除|删除)(?:掉)?"
    if not re.search(removal + target + r"|" + target + r"(?:给|帮我|给我|帮忙)?" + removal, text):
        return None
    if (re.search(r"(?:已经?|刚刚?)(?:(?:把|将)?" + target + r")?" + removal
                  + r"|(?:现在|已经?)(?:不再收到|没再收到|恢复正常|解决了)", text)
            and not re.search(r"仍然|还是|又收到|还在|失败|没成功|不成功|还能收到", text)):
        return Reply("确认或致谢", None, silent=True)
    if re.search(r"如果|假设|假如|会不会|万一|要是|不想|不用|不要|无需|取消注销|不需要", text):
        return Reply("登录位置确认", "客服无法代为注销他人的账号。若收到陌生验证请求，请先取消，"
                     "不要发送账号、密码、验证码或手机号。")
    return Reply("登录安全复查", "客服不能替您注销他人的账号。我会请工作人员核实陌生账号的验证问题。"
                 "现在还会收到验证请求吗？不要同意非本人发起的请求，也不要发送密码、验证码或手机号。", handoff=True)


def _login_warning(text, previous):
    """Escalate an actual post-logout alert or an explicit device-removal request."""
    removal = _foreign_id_request(text)
    if removal:
        return removal
    # A hoped-for result of a requested removal is not an actual recovery.
    status = re.sub(r"(?:删|删除|移除|解除)了?(?:之?后|以后)(?:它|他)?(?:就)?不弹了(?=我会|我就|的话)", "", text)
    if re.search(r"如果|假如|要是|会不会|万一|已经解决|不再弹|不弹了"
                 r"|没(?:有)?(?:再)?(?:弹窗|登录请求|登录提示|异地登录|异常登录)", status):
        return None
    if re.search(_TRUSTED_DEVICE, text) or re.search(r"设备.{0,5}(?:受信任?|信任)(?:里|列表)", text):
        if (re.search(r"(?:删除|删掉|移除|移出|解除|解绑).{0,12}" + _TRUSTED_DEVICE
                      + r"|设备.{0,5}(?:受信任?|信任)(?:里|列表).{0,4}(?:删掉|删除|移除|移出)"
                      + "|" + _TRUSTED_DEVICE + r".{0,10}(?:没有?|无法|还没|未|不能)(?:被)?(?:删|移除|移出|解除|解绑)", text)
                and not re.search(r"不用|不要|不需要|别帮|不想|已(?:经)?(?:删除|移除|解绑)"
                                  r"|自己(?:怎么|如何)|(?:怎么|如何)自己", text)):
            return _LOGIN_REVIEW
    if re.fullmatch(r"我?(?:不是|并非|没说|没有说).{0,12}" + _EXIT_FAILURE
                    + r"[,。]?(?:而?是|我是|我说的?是).{0,14}(?:登录?不(?:上|了|进去)|无法登录|登录失败)[了啊。!?]*", text):
        return Reply("登录排查", "明白了，您遇到的是登录失败。请只说明是网站、App Store 还是系统设置里的登录，"
                     "以及报错文字，不要发送密码或验证码。")
    if re.search(r"网站|官网|网页|导入|配置|支付", text):
        return None
    if re.search(_EXIT_FAILURE, text):
        if re.search(r"(?:不是|并非|没说|没有说|没遇到|没有遇到|是否|是不是|假设|担心|怕|怎么可能|还没试).{0,12}" + _EXIT_FAILURE
                     + r"|(?:没(?:有)?|从未|未曾)退出失败"
                     + r"|" + _EXIT_FAILURE + r"吗[?。!]*$", text):
            return None
        if re.search(r"(?:[,。]|后来|现在|刚才|已经)(?:但(?:是)?|不过|后来|现在|已经?|又|刚刚?){0,4}"
                     r"(?:(?:能|可以)?退出(?:成功|来)?|弄?好|可以|恢复正常|解决)了(?:,?谢谢)?[。!]*$", text):
            return Reply("确认或致谢", None, silent=True)
    if (re.search(r"(?:共享|美区|苹果|apple|appstore)(?:的|苹果|apple)?(?:id|账[户号])", text)
            and re.search(r"退出.{0,22}(?:一直|不停|频繁|不断|反复)(?:还在|在|有)?收到.{0,6}验证码", text)
            and not re.search(r"会不会|是否|不再收到|没再收到|收不到|没有收到|已经好了|解决了", text)):
        if re.search(r"(?:现在|后来|已经?)(?:已经?|又)?(?:恢复正常|恢复了|正常了|好了)了?[。!]*$", text):
            return Reply("确认或致谢", None, silent=True)
        return Reply("登录安全核实", "退出后仍反复收到验证码，请先取消非本人发起的验证。我会请工作人员核实。"
                     "只需说明是短信还是设备弹窗，不要转发验证码、账号或完整手机号。", handoff=True)
    if previous in _LOGIN_WARNINGS and re.fullmatch(
        r"(?:我|现在|一直|还是|提示|显示|说|输入|了|是|账号|密码|,){0,10}(?:验证失败|密码错误|密码不对)[了啊呀。!]*", text
    ):
        return _LOGIN_REVIEW
    if (re.search(r"(?:苹果|apple|共享|商店|id|登录|账号)", text) and re.search(_EXIT_FAILURE, text)
            and re.search(r"验证失败|验证密码退出失败|退出.{0,6}密码错误", text)):
        return _LOGIN_REVIEW
    if (_ALERT.search(text) and re.search(r"(?:删除|删掉|移除|移出|解除|解绑)(?:我的?)?设备|把我的?设备(?:移除|删掉)", text)
            and not re.search(r"不用|不要|不需要|自己|取消|如何|怎么|已(?:经)?(?:删除|移除|解绑)", text)):
        return _LOGIN_REVIEW
    if (_ALERT.search(text) and re.search(r"退出.{0,6}(?:换回|登回).{0,4}自己的", text)
            and re.search(r"异地登录|登录请求|异常登录", text)):
        return _LOGIN_REVIEW
    if _ALERT.search(text) and re.search(r"退出.{0,6}换回.{0,4}自己的", text):
        return Reply("登录提醒", "您已经换回自己的账号了。弹窗来自 App Store、系统设置，还是其他应用？"
                     "如果是非本人发起的登录请求，请点「不允许」，不要发送账号、密码或验证码。")
    if previous == "多账号确认" and re.fullmatch(
        r"(?:两个|几个|多个|所有|全部)账[号户](?:都|一直|轮流|换着|反复){1,4}弹(?:窗|出登录请求)了?[。!]*", text
    ):
        return _LOGIN_REVIEW
    if previous in _LOGIN_WARNINGS and re.search(_EXIT_FAILURE, text):
        return _LOGIN_REVIEW
    if (_ALERT.search(text) and (previous in _LOGIN_WARNINGS or re.search(
            r"appstore|商店|苹果|appleid|共享|icloud|登录请求|异地登录|异常登录|这(?:个|几个)账[号户]|" + _TRUSTED_DEVICE, text
    )) and (_EXITED.search(text) or previous in _LOGIN_WARNINGS and re.search(
            r"还是|还在|仍然|依然|一直|又弹|老弹|时不时|移除|移出|解除", text))):
        return _LOGIN_REVIEW
    if previous in _LOGIN_WARNINGS and re.fullmatch(
        r"(?:我|已经?|在|商店|appstore|苹果商店|里|,){0,6}退出(?:过)?了[啊呀。!]*", text
    ):
        return Reply("登录提醒", "既然已经退出商店，不用重复登录。现在还有非本人发起的登录请求吗？"
                     "如有请取消，不要发送账号、密码或验证码。")
    return None


def later_login_warning(text):
    """Only an explicit repeated alert or location can reopen the security branch."""
    if re.fullmatch(r"(?:我|现在|登录|了|这个|那个|共享|苹果|apple|商店|appstore){0,6}"
                    r"(?:id|账号|账户)(?:登录|了|之后|后|现在|还是|一直|仍然|依然){0,4}"
                    + _EXIT_FAILURE + r"了?(?:[,。]?怎么办)?[啊呀。!?]*", text):
        return Reply("登录安全复查", "仍然无法退出，请先停止反复尝试，我会请工作人员核实。"
                     "只需说明卡在 App Store 还是系统设置，已有的报错不用重发。"
                     "如果设置顶部显示陌生账号，请勿抹掉设备。不要发送密码或验证码。", handoff=True)
    if re.fullmatch(r"(?:是|就是|在|显示在|我|我的|手机|设备|出现了?){0,4}"
                    r"(?:系统设置(?:里|顶部)?|icloud|激活锁)[啊呀。!]*", text):
        return _WRONG_SYSTEM_LOGIN
    if re.fullmatch(r"(?:就是|还是|又|一直|仍然|还在|还有|会|有|也|老是){1,4}"
                    r"(?:弹|弹窗|弹出登录请求|" + _EXIT_FAILURE + r")[了啊呀。!]*", text):
        return _LOGIN_REVIEW
    if re.search(r"苹果|共享|商店|apple|异地登录|登录请求|appstore", text):
        return _login_warning(text, "登录提醒")
    return None


# Keep security, order and account-access questions ahead of general tutorial advice.
PRIORITY = (
    ("退款", _REFUND_ACTION,
     "退款或取消订单需要人工核实。请提供购买网站、订单号、付款时间和退款原因。截图请遮挡支付信息，处理结果以对应网站核实为准。"),
    (_WRONG_SYSTEM_LOGIN.topic, r"(?:误登|不小心|登录|登到|登在|登入).{0,12}" + _SYSTEM_LOCATION
     + r"|" + _SYSTEM_LOCATION + r".{0,16}(?:登录了|共享|陌生|别人的账号|退出不了|无法退出|退不出|锁定)"
     r"|(?:账号|账户|id).{0,12}(?:没及时退出|忘记退出).{0,8}(?:锁定|锁了)",
     _WRONG_SYSTEM_LOGIN.content),
    ("登录提醒", _TRUSTED_DEVICE + r"|登录请求|异地登录|icloud|(?:账号|账户|id|登录|商店|共享|appstore).{0,18}(?:退出不了|退出失败|无法退出|退不出|登出不了|怎么退出|弹窗|一直弹|老是弹)"
     r"|(?:退出不了|无法退出|退不出|一直弹|老是弹|弹窗).{0,12}(?:账号|账户|id|登录|验证)|(?:账号|账户|id).{0,6}退出$",
     "请先确认提示来自 App Store 还是系统设置。不是您本人发起的登录请点“不允许”，不要提供验证码。若只在 App Store 登录过共享账号，请在商店头像页确认已退出。若在系统设置里仍显示该账号，请勿抹掉设备，发打码截图给人工核实。"),
    ("验证码", r"验证码|双重(?:认证|验证)|安全码|两步验证|共享账号需要验证",
     "请问是网站邮箱验证，还是 App Store 登录验证？网站邮件请检查垃圾箱，并使用最近一次收到的邮件。若商店要求验证陌生手机号，请取消操作。请勿发送验证码、密码或完整手机号。"),
    ("个人苹果账号", r"(?:我的|(?:我?自己|个人)的?)(?:海外|美区|外区)?(?:苹果|apple|appstore)(?:的?密码|(?:id|账[号户]).{0,16}"
     r"(?:密码|重置|找回|锁定|被锁|禁用|解锁|无法登录|登(?:录)?(?:不上|不了|不进去|失败)))"
     r"|(?:我的|(?:我?自己|个人)的?)(?:苹果|apple|appstore)(?:id|账[号户])(?:也|现在|还是|全部|都|显示|提示){0,4}(?:用不了|不能用|异常)"
     r"|(?:重置|找回|忘记|修改).{0,6}(?:我的|(?:我?自己|个人)的?)(?:苹果|apple)(?:id|账[号户])",
     PERSONAL_APPLE_HELP),
    ("个人苹果账号", r"(?:台区|美区|外区|海外|国外|非国区|港区).{0,18}(?:手机|电话)号.{0,14}注册.{0,10}(?:苹果|apple|id|商店)"
     r"|注册.{0,10}(?:苹果|apple|商店).{0,12}(?:台区|美区|外区|海外|国外|非国区|港区).{0,8}(?:手机|电话)号",
     "如果是注册自己的 Apple 账号，请按 Apple 页面要求提供本人可用的验证方式。"
     "若无法完成验证，请查看 iOS 教程里的其他下载方式或联系 Apple 支持。请勿发送手机号或验证码。"),
    ("网站账号核对", r"(?:网站|官网|网页|本站|注册)(?:登录|注册|的|上|我|我的){0,3}账[户号](?:和?密码|不存在|哪里看|在哪)"
     r"|(?:付费|付款|购买|买了|充值).{0,12}(?:邮箱|账[户号])不存在",
     "网站账号通常是注册邮箱。请核对域名和购买时的邮箱，忘记密码可在原网站登录页重置。若已付款却提示账号不存在，请勿重复注册或购买，请发网站名称和订单号供人工核对。"),
    ("下载账号入口", r"(?<!有)(?:没有|没看到|找不到|看不[见到]|不显示|没显示|哪里看|在哪(?!儿?买)|怎么看).{0,10}" + DOWNLOAD_ACCOUNT
     + "|" + DOWNLOAD_ACCOUNT + r".{0,12}(?:(?:在哪|哪里)(?!儿?买)|看不[见到]|找不到|不显示|没显示|没有了)"
     r"|(?:购买|买了|充值|付费|买套餐|开通).{0,18}(?:显示|看[到见]|提供).{0,8}(?:账号|密码|id)|^苹果商店账号[?。!]*$",
     f"如果您找的是下载用的苹果账号，付费开通套餐后，请登录原网站，刷新首页，下拉打开「使用教程」里的 iOS 教程，刷新教程页面即可查看。{UPDATE_NOTICE}已付费仍看不到，请发网站域名和打码后的页面截图，无需重复购买。"),
    ("邀请返佣", r"邀请.{0,32}(?:充值|金额|奖励|佣金|返利)|返佣|返现",
     "请在原网站的邀请记录中核对订单状态和结算时间。若已确认金额与可用金额不一致，请发网站名称和打码后的记录截图，工作人员会按该站规则核实。"),
    ("续费后流量", r"(?:续费|续完|续期|充值|开通了|刚买|又充|(?:付款|支付|付费)(?:成功|了|后)).{0,28}(?:流量|额度|\d+gb?).{0,16}"
     r"(?:(?:没(?:有)?|未|不)(?:刷新|更新|重置|变|补充|恢复|增加)|用完|还是上个|还是原来|没了|为0)"
     r"|^(?!.*(?:扣款|扣费|订单|到[账帐]|未生效|没生效)).{0,64}(?:又|再次|重新)购?买了.{0,24}"
     r"(?:流量|额度)(?:还|还是|也|仍然)?(?:没(?:有)?|未)(?:刷新|更新|重置|变|恢复|增加)"
     r"|(?:流量|额度).{0,12}(?:续费|续期|充值).{0,8}(?:没(?:有)?|未)(?:重置|恢复|更新|刷新)",
     "请先别重复付款。续费可能只延长有效期，流量按套餐的重置日恢复。请在原网站分别核对订单状态、到期日和下次流量重置日。若已过重置日仍未恢复，或用量明显异常，请发网站名称、订单号和打码后的用量截图供人工核实。"),
    ("付款未生效", r"(?:未|没有?|不)到[账帐](?!号|户)|重复(?:扣款|付款|支付)|(?<!没)(?<!没有)(?<!未)扣[款钱]了"
     r"|(?:续费|续期|支付|付款|充值)(?:了|成功了?|完成)(?:套餐|会员)?[,。]?(?:还是|依然|仍然|仍)(?:提示|显示)?(?:已)?(?:过期|到期)"
     r"|(?:付款|付费|支付|续费|续完|充值|充了|交了|已买|买了|购买|缴费).{0,35}"
     r"(?:(?:没有?|未)(?:生效|更新|开通|变化|刷新|显示|自动展期|到账|延长|加上|加回)|还(?:没|未)(?!过期|到期|有?成功)|依旧|无效|"
     r"(?:多久|什么时候|多少分钟|几分钟|何时).{0,4}到[账帐]|到期日还是|还是显示)",
     "请先不要重复付款。请用付款时的邮箱登录原网站，核对订单状态、套餐到期日和流量重置日。若已扣款但权益未更新，请发网站域名、订单号、付款时间和金额，方便人工核实。截图请遮挡敏感信息。"),
    ("支付失败", r"(?:支付|付款|下单|扫码支付|续费|支付二维码|订单)(?:页面|账户|显示|二维码|一直|总是|提示|码|也|都|已){0,4}(?:失败|不了|异常|失效|过期|扫不出|没[用反])"
     r"|(?:无法|不能|付不了).{0,4}(?:支付|付款|款|续费)"
     r"|(?<!有)(?:没(?:有)?|未)能?(?:支付|付款|续费|购买|充值)成功"
     r"|(?:支付|付款|续费|购买|充值)(?:了?[,。]?(?:但(?:是)?|还|仍然|还是|提示)?(?:没(?:有)?|未|不)成功|失败)",
     "请先查看是否已扣款。已扣款请勿再次支付，发订单号和付款时间给人工核实。未扣款可在原网站订单页刷新支付二维码，或用系统浏览器重新打开支付页。仍失败请发打码后的报错截图。"),
    ("订单凭证", r"发票|开票",
     "能否开票需要按购买网站核实。请提供网站名称和订单号，先不要发送身份证件或银行卡信息。"),
    ("套餐迁移", r"转移|迁移|转套餐|换平台|会员.{0,6}导过来",
     "请先不要重复购买。请提供原网站和目标网站的域名、注册邮箱及原订单号，工作人员会核对剩余权益和迁移条件。不同网站的套餐不一定互通。"),
    ("注销", r"注销(?:账号|账户)?|删除(?:账号|账户)",
     "可以申请注销网站账号，具体条件需要人工核实。请先确认是否还有未使用的套餐或待处理的订单。"
     "如需办理，请说明注册网站并回复「申请注销」。请勿发送密码或验证码。"),
)


PASSWORD = re.compile(r"(?:忘|找回|修改|更改|重置|重制|改一下|改).{0,9}密码|密码.{0,7}(?:忘|重置|修改|改不了|错误|不对|不正确|有误|错了)")
PASSWORD_REJECTED = r"密码(?:一直|有|还是|也|都|是|提示|显示){0,2}(?:错误|不对|不正确|有误|错了?|失效|过期|无效)"
BARE_PASSWORD_ERROR = re.compile(
    r"(?:我|这个|那个|输入|登录|试了|刷新了|一直|还是|又|说|提示|显示|的|,){0,6}"
    r"(?:苹果的?)?(?:(?:账[号户]|id|用户名)(?:或者?|和|的)?)?" + PASSWORD_REJECTED + r"(?:了|怎么办|啊|呀|呢|[。!?,])*"
)
DOWNLOAD_PASSWORD_ERROR = re.compile(
    r"(?:下载(?:用的?)?|教程(?:里(?:面)?|上|中)的?|商店|appstore|提供的|你们给的)"
    r"(?:苹果|apple)?(?:账[号户]|id)?(?:的|和|或)?" + PASSWORD_REJECTED
)
STORE = re.compile(r"苹果的?(?:账号|账户|id|商店)|apple|appstore|外区|美区|非国区|海外账[号户]|共享|小火箭")
LOGIN = re.compile(r"登(?:录|入)?(?:不上|不了|不进|失败|不进去)|(?:不能|无法|没办法)登[录入]|被锁|锁定|被禁用|被冻结|账号异常|账号.{0,6}(?:不能用|用不了|不行)|账[户号]锁了")
WEBSITE_LOGIN = re.compile(
    r"(?<!不是)(?<!并非)(?:网站|官网|网页|新站|旧站|老站)(?:的?账[号户])?(?:一直|还是|仍然)?"
    r"(?:登[录入]?(?:不上|不了|不进|失败)|(?:不能|没法|无法)登录)(?!苹果|apple|appstore|商店|共享|外区|美区)"
    r"|(?:登[录入]?(?:不上|不了|不进)|无法登录)(?:原来?的?|新|旧|老)?(?:网站|官网|网页)"
    r"|(?:网站|官网|网页|新站|旧站|老站|注册邮箱)的?(?:账[号户])?(?:提示|显示|已|被){0,3}(?:锁定|锁了|禁用|冻结)"
)
WEBSITE_LOGIN_REPLY = Reply("网站登录", "请先核对当前网站是否为原注册网站，并检查注册邮箱拼写。忘记密码可在原站登录页重置，收不到邮件请检查垃圾箱。仍无法登录请发网站域名和打码后的报错，勿发送密码或验证码。")
STORE_LOGIN_REPLY = Reply("商店登录", f"如果是教程里的下载账号，请先停止反复登录。{TUTORIAL_STEPS}{UPDATE_NOTICE}{STORE_SAFETY}")
STORE_LOCATION = Reply("商店登录入口", "系统设置和 iCloud 请保留自己的账号。若需要用教程里的共享账号下载，"
                       f"{STORE_SAFETY}如果已经在系统设置中登录了陌生账号，请说明当前提示，不要发送密码。")
STORE_REVIEW = Reply("商店复查", f"请先停止重复登录。{UPDATE_NOTICE}请只发打码后的 App Store 报错，工作人员会核实。请勿发送账号、密码或验证码。", handoff=True)
_PAYMENT_CLAIM = (
    r"(?:已(?:经)?|刚才|刚刚?)(?:购买|买|付[费款钱]?|缴费|支付(?!宝)|充值|续费|续期|到[账帐])(?:成功|完成|过)?了?"
    r"|(?:购买|买(?:套餐)?|付[费款钱]?|缴费|支付|充[值钱]?|续费?|续期|交[钱费]?|到[账帐])(?:成功了?|完成了?|(?:完|过|好)?了)"
    r"|(?:今天|昨天|昨日|前天|刚才)(?:才|刚)?(?:购买|买|付款|付费|续费|充值)的"
)
# "购买后" can qualify a fault without establishing that the next message
# concerns a paid account. Carry only explicit claims across subsequent turns.
PAID = re.compile(_PAYMENT_CLAIM + r"|已购|付完|(?:购买|付款|支付|缴费|续费|充值)(?:之?后|以后)|还没过期|没到期|未到期")
_PAYMENT_EVENT = re.compile(_PAYMENT_CLAIM + r"|已(?:经)?扣款|扣款了|(?:套餐|会员|订阅)(?:还)?(?:没(?:有)?|未)(?:到期|过期)")
REMAINING_TERM = re.compile(r"(?:套餐|会员|年费|年卡|月卡|订阅).{0,8}(?:还有|还剩|剩余)[一二两三四五六七八九十百半\d]{1,4}个?(?:天|月|年|周)")
CLIENT_INSTALLED = re.compile(
    r"(?:下载|安装|装)(?:过|好了?|完了?|了)(?:的)?(?:小火箭|shadowrocket|clash|客户端|软件|app)"
    r"|(?:小火箭|shadowrocket|clash|客户端|软件|app).{0,7}(?:下好了|下载过|装过|装好了|还在|已经有了)"
    r"|(?:手机里有|已经有|之前用的|以前用的)(?:小火箭|shadowrocket|clash|客户端)"
)
REIMPORT = Reply(
    "更新订阅",
    "原来的客户端还在就不用重新下载。请登录原购买网站，打开「使用教程」，选对应设备，"
    "按教程最后一步重新导入订阅，再回到客户端更新节点、选择节点连接。请勿发送订阅链接或二维码。"
)
IMPORT_CONNECTION = Reply(
    "导入后连接", "请在客户端确认选中刚导入的订阅，再看节点列表。有节点时先测试延迟，选有数值的节点连接。"
    "如果列表为空、全部超时或显示已连接却不能上网，请告诉我是哪一种情况，截图请遮挡订阅地址和二维码。"
)
FOLLOW_UP = re.compile(r"(?:还是|仍然|依然|也|都|试过了[,.，。]?)(?:不行|不可以|不[能好]用|没用|用不了|连不上|登不上|不成功|没反应)|全都试过了")
THANKS = re.compile(r"(?:好[的嘞了]?|嗯|行|收到|知道了|明白了|谢谢[你您]?|多谢|辛苦了|已经好了|解决了|可以了|我试试|我试一下|不用了|[,.。!~])+")
APPLE_TOPICS = {"苹果账号", "下载账号入口", "购买后查看", "开通前查看", "账号切换", "下载方式核对",
                "商店登录", "账号更新时间", "苹果下载条件", "商店加载", "商店登录入口", "商店报错确认"}
PAYMENT_TOPICS = {"支付失败", "付款未生效", "已购买", "购买后核对", "未扣款", "续费后流量", "订单澄清"}
NETWORK_TOPICS = {"连接故障", "导入失败", "速度与选线", "延迟读数", "网络中断", "网络切换", "订阅操作", "连接确认", "卡",
                  "更新订阅", "人工网络排查", "网络信息补充", "用不了", "部分线路异常", "校园网络",
                  "已连接无法访问", "人工待客户端截图", "客户端截图", "网络对照结果", "导入步骤", "教程位置", "单一网络排查",
                  "迁移后导入", "导入后连接", "导入未跳转", "排查结果确认", "连接加载", "超时位置",
                  "应用对比", "网络变化", "线路范围", "网页访问排查", "热点导入", "人工指导系统代理"}
SINGLE_NETWORK = re.compile(
    r"(?:没有?|找不到)(?:别的|其[他它]的?|另外的?|第二[个种])(?:可用的?)?(?:wi[-‐]?fi|无线网|网络|宽带|热点)"
    r"|(?:只有|只能用|就(?=这|[一1]))(?:这|那)?(?:[一1]?[个种条])?(?:wi[-‐]?fi|无线网|网络|宽带|手机流量|(?:手机)?热点)"
    r"(?!不行|不能|无法|用不了|连不上|有问题|异常|超时|正常|能用|可以用)"
)
HIGH_LATENCY = re.compile(
    r"(?:延迟|延时|ping)(?:有点儿?|有些|很|太|好|挺|特别|非常|比较|相当|普遍|都|一直|怎么|这么|那么|也|偏|越来越){0,4}"
    r"(?:高|大(?!概|约)|厉害|严重|离谱|长)"
)
SPEED_REPLY = Reply(
    "速度与选线", "请在客户端更新订阅并测试延迟，选两三个延迟较低的节点，分别连接后打开同一页面。"
    "若都很慢，请只补充尚未提供的时段、地区、网络运营商和节点名称。截图请遮挡账号、订阅地址和二维码。"
)
NETWORK_REVIEW = Reply(
    "网络复查", "不用重复切换网络。请告诉我上一步试了什么，现在是导入报错、无法连接，还是连接后很慢？"
    "请只补充尚未提供的客户端名称和打码后的报错，工作人员会继续核实。请遮挡账号、订阅地址和二维码。", handoff=True
)
SCREENSHOT_QUESTION = re.compile(
    r"(?:请问|那)?(?:要|需要|我|让我|给你|要我|应该)?(?:截|截图|截屏|拍|发)(?:个|一下)?"
    r"(?:哪个|什么|哪里|哪儿|哪一[张个]|哪张|哪部分|哪一页)的?(?:界面|页面|图|截图|屏幕|位置)?"
    r"|(?:怎么|如何|在哪里|在哪|哪里)(?:截[图屏]|发截图)|(?:截[图屏]|拍照)给你吗"
)


def network_resolved(text):
    """Recognize an affirmative outcome after retrying, excluding questions and negation."""
    if re.search(r"[?]|如果|是不是|是否|没|未|不|怎么|能否|如何", text):
        return False
    short = text.strip("啊呀呢哦。!,…")
    if re.fullmatch(r"我?(?:已经|已)?(?:改成|换成|切到|切换到|用)了?规则(?:模式)?(?:了|后)?[,。]?"
                    r"(?:就|已经)?(?:能用了|正常了|好了|恢复了)(?:,?谢谢)?", short):
        return True
    return bool(re.search(r"wi[-‐]?fi|热点|宽带|校园网|换网|节点|重新导入", short)
                and re.search(r"(?:都试过了?|换了|切换|试了|重新导入).{0,22}"
                              r"(?:已解决|解决了|能用了|恢复正常|正常了|可以用?了|好了)(?:,?谢谢)?$", short))


def network_dialogue_reply(text, previous):
    short = text.strip("啊呀呢哦。!?,…")
    if previous in NETWORK_TOPICS and re.fullmatch(
        r"(?:请问)?还?有(?:没有)?(?:其他|其它|别的)(?:办法|方法|方式)(?:可以|能)?(?:尝试)?解决吗?", short
    ):
        return Reply("网络复查", "我会请工作人员结合前面的测试结果核实还有哪些办法。"
                     "已试过的线路和已提供的网络信息不用重复发送。", handoff=True)
    if re.fullmatch(r"(?:(?:你好|您好|请问)[,。!~]*){0,2}(?:那|那么)?还?有(?:没有)?"
                    r"(?:其[他它]的?|别的)解决(?:方案|办法|方法|方式)(?:吗|嘛|么|没有)?", short):
        if previous in {"人工网络排查", "单一网络排查", "网络切换", "网络对照结果", "导入失败", "连接故障", "网络中断", "校园网络"}:
            return NETWORK_REVIEW
        return Reply("跟进核实", "请问上一步尝试了什么，现在卡在哪一步，或看到了什么报错？"
                     "已提供的资料无需重发，工作人员会结合上文继续跟进。请勿发送密码、验证码或订阅链接。", handoff=True)
    # A successful retry should not trigger another checklist or handoff.
    if ("?" not in text and previous in NETWORK_TOPICS
            and re.fullmatch(r"(?:(?:你好|您好|谢谢|好的)[,。!]*){0,2}我?已(?:经)?解决了?(?:,?谢谢)?", short)):
        return Reply("确认或致谢", None, silent=True)
    if network_resolved(text):
        return Reply("确认或致谢", None, silent=True)
    if previous == "单一网络排查" and re.fullmatch(
        r"(?:我|已经|刚才|都|全|也|这些|还是|仍然|重新导入|导入|更新订阅|测速){0,4}"
        r"(?:试过了?|试了|失败|导入不了|没有节点|超时|连接?不上|不行|没用)", short
    ):
        return NETWORK_REVIEW
    if SINGLE_NETWORK.search(text) or (previous in NETWORK_TOPICS and re.fullmatch(
        r"(?:我这边|我|现在)?没有?(?:手机)?热点了?", short
    )):
        if re.search(r"(?:导入|更新|测试|测速|试了|试过).{0,12}(?:不行|没用|失败|超时|连接?不上|用不了)|(?:都|已经)试过了", text):
            return NETWORK_REVIEW
        return Reply("单一网络排查", "不用找其他网络。先断开客户端，用当前网络打开普通网页和原网站。"
                     "若都能打开，请按设备教程最后一步重新导入订阅，更新后测试两个节点的延迟。"
                     "若已经试过仍失败，请发客户端名称和打码后的报错，工作人员会继续核实。请遮挡订阅地址和二维码。")
    if re.search(r"(?:没有|没插)电话卡.{0,6}(?:用吗|可以)", text):
        return Reply("网络切换", "没有电话卡也可以通过 Wi-Fi 上网。请先确认普通网页能打开，再按设备教程导入订阅，选择节点连接。")
    return None


def follow_up(text, topic, recent_image):
    """Use short answers to a previous question without retaining the chat text."""
    short = text.strip("啊呀呢哦。!?,…")
    if recent_image and re.fullmatch(
        r"(?:你好|您好|请问)?(?:这个|这样|是这样吗|就是这样|如图|这是怎么了|这是什么意思|"
        r"这是什么情况|什么情况|这个怎么办|你看下|你看看|怎么回事|显示这个|就显示这样|过一段时间就这样|"
        r"打开就这样|提示这个|帮忙看下这样对不对|应该选哪个|需要点哪里|是?这个吗|是?这张吗|这样截对吗|"
        r"图片发了|截图发了|看得到图吗|看的到图片吧|能看到吗)[?]*|[?]+", text.rstrip("。!")
    ):
        return Reply("截图核实", "已收到截图，我会请工作人员结合前面的消息核实。请勿补发密码、验证码或订阅链接。", handoff=True)

    if topic in NETWORK_TOPICS and SCREENSHOT_QUESTION.fullmatch(short):
        return Reply("客户端截图", "请打开客户端，截取显示连接状态、节点列表和延迟数字的页面。有报错时保留提示文字，发送前请遮挡账号、订阅地址和二维码。")
    if topic in {"下载安装", "下载受阻", "下载后操作", "客户端选择", "下载页面"} and re.fullmatch(
        r"(?:我|一|点了?|一点击|点击|每次){0,3}下载(?:了|后|以后)?(?:就|都是|还是|一直|是|跳到|跳转到|出现|显示){1,4}"
        r"(?:这[个种样]?|那[个种样]?)(?:页面|界面|网页|提示)?", short
    ):
        if topic == "下载页面":
            return Reply("下载复查", "先不要重复下载。请只补充设备系统和打码后的页面提示，工作人员会核实下载入口。请遮挡账号和完整链接。", handoff=True)
        return Reply("下载页面", "请用系统浏览器打开已核对的原网站，进入对应系统的「使用教程」再点下载，看看浏览器的下载列表有没有新文件。"
                     "若提示安全风险请先停下，保留安全防护，发打码后的提示供核实。")
    if topic in {"更新订阅", "已购买", "恢复客户端", "导入步骤", "开通与导入", "教程位置", "人工网络排查",
                 "迁移后导入", "人工已迁移", "人工指导导入", "导入未跳转"}:
        if re.fullmatch(r"(?:请问|那|我)?(?:找不到|没看到|没有|在哪看)?(?:使用)?教程(?:的)?(?:最后一步|在哪(?:里|儿)?|哪里看|找不到)?"
                        r"|(?:我)?(?:找不到|没看到|没有)最后一步|最后一步在哪(?:里|儿)?", short):
            site = "新站" if topic in {"迁移后导入", "人工已迁移"} else "原购买网站"
            return Reply("教程位置", f"请在{site}登录后下拉首页，打开「使用教程」，进入对应设备的教程并滑到末尾。若没有对应的导入按钮，请告诉我设备系统和客户端名称。")
        if re.fullmatch(r"(?:请问|那|我|那我)?(?:在)?(?:哪儿?|哪里|怎么|如何|怎样)(?:可以|能|操作|手动)?(?:重新|一键)?"
                        r"(?:导入|添加|更新|刷新)(?:订阅|节点|配置|节点列表|配置文件)?|(?:订阅|节点|配置)(?:要)?(?:在哪里|在哪|怎么)(?:重新)?(?:导入|更新|添加)", short):
            site = "新站" if topic in {"迁移后导入", "人工已迁移"} else "原网站"
            return Reply("导入步骤", f"在{site}的设备教程最后一步点「一键导入」，确认打开客户端。若没有跳转，可复制订阅地址，回到客户端的订阅或配置页面选择从剪贴板导入，再更新节点列表。请勿把订阅地址发到聊天里。")
        if re.search(r"(?:导入|更新|刷新)(?:订阅|节点|配置)?(?:以后|后|过了|了)[,。]?(?:还|仍|依旧|依然|也)", short) and re.search(
            r"不行|没用|不能用|用不了|连接?不上|超时|失败|不能连接|没反应|没(?:有)?网", short
        ):
            return Reply("导入后复查", "您已经试过了，先不用重复操作。请发打码后的节点列表和报错，工作人员会核对订阅是否生效。请遮挡账号、订阅地址和二维码。", handoff=True)
    if topic in {"微信内打开", "人工浏览器排查"} and re.search(
        r"(?:换了?|用|已经在|改用).{0,6}(?:浏览器|safari|chrome).{0,10}(?:不行|没用|打不开|没反应|登不上|登录不了|失败)", short
    ):
        return Reply("浏览器复查", "已换过浏览器就不用再重复操作。请发网站域名、浏览器名称和打码后的报错，工作人员会继续核实。不要发送带登录信息的完整链接。", handoff=True)
    if topic in APPLE_TOPICS:
        if re.fullmatch(r"(?:是|是不是|需要)?(?:先)?(?:充值|付费|付款|购买|买套餐)(?:之?后|了)?才(?:可以|能)?看(?:到|见)(?:账号|密码|id)?吗?", short):
            return Reply("开通前查看", f"{TUTORIAL_STEPS}{UPDATE_NOTICE}已付费无需再次付款。")
        if re.fullmatch(
            r"(?:那|请问)?(?:苹果账号|苹果id|appleid|账号|密码|它)?(?:每隔?|隔)?(?:多久|多长时间|什么时候|几分钟)"
            r"(?:会|才)?(?:自动)?(?:换|更新|刷新|更换)(?:一次|的|吗)?", short
        ):
            return Reply("账号更新时间", f"{UPDATE_NOTICE}付费开通套餐后，刷新原网站的 iOS 教程页面即可查看最新账号。")
        if re.fullmatch(r"(?:我)?(?:还没|没|还没有|没有)(?:买|购买|开通|付款|付费|支付)?(?:过|套餐|会员)?", short):
            return Reply("开通前查看", f"请先确认套餐支持您的设备。{TUTORIAL_STEPS}{UPDATE_NOTICE}")
        if re.fullmatch(r"(?:我)?(?:已经|刚刚?|已)?(?:买|购买|付费|付款|支付|开通|续费|充值)(?:了|过)?(?:套餐|会员)?了?", short):
            return Reply("购买后查看", f"已付费无需重复购买。请核对登录邮箱和订单邮箱是否一致，再刷新原网站「使用教程」里的 iOS 教程页面。{UPDATE_NOTICE}若订单已生效但仍看不到账号，请发网站域名和打码后的教程截图。")
        # References to another missing object are not failed account lookups.
        if re.search(r"节点|订阅|线路|流量|订单|配置|余额|套餐|网络|服务器", short) and not matches_apple_request(short):
            return None
        if (topic == "下载方式核对"
                and re.search(r"(?:担心|害怕|我怕|还没换|还没试|没有试|没试过).{0,14}(?:登录?不(?:上|了|进去)|无法登录|登录失败)", short)):
            return Reply("商店登录", "先不用反复尝试。若 App Store 已有报错，请只说明提示文字，"
                         "不用更换更多账号，也不要发密码或验证码。")
        if (re.search(r"登录|登不上|登不进去|验证失败|锁定|禁用", short)
                and not re.search(r"如果|要是|万一|假如|是否|会不会|[?]", text)
                and re.search(r"(?:[,。]|但是|不过)(?:但(?:是)?|不过|现在|后来|最后|已经?|又|就){0,4}"
                              r"(?:恢复正常|正常|好|能登录|可以登录|登录成功|解决|没问题)了?(?:,?谢谢)?$", short)):
            return Reply("确认或致谢", None, silent=True)
        if re.search(r"(?:还是|仍然|依然|刷新.{0,8})(?:没有|没看到|没找到|看不到|找不到|不显示|没显示|没更新|没有更新)|还找不到|刷新了?也?没[有变]", short):
            return Reply("账号入口核实", "请先别重复购买。请发原网站域名和打码后的教程页面截图，工作人员会核对订单生效情况和账号入口。请遮挡账号、密码和订阅地址。", handoff=True)
        if (not re.search(r"个人|自己|兑换码|不是|并非|会不会|是不是", short)
                and re.search(r"(?:几个|两个|多个|全部|全都|每个).{0,12}(?:无法登录|登不|锁定|禁用|用不了|验证失败"
                              r"|都试.{0,12}(?:不行|没用|失败|登录?不|报错|转圈))"
                              r"|(?:还是|仍然).{0,6}(?:验证失败|被锁定|登不上|禁用)", short)):
            return STORE_REVIEW

    if topic in PAYMENT_TOPICS:
        if re.fullmatch(r"(?:我|已经?|刚刚?)?(?:重新)?刷新(?:了|过|后|以后){1,2}(?:也|还|还是|仍然|依旧)?(?:没有|看不到|没显示|没变化)", short):
            return Reply("付款后复查", "已经刷新过就不用重复操作了。请告诉我当前页面名称和仍未显示的内容，"
                         "工作人员会核对订单和页面状态。请勿重复付款，截图请遮挡账号和支付信息。", handoff=True)
        if re.fullmatch(r"(?:还)?(?:没|没有|未)扣[款钱]了?", short):
            return Reply("未扣款", "请在原网站确认订单仍待支付，再从订单详情重新打开支付页面。若后来出现扣款，请停止支付并让人工核实订单。")
        if re.fullmatch(r"(?:我)?(?:已经|已|刚刚?)?(?:扣[款钱]了?|付[款钱]了|付过了)|"
                        r"(?:(?:我?(?:的?这笔|的)?(?:订单(?:显示)?)?(?:已经|已|刚刚?)?"
                        r"(?:付款|付费|支付|续费|充值|扣款)(?:过了?|成功了?|了|后)?|钱(?:已经|已)?扣了),?)?"
                        r"(?:我?(?:已经|都)?等了?)?(?:[一二两三四五六七八九十半\d]+个?(?:分钟|小时|天)了?,?)?"
                        r"(?:但是?|可是|不过)?(?:会员|套餐|(?:我?这笔|我的)?订单)?(?:怎么|为什么)?(?:还是|仍然|仍|到现在还|还|一直)?"
                        r"(?:没有?|未)(?:更新|生效|到[账帐]|开通)", short):
            return Reply("到账核实", "请勿重复支付。请发原网站域名、订单号、支付时间和金额，工作人员会核对订单。支付截图请遮挡姓名、卡号和验证码。", handoff=True)
    if topic == "续费后流量" and re.fullmatch(
        r"(?:我|我的|套餐|会员|还){0,4}没(?:有)?(?:过期|到期)[啊呀呢,。]*"
        r"我?刚刚?(?:充值|续费|续期|付费|买)(?:了|的|过){0,2}", short
    ):
        return Reply("用量核实", "先不要重复付款。我会请工作人员对照新订单的生效时间、套餐到期日和流量重置日核实额度。"
                     "请只补充还没提供的购买站点和订单号，不用发送完整付款凭证。", handoff=True)
    if topic == "续费后流量" and re.search(r"已过重置日|(?:重置日|流量|额度).{0,12}(?:没变|未更新|没恢复|没刷新)", short):
        return Reply("用量核实", "请先不要重复续费。工作人员会核对重置日期和用量，已经提交的资料无需重发。", handoff=True)
    if topic == "人工优惠说明" and re.fullmatch(r"不是有这个吗|不是有活动吗|那这个是什么|这个怎么算|那返现呢", short):
        return Reply("优惠与邀请", "优惠码用于下单时抵扣，邀请奖励需在邀请记录里核对，两者可能不同。请确认您看到的是订单折扣还是邀请返现，具体以原网站当前规则为准。")
    if topic == "应用访问" and re.fullmatch(r"(?:那|如果|那如果)(?:用|换成|使用)?(?:claude|gemini|gpt|chatgpt|openai)", short):
        return Reply("应用对比", "不同应用的账号要求和可用地区可能不同，一个能打开不代表另一个也可以。请按该应用的官方要求核对。若只有它出现报错，请发打码后的提示。")
    if topic in {"套餐迁移", "人工待迁移"}:
        progress = migration_follow_up(text)
        if progress:
            return progress
    if (topic in {"套餐迁移", "人工待迁移"} and short in {"在", "在吗"}) or (
        topic in {"人工跟进", "人工已指导", "人工待客户端截图", "订单凭证", "套餐迁移", "人工待迁移"}
        and re.fullmatch(r"(?:我)?(?:刚刚?|已经|上面)?发(?:给你)?了|(?:您|你)看到了吗", short)
    ):
        return Reply("进度核实", "我会请工作人员查看前面的消息和处理进度。已发过的资料无需重发，请勿补发密码或验证码。", handoff=True)

    if topic == "登录排查":
        if re.fullmatch(r"(?:是)?(?:个人|我?自己|我)的?(?:苹果|apple|appstore)(?:账[号户]|id)?", short):
            return Reply("个人苹果账号", PERSONAL_APPLE_HELP)
        if re.fullmatch(r"(?:是)?(?:教程(?:里(?:面)?|上|中)?|下载|共享|appstore|商店)(?:用的?|的)?(?:账[号户]|id)?", short):
            return STORE_LOGIN_REPLY
    if topic in {"验证码", "验证码来源", "登录排查", "商店验证提示", "登录异常", "账号确认", "登录状态核对", "商店退出", "密码查询"}:
        if re.fullmatch(r"(?:是|登录)?(?:官网|网站|邮箱|网页)(?:的|登录|验证|收不到)?", short):
            return WEBSITE_LOGIN_REPLY
        if re.fullmatch(r"(?:是|登录)?(?:苹果|苹果商店|appstore|商店|小火箭)(?:的|登录|验证)?", short):
            return Reply("商店验证", "如果 App Store 要求验证不属于您的手机号，请取消操作，不要向任何人索取或发送验证码。请确认只在商店登录，若仍有提示，请发打码截图供人工核实。")
    if topic in NETWORK_TOPICS and re.search(r"直连.{0,8}发不出去|(?:hy2?|h2)也一样|(?:校园网|代理).{0,12}都试了", short):
        return Reply("网络复查", "我会请工作人员核对线路。请补充异常开始时间和当前节点名，如果已经发过就不用重发。截图请遮挡订阅信息。", handoff=True)
    if topic in NETWORK_TOPICS and re.fullmatch(
        r"(?:我|我这边)?(?:现在|已经|刚才)?(?:是|连的|换成|换了|用的是|用的|在用|用)?(?:手机|自己的|家里|家用)?"
        r"(?:热点|wi-?fi|无线网|流量|宽带)(?:来弄了|试过了|了)?", short
    ):
        return Reply("网络对照结果", "这次测试能正常连接吗？请告诉我同一设备、同一节点在两种网络下的结果，例如一边正常、另一边超时。已试过的步骤无需重复。")
    if topic in NETWORK_TOPICS and re.search(
        r"(?:换过|试过|切过|换了|更新了|重新导入|更新订阅(?!失败|超时)|更新也|换热点|换网络|试了|重启|重装).{0,14}"
        r"(?:不行|没用|连不上|连接不上|超时|失败|用不了|不能用|没反应|没恢复|没(?:有)?网|无法访问|无法连接)", short
    ):
        clarification = network_test_clarification(short)
        if clarification:
            return clarification
        if not _RECOVERED.search(short):
            return Reply("排查后仍失败", "不用重复操作。请只补充尚未提供的设备系统、客户端名称和最新报错，工作人员会结合前面的记录核实。截图请遮挡订阅链接和二维码。", handoff=True)
    return None


def network_test_clarification(text):
    """A suggested or declined test is not a failed test, even during cooldown."""
    if _POSSIBLE_ONLY.search(text) or re.search(
        r"(?:没(?:有)?|尚?未)(?:再|去)?(?:换|切换|重启|重装|重新导入|更新|操作|照做|尝试)"
        r"|会不会|^(?:是不是|是否|打算|准备|要不要)"
        r"|(?:连接?不上|无法连接|超时|失败|用不了|不行|没用)吗[?。!]*$", text
    ):
        return Reply("排查结果确认", "请告诉我当前卡在更新订阅、节点测速还是连接这一步，以及客户端显示的提示。"
                     "已经试过的操作不用重复，截图请遮挡账号、订阅地址和二维码。")
    if re.search(r"[,。](?:但(?:是)?|不过)?(?:现在|后来|最后|已经|刚刚?)(?:已经?|又)?"
                 r"(?:正常了|好了|恢复了|恢复正常了?|能用了|可以用了|解决了)(?:,?谢谢)?[。!]*$", text):
        return Reply("确认或致谢", None, silent=True)
    return None


SECRET_VALUE = re.compile(
    # compact() has already removed spaces and line breaks, including those
    # separating a label from a pasted value. Require an actual value.
    r"(?:密码|口令|验证码|校验码|安全码|验证短信|密钥|(?<![a-z])(?:password|passcode|otp))"
    r"(?:(?:[:=是为]+[!-~]{3,})|(?=[!-~]{3,})[!-~]*[a-z0-9])"
)
PRIVATE_LINK = re.compile(
    r"(?:[?&#]|%3f|%26)(?:token|access_token|(?:api_?)?key|auth|secret|password|reset_token)(?:=|%3d)[a-z0-9_%.-]+"
    r"|https?://[^\s?#]+/(?:reset|reset-password|verify)[?][!-~]*code=[a-z0-9_-]+"
    r"|https?://[^\s/?#]+/(?:api/v\d+/client/)?(?:subscribe|sub|link|reset-password)/[a-z0-9_-]{8,}"
    r"|(?:ss|ssr|vmess|vless|trojan|hysteria2?|clash|sing-box)://[!-~]+"
)
EMAIL_AND_SECRET = re.compile(
    r"@[a-z0-9.-]{1,253}\.[a-z]{2,}(?:\s*[,;:\n]\s*|[ \t]+(?=[!-~]*\d))(?!https?://)"
    # A follow-up question on another line must not unmask a pasted credential.
    r"(?:[!-~]{4,128}\s*$|(?=[!-~]*\d)(?=[!-~]*[!#$%&*+?@^~])[!-~]{4,128}[ \t]*\r?\n)"
)


def _without_declined_staff_requests(text):
    return re.sub(r"(?:不用|不必|不要|不需要|不想要?|(?<!是)不是(?:要|来)?|无需|别)(?:再|给我|帮我){0,2}"
                  r"(?:找|转接?(?:到|给)?|叫|联系|请)?(?:人工|真人)(?:客服)?", "", text)


_STAFF_NUDGE = re.compile(r"人呢|没人回|有人回复吗|回复.{0,4}慢|回复一下|尽快回复|一个回复也没有")
_PRIVATE_STAFF_REQUEST = re.compile(
    r"(?:转接?(?:到|给)?|联系|找|请|叫|换|让|要|来|有(?:没有)?)(?:给我|帮我|一下|位|个|一位|一个)?"
    r"(?:人工|真人)(?!智能|验证(?!码)|审核|认证)"
    r"|(?:^|[。!?,;:\d])(?:人工|真人)(?:客服)?(?=$|[。!?,;:]|吗|呢|在吗|在不在|验证码|密码|请|帮)"
)


def private_reply(text):
    """Redaction always wins. An explicit request still pauses the bot without a reply."""
    remaining = _without_declined_staff_requests(text)
    requested = _PRIVATE_STAFF_REQUEST.search(remaining) or (remaining == text and _STAFF_NUDGE.search(text))
    return Reply("敏感资料", None, silent=True, handoff=bool(requested))


def detail_only(text, previous, original):
    """A contact, order number or pasted secret by itself is not a new question."""
    if (SECRET_VALUE.search(text) or PRIVATE_LINK.search(text)
            or (previous == "人工密码核实" and re.fullmatch(
                r"(?:麻烦|请|帮我|把|新?密码|改成|改为|设成|设置成|设置为|就用|换成|用这个|[:=]){0,7}[!-~]{4,128}(?:吧|可以吗|谢谢)?", text))
            or (previous in {"验证码", "商店验证", "商店验证提示", "系统验证确认", "网站登录", "商店报错确认", "登录状态核对"}
                and re.fullmatch(r"\d{4,8}", text))):
        return private_reply(text)
    if re.fullmatch(r"\d{4,}", text):
        return Reply("资料补充", None, silent=True)
    if "@" not in text and "://" not in text:
        return None
    if "@" in text:
        # compact() joins an ASCII label or a second line onto the email.
        # Inspect the original field boundaries before classifying it as contact info.
        fields = normalize("NFKC", original).casefold()
        if EMAIL_AND_SECRET.search(fields):
            return private_reply(text)
        # A reset value can itself resemble an email. Don't infer a reset or echo either field.
        if re.fullmatch(r"[!-~]{1,128}@[!-~]{1,128}[,。]?(?:我的?)?(?:账[户号]|邮箱)(?:是|为|:)?"
                        r"[!-~]{1,128}@[!-~]{1,128}[。!]*", text):
            return private_reply(text)
        if re.search(r"apple\s*id\s+\S+@", fields):
            return None
    remainder, count = re.subn(r"https?://[!-~]+|[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,253}\.[a-z]{2,}", "", text)
    if count and "@" in text:
        remainder = re.sub(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}(?=账号|邮箱|账户)", "", remainder)
    if count and re.fullmatch(r"[,;:]+[!-~]{4,}", remainder):
        return private_reply(text)
    if count and "@" in text and re.fullmatch(r"(?:一样的?|还是同一个|没有变|没变)[。!]*", remainder):
        return Reply("资料补充", None, silent=True)
    if count and re.fullmatch(r"(?:我的?|注册|邮箱|账号|账户|网址|链接|是|为|和|谢谢|[,.:;!。]){0,16}", remainder):
        return Reply("资料补充", None, silent=True)
    return None


def registration_confirmed(short):
    return short in {"已注册", "已经注册", "注册完成", "注册成功", "新站注册好了"} or re.fullmatch(
        r"(?:我)?(?:现在|刚刚?|已经|已)?(?:在.{1,12})?(?:重新)?注册(?:成功)?(?:了|过|好啦|好了|啦|guo)"
        r"(?:,?[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})?", short
    )


def migration_follow_up(text):
    short = re.sub(r"^(?:你好|您好|请问)[,。!]*", "", text).strip("。!?~…,.啊呀呢哦")
    # A request to transfer after registration is a status update, even when
    # the last clause by itself looks like a new migration request.
    confirmation = re.sub(
        r",?(?:麻烦|请|可以|现在|能){0,2}(?:帮我|给我)?(?:转移|迁移)(?:一下|套餐|会员|了|吗|嘛|吧){0,3}$", "", short
    )
    if re.search(r"(?:未|没|没有|还没|不想|无法|不能|不用).{0,4}(?:注册|转移|迁移)", short):
        return None
    if (registration_confirmed(confirmation) or short in {"可以了吗", "转好了吗", "已经好了吗"}
            or re.fullmatch(r"我?(?:刚刚?|已经|已)?(?:新网?站)?注册(?:完了?|好了|了新网?站)", confirmation)):
        return Reply("迁移核实", "我会请工作人员核对新站注册和原套餐的迁移进度。先不用再次购买。收到迁移完成的确认后，再按新站教程重新导入订阅。", handoff=True)
    return None


def after_transfer(text, previous):
    """Keep a confirmed move distinct from a request to move a subscription."""
    short = re.sub(r"^(?:你好|您好|请问)[,。!]*", "", text).strip("。!?~…,.啊呀呢哦")
    explicit = re.search(r"(?:转移|迁移)(?:完成|好了?|了)?(?:之?后|以后|到新站后)|(?:已(?:经)?|刚)(?:转移|迁移)(?:了|完成)", short)
    if not explicit and previous not in {"人工已迁移", "迁移后导入"}:
        return None
    if re.search(r"(?:没(?:有)?|未|不想|无法|不能|还要|想再|重新)(?:完成)?(?:转移|迁移)|"
                 r"(?:转移|迁移)(?:成功了吗|好了吗|失败)|密码|苹果账号|验证码|退款|付款|订单", short):
        return None
    # The website plan and the subscription inside the app are distinct.
    # A bare "没有" could answer either half of the follow-up question.
    missing_plan = (
        r"(?:(?:没有?|没显示|没看到|没找到|看不到|找不到)(?:有效的?|购买)?套餐"
        r"|套餐(?:没了|是空的|不显示)|还要购买|显示未购买)"
    )
    result = short[explicit.end():].lstrip(",。") if explicit else short
    if (re.search(r"新网?站(?:我|登录后|上|也|里|页面|现在|提示|显示|说|还是?|仍然|,){0,5}" + missing_plan, short)
            or (previous == "迁移后导入" or explicit) and re.fullmatch(
                r"(?:我|还是?|仍然|现在|这边|页面|显示|提示){0,4}" + missing_plan + r"了?(?:,?怎么办)?", result
            )):
        if re.search(r"如果|若|要是|假如|万一|是否|会不会|不是|并非|可以买|吗$", short):
            return Reply("迁移后导入", "请以新站套餐页为准。如果迁移已完成但页面确实没有套餐，"
                         "先不要重复购买，请说明页面提示。若套餐已显示，只需核对客户端的新订阅。")
        if re.search(r"(?:现在|后来|已经?|刚刚?)(?:又|已)?(?:恢复|好|有套餐|能看到|正常)了?(?:,?谢谢)?$", short):
            return Reply("确认或致谢", None, silent=True)
        return Reply("迁移后核实", "请先不要重新购买。工作人员会核对新站账号和套餐状态。请只补充新站域名和打码后的套餐页，已提供的资料无需重发。", handoff=True)
    if previous == "迁移后导入":
        if short in {"没有", "看不到", "没看到", "我没看到", "没出现", "没有了"}:
            return Reply("迁移后导入", "看不到的是新站套餐，还是客户端里的新订阅？"
                         "请回复「没有套餐」或「没有订阅」，先不要重复购买。")
        if re.fullmatch(r"(?:新网?站)?(?:有(?:有效)?套餐|套餐已生效|能看到套餐)了?", short):
            return Reply("迁移后导入", "请看客户端订阅列表里有没有新站的配置。如果有，请先选中新配置并更新节点。"
                         "如果没有，请回复「没有订阅」。")
        if re.fullmatch(r"(?:新网?站)?(?:(?:有套餐|套餐已生效)[,。]?(?:但是?|可是|却)?)?"
                        r"(?:客户端里?)?(?:没有?|没看到|看不到|找不到)新?订阅了?", short):
            return Reply("迁移后导入", "若新站套餐已生效，请从新站对应设备的教程最后一步导入新订阅。"
                         "若已经导入，请告诉我是否跳转到客户端、是否有报错，不要发送订阅地址。")
    failure = r"(?:不行|没用|不能用|用不了|不稳定|无法使用|没网|连接?不上|无法连接|超时|没节点|失败)了?"
    if previous == "迁移后导入" and re.fullmatch(r"(?:我|已经|都|试过了|还|还是|仍然|又|也|一直|重新导入了){0,5}" + failure, short):
        return Reply("网络复查", "我会请工作人员核实迁移后的使用问题。请只补充新站是否显示套餐，"
                     "以及导入或连接时的报错。已提供的资料不用重发，请勿发送订阅地址。", handoff=True)
    if re.search(r"(?:导入|更新)(?:订阅|节点)?(?:过了?|了|成功|完成)[,。]?(?:但|还是|仍然|也|还){0,3}" + failure, short):
        return NETWORK_REVIEW
    if short in {"教程在哪", "找不到教程", "教程在哪里", "哪里看教程"}:
        return Reply("教程位置", "请登录迁入套餐的新站，下拉首页找到「使用教程」，按设备系统打开教程，最后一步是导入新订阅。")
    needs_setup = re.search(r"(?:重新|还要|需要|必须|一定要)(?:再|重新)?(?:下载|安装|登录|导入)|怎么用|怎么操作|下一步", short)
    if ((explicit and (re.search(failure, short) or needs_setup))
            or re.fullmatch(r"(?:我|现在|还是|又|也|一直|仍然|还|怎么|新站|这边){0,5}" + failure, short)
            or re.fullmatch(r"(?:我|那|还|是|是不是|一定|需要|要|必须|得|重新){1,7}(?:下载|安装)(?:软件|客户端|小火箭)?(?:是吗|吗|么)?", short)):
        return Reply("迁移后导入", "请先登录新站确认套餐已生效。原客户端能打开就不用重装，请按新站「使用教程」最后一步重新导入订阅，"
                     "在客户端选中新订阅，更新节点后再连接。如果新站没有套餐，请先别重复购买，告诉我们页面提示即可。")
    return None


def import_progress(text, previous):
    """Distinguish failing to launch the client from failing to connect afterwards."""
    short = re.sub(r"^(?:你好|您好|请问)[,。!]*", "", text).strip("。!?~…,.啊呀呢哦")
    if previous in {"人工指导导入", "导入步骤", "导入未跳转", "导入操作确认", "迁移后导入"}:
        if re.fullmatch(r"我?(?:已经)?(?:点|点击|按)(?:了|过了)", short):
            return Reply("导入操作确认", "点击后有没有自动打开客户端？如果已经打开，请看订阅列表有没有新增配置。")
        if re.fullmatch(r"(?:现在|我|是|一定|必须|要|还要|需要){0,4}(?:下载|安装)(?:软件|客户端)(?:了)?吗", short):
            return Reply("安装后导入", "一键导入需要对应的客户端。先按当前网站的设备教程安装并打开客户端，再点最后一步导入。已有匹配的客户端就不用重复下载。")
    no_launch = r"(?:没(?:有)?(?:任何)?(?:反应|反映|动静|效果|跳转|弹窗)|不跳转|没打开客户端)"
    if (re.search(r"一键导入(?:订阅|节点)?(?:按钮)?(?:后|了|以后|之后)?[,。]?(?:也|还是|一直)?" + no_launch, short)
            or previous in {"人工指导导入", "导入步骤", "导入操作确认", "开通与导入"}
            and re.fullmatch(r"(?:我|点了|点击了|试了|还是|也|一直|但|但是|,){0,5}" + no_launch, short)):
        return Reply("导入未跳转", "先确认已安装教程指定的客户端并能单独打开，再用系统浏览器进入该站教程点「一键导入」。"
                     "若仍不跳转，可按教程复制订阅地址，在客户端从剪贴板导入。请勿把地址或二维码发到聊天里。")
    if previous in {"导入后连接", "导入未跳转"} and re.fullmatch(
        r"(?:我|都|还是|也|一直|全部|仍然|已经|试过了|,){0,5}(?:超时|没反应|不行|失败|用不了|连接?不上|没用|没节点)", short
    ):
        return NETWORK_REVIEW
    if previous == "导入状态核对" and re.fullmatch(r"(?:已|已经|我|有|能|可以)?(?:有节点了?|看[见到]节点了?|导入成功了?)", short):
        return IMPORT_CONNECTION
    if re.search(r"(?:没有?|未|无法|不|没能)(?:成功)?导入|导入.{0,6}(?:失败|不成功)|重新导入|无法更新|更新失败", short):
        return None
    if re.search(r"不能用|不能使用|用不了|不行|无法使用|连接?不上|无法连接|没网|超时", short):
        if re.search(r"成功导入|导入(?:订阅|节点|配置)?(?:成功|好了|完成|进去了)|已(?:经)?导入|节点已经出来", short):
            return IMPORT_CONNECTION
        if re.search(r"导入(?:到|了)?(?:小火箭|shadowrocket|clash(?:verge)?|客户端|软件|app|订阅|节点|配置|数据)"
                     r"(?:以后|后|之后|了)?[,]?(?:也|还|还是|但|仍然)", short):
            return Reply("导入状态核对", "请先打开客户端看一下，订阅列表中有没有新配置，能不能看到节点？"
                         "如果没有，请告诉我导入时的提示。如果有节点，请测试延迟，告诉我是全部超时还是连接后无法访问。请勿发送订阅链接或二维码。")
    return None


_REGISTERED_AGAIN = Reply(
    "重新注册核实", "我会请工作人员核对原账号所属的网站。如有原套餐，请先不要重复购买。"
    "只需补充还没提供的原站和新站名称，不用重发邮箱，也不要发送密码或验证码。", handoff=True,
)
_ASK_TO_REGISTER = r"(?:请问|那|我|现在|是|要|需要|要不要){0,5}重新注册(?:账[户号])?吗"
_OLD_LOGIN_FAILED = (
    r"(?:因为|我|的|拿|用){0,4}(?:原来|之前|原先|以前|原站|旧站|老站|旧|原)"
    r"(?:云猫|萌猫|兔子(?:冲浪)?|灵溪|小火箭)?的?账[户号]"
    r"(?:登录?不(?:了|上去?|进去)|无法登录)了?"
)
_REGISTER_OR_SIGN_IN = re.compile(
    r"(?:(?:现在|已经)?(?:可以|能)打开了[,。]?(?:但|但是)?(?:他|它|网页|网站|页面)?(?:还|又)?(?:要|需要)登录[,。]?)?"
    rf"(?:{_ASK_TO_REGISTER}[?,。]*{_OLD_LOGIN_FAILED}|{_OLD_LOGIN_FAILED}[?,。]*{_ASK_TO_REGISTER})"
)


def _registration_choice(text, previous):
    """A login failure before registration is not evidence of a missing plan."""
    short = text.strip("啊呀呢哦。!?,…")
    question = _REGISTER_OR_SIGN_IN.match(short) if "重新注册" in short else None
    if not question and previous != "旧站权益":
        return None
    # The clarification can also arrive in the same burst as the question.
    detail = short[question.end():].lstrip(",。!?") if question else short
    if question and not detail:
        return Reply("旧站权益", "如果打开的是原站，请用原注册邮箱找回密码，不用重新注册。"
                     "如果工作人员已确认迁移，请在指定的新站注册后告知客服，等核实后再操作。"
                     "不确定站点时，只需告诉我两个站名，先不要重复付款。")
    if re.fullmatch(r"(?:我|现在)?还?没(?:有)?(?:在新站)?注册(?:好|过)?", detail):
        return Reply("旧站权益", "如果还没确认迁移，先不用注册。请先看注册邮件里的站名，"
                     "再用原邮箱登录对应网站。如果工作人员已指定新站，注册后在这里告知即可。")
    if re.fullmatch(r"(?:原站|旧站|老站)(?:还)?(?:有|能看到)套餐[,。]?新站(?:没|没有|看不到)套餐", detail):
        return Reply("旧站权益", "新站未显示原套餐，先不要再次付款。两站权益可能独立，"
                     "如果已按工作人员指引完成新站注册，请回复「新站注册好了」以核对迁移进度。")
    if re.fullmatch(r"(?:如果|假如|万一)(?:原站|旧站|老站)(?:也)?(?:查不到|找不到|没有)(?:套餐|订单|会员)(?:怎么办)?", detail):
        return Reply("旧站权益", "请先核对原站名称和登录邮箱。如果在原站确实找不到套餐或订单，"
                     "请回复「原站查不到套餐」，先不要再次付款。")
    if "注册" in detail and "?" not in detail and migration_follow_up(detail):
        if text.rstrip("。!").endswith("?") and registration_confirmed(detail):
            return Reply("旧站权益", "仅凭留言无法确认注册结果。请查看新站是否提示注册成功，"
                         "若已按工作人员指引注册，请告知结果，先别重复付款。")
        return _REGISTERED_AGAIN
    return None


def case_follow_up(short, previous, recent_image):
    """Interpret brief answers only in the appropriate conversation."""
    registered = registration_confirmed(short)
    if registered and (previous == "旧站权益" or "重新注册" in short
                       and previous in {"登录排查", "登录异常", "网站登录", "网页要求登录"}):
        return _REGISTERED_AGAIN
    if registered:
        return Reply("注册后确认", "您是首次注册准备使用，还是已按客服指引注册新站、等待转移原套餐？若已有订单，请先不要重复付款。")
    if previous == "人工待迁移" and re.search(r"(?:能|可以)(?:登上|登录|打开|访问).{0,6}(?:网站|网页)", short):
        return Reply("迁移前确认", "请先确认已在工作人员指定的网站完成注册，再在这里留言告知。请等工作人员核对原套餐，无需再次付款。")

    if previous in NETWORK_TOPICS:
        if re.fullmatch(r"(?:我|我是|我现在在公司是|我?用的是?|是)?(?:中国)?(?:移动|联通|电信|广电)(?:的|宽带|网络)?|不是校园网", short):
            return Reply("网络信息补充", "收到网络信息。请只补充还没说过的城市、所选节点和测试结果。如果方便，发一张客户端状态页截图，遮挡订阅地址和二维码。")
        if previous == "人工网络排查" and re.fullmatch(
            r"(?:对|是)?(?:我)?(?:现在)?(?:在|是)?(?:[\u4e00-\u9fff]{2,5}[省市]|湖北|福建(?:福州|厦门)?|厦门|福州)(?:地区|城市里面)?", short
        ):
            return Reply("地区补充", "收到地区信息。请只补充尚未提供的运营商、所用网络和报错提示。无需提供具体住址或 IP。")
        if re.search(r"之前.{0,6}(?:都|还|挺)正常|(?:神魔|什么)都打不开|^搞什么飞机$", short):
            return Reply("网络变化", "请问从什么时候开始异常？请看一下是全部节点都无法访问，还是只有某个应用受影响。告诉我设备系统、网络运营商和测试结果即可。")
        if re.fullmatch(r"(?:没有|找不到)(?:hy2?|h2)|hy2?开头的只有一个", short):
            return Reply("线路列表", "请先更新订阅并清除列表筛选，查看其他有延迟数值的节点。可用线路以当前套餐和客户端支持的列表为准。若列表异常，请提供客户端名称和打码截图。")
        if short == "连接":
            return Reply("连接步骤", "请问是点击连接后一直转圈、节点测试超时，还是状态显示已连接却无法访问？请告诉我客户端名称和提示内容。")

    if previous in {"苹果账号", "苹果", "商店登录", "账号切换", "登录排查", "商店下载费用", "验证码"} and re.fullmatch(
        r"共享的|id|还有其他的了吗|有没有新的|这个不行|[一二两三四五六七八九十\d]+个|还有(?:小)?火箭的有效期", short
    ):
        return Reply("下载方式核对", f"{TUTORIAL_STEPS}{UPDATE_NOTICE}若多个账号都不可用，请先停止重复登录，发打码后的报错提示。不要把密码或安全码发到聊天里。")
    if previous in {"登录提醒", "商店退出", "人工账号排查", "苹果"} and re.search(
        r"从.{0,6}开始弹|不知道是不是封了|账号密码在手机上登录|一直显示这个", short
    ):
        return Reply("登录位置核实", "请确认账号显示在 App Store 头像页，还是手机系统设置顶部。若是陌生验证请求，请先取消，不要抹掉设备或发送密码、验证码。我会请工作人员核实。", handoff=True)
    if previous in {"下载安装", "卡", "下载受阻", "速度澄清"} and re.fullmatch(r"(?:我说)?(?:这个)?(?:app|软件|安装包)?下载(?:的时候|的|慢)", short):
        return Reply("下载速度", "原来是安装包下载慢。请先核对网站教程里的版本和来源，再用系统浏览器切换网络下载。若仍很慢，请告诉我设备系统和下载停在哪一步。")
    if previous in {"下载安装", "下载受阻"} and re.search(r"没(?:有)?报查杀|没(?:有)?安全提示|不是这个问题", short):
        return Reply("安装环境", "请告诉我电脑的系统版本和处理器型号，以及安装后是闪退、没反应还是出现报错。先保留安全防护，方便确认客户端版本是否适配。")
    if previous in {"使用教程", "如何使用", "下载后操作", "注册", "注册网址", "问题澄清", "首次使用"} and re.fullmatch(
        r"我忘了|这个网址|这些是下载还是|也是会员|没号怎么|我之前没用过|要从哪里开始", short
    ):
        return Reply("首次使用", "在原网站首页选择登录或注册，下拉打开使用教程，按设备系统下载客户端。已有套餐请用原购买邮箱登录，再按教程最后一步导入订阅。")
    if previous in {"登录异常", "登录排查", "人工账号排查", "人工已指导", "人工网络排查", "先前排查"} and re.fullmatch(
        r"还是一样|也没用|还是没用|不行|没有恢复|又不行了|没恢复|怎么还是这样", short
    ):
        return Reply("跟进核实", "我会请工作人员查看前面的排查记录。请只补充最新的错误提示，已提供的信息不用重发。", handoff=True)
    if recent_image and re.search(r"显示根本就没有用|重置点了显示这个|一直显示这个|刚才发的图", short):
        return Reply("截图核实", "我会请工作人员查看前面的截图。请勿补发密码、验证码或订阅地址。", handoff=True)
    if previous == "网站找回" and short in {"我找不到了", "找不到了", "没有记录了"}:
        return Reply("原站核实", "可以先在注册邮件或付款记录里找网站名称。若都找不到，请只提供还记得的应用名称和大致购买日期，工作人员会帮您核实入口。", handoff=True)
    if previous in {"人工账号排查", "人工跟进"} and re.fullmatch(
        r"没绑定|第[一二三四五六七八九十\d]+[个個]账号|没有(?:发布内容|发过帖子)|一样的", short
    ):
        return Reply("资料补充", None, silent=True)
    if previous in {"人工跟进", "人工账号排查", "登录异常", "订单凭证", "退款"} and re.fullmatch(
        r"可以了吗|好了没|现在怎么样了|进度怎么样了|处理完了吗", short
    ):
        return Reply("进度核实", "我会请工作人员核对上次提交的问题并回复进度。已提供过的资料不用重发。", handoff=True)
    if previous == "登录异常" and short == "现在":
        return Reply("登录进度", "请先刷新原登录页一次。如果还在加载，请告诉我是网页还是应用商店，以及最新的提示。先不要反复尝试密码。")
    if previous in {"网站找回", "网站入口", "确认网站", "网站主站", "网站备用入口", "地区补充"} and re.fullmatch(r"我(?:现在)?在(?:厦门|福州|福建|[\u4e00-\u9fff]{2,5}(?:市|地区))", short):
        return Reply("资料补充", None, silent=True)
    if previous in {"连接故障", "卡", "网络中断"} and recent_image and short == "现在":
        return Reply("截图核实", "已收到当前状态截图，我会请工作人员核对刚才的连接情况。若已提供节点和运营商信息，无需重发。", handoff=True)
    if previous in {"卡", "速度与选线", "网络中断"} and short in {"啥", "什么意思", "没看懂"}:
        return Reply("速度澄清", "请问是下载安装包慢，还是已经连接后打开网页慢？两种情况排查步骤不同。")
    if previous in {"账号切换", "人工账号排查", "人工跟进"} and short in {"这个", "尴尬", "在", "刚发的"}:
        return Reply("资料补充", None, silent=True)
    if previous == "账号确认" and short in {"兔子冲浪", "云猫", "萌猫"}:
        return Reply("原站登录", "请确认当前网站与当初注册或付款的网站一致。若提示邮箱不存在或密码错误，请告诉我具体提示，先不要重新购买。")
    return None


def supplemental_reply(text, previous, recent_image):
    # Only reached for otherwise unanswered texts. Do not guess from contact details.
    short = re.sub(r"^(?:(?:你好|您好|请问)[,。!]*){1,2}", "", text).strip("。!?~…,.啊呀呢哦 😭🤣😢😳")
    if not short or not any(char.isalnum() for char in short) or re.fullmatch(
        r"ok了?|行了|好的?,?(?:感谢|了解了)|谢谢老板|现在可以了|已经(?:修改成功|解决)了|vpn已经可以了|"
        r"(?:好的?,?)?我再试试|是的|对|不是|没有问题|没事了我知道怎么回事了|确实可以了🤭?|这两天没有这个现象了|"
        r"已经解决了信息|好的信息|.{0,24}就可以了,?谢谢|.{0,30}它打开了|.{0,15}没收到了,?谢谢你们", short
    ):
        return Reply("确认或补充", None, silent=True)
    if re.fullmatch(r"hi|hey|hello|在不|有人么+|在不在", short):
        return Reply("在线咨询", "您好，请告诉我使用的网站和遇到的问题。请勿发送密码或验证码。")
    if previous == "问题澄清" and short in {"异常", "显示异常", "提示异常"}:
        # An error fragment is not a second question. Leave it unread for staff.
        return Reply("待核实", None, silent=True)
    if re.fullmatch(r"(?:cnm|艹|靠|算了|算了吧)[,。]?(?:我)?(?:以后|再也)不用了", short):
        return Reply("情绪反馈", None, silent=True)

    follow = case_follow_up(short, previous, recent_image)
    if follow:
        return follow

    if re.fullmatch(r"(?:但是|可是)?(?:我看|我)?(?:不是)?还(?:有|剩)[一二两三四五六七八九十百\d]{1,4}天吗?", short):
        if previous in {"续费提醒", "连接故障", "导入失败"} and EXPIRY_DISPUTE:
            return EXPIRY_DISPUTE[1]
        return Reply("剩余时间", "您看到的是套餐剩余天数，还是距离流量重置的天数？请在套餐页核对到期日和剩余流量。若和提示不一致，请先不要重复购买。")

    if previous in {"登录提醒", "商店验证提示", "验证码", "商店退出"} and re.search(
        r"绑定了我的手机号|(?:已经|都)?把那个id退了|(?:一直|开始)弹了|在账号那边登录了", short
    ):
        return Reply("登录安全核实", "请先取消陌生的验证请求，不要提供密码、验证码或完整手机号。请说明提示来自系统设置、应用商店还是短信，工作人员会结合前面的情况核实。", handoff=True)

    if previous in {"连接故障", "网络切换", "网络中断", "速度与选线", "卡"}:
        if re.fullmatch(r"(?:但是|可是|不过|只有)?(?:我|我的)?(?:电脑|手机|平板)(?:可以|能用|正常)", short):
            return Reply("设备对比", "请在能用和不能用的设备上核对是否为同一网络、同一订阅和同一节点。若只有一台异常，请补充那台设备的系统版本和客户端名称。")
        if re.search(r"一点都不快|之前都挺快的|(?:也|都)一样慢|(?:网络|网速)还是很差", short):
            return Reply("速度核实", "请补充变慢的时间、地区和运营商，以及不同节点或网络下的测试结果。已提供的信息无需重发，我会请工作人员继续排查。", handoff=True)

    if previous in {"流量与周期", "流量核对", "旧站权益"} and re.fullmatch(
        r"请你修改一下|我充的会员咋办|一下子全掉了|现在只能看到\d{1,2}月", short
    ):
        return Reply("权益核实", "我会请工作人员查看原网站的套餐和用量记录。请补充购买网站和需要核对的日期，已经发过的信息不用重复发送。", handoff=True)

    if previous in {"下载后操作", "下载安装", "客户端选择", "使用教程"} and re.fullmatch(
        r"(?:但是|为什么|还是|就是|这个)?(?:打不开|点不开|没反应|装不上|找不到了)", short
    ):
        return Reply("安装后打不开", "请告诉我设备系统、应用名称，以及点开后是没有反应、闪退还是出现提示。若有报错请发打码截图，先不要关闭系统防护。")

    if not _POSSIBLE_ONLY.search(short) and re.search(
        r"(?:热点|流量|wi-?fi|网络|重启|更新|导入).{0,12}(?:还是|也|都|还)(?:不行|没用|没有用|一样|不可以)|"
        r"(?:换了|试过了|你发的|怎么弄|试了好几次)[,。]?(?:还是|都|也)?(?:不行|没用|没有用)|"
        r"都试过了|每一个都尝试过了|用哪个都不行|热点也试过了,?没有用|还是不可以都用过了", short
    ):
        return Reply("排查后核实", "收到，您已做过尝试。请只补充还没提供的设备系统、客户端名称和打码后的报错截图，工作人员会结合之前的步骤核实。", handoff=True)

    if (recent_image or previous and previous not in {"问候", "在线咨询"}) and re.fullmatch(
        r"(?:也|还|还是|仍然|都|又|换了还是|这样|这个|里面的|你发的|发给我的这个)?(?:不行|不可以|没用|一样|不行了|还是不行|也不行)|"
        r"(?:还有|有)(?:其他|别的)?解决办法(?:么|吗)?|两个都试了|每个都试了|试好几次了|(?:[两一二三四五六七八九十\d]+个)+都不行|"
        r"还是不行辛苦看下|刷新了也这样", short
    ):
        return Reply("仍未解决", "收到，前面的方法没有解决。请补充卡住的步骤和打码后的提示，工作人员会结合上文继续处理。", handoff=True)

    if recent_image and re.fullmatch(
        r"(?:这个|这样|这个问题|这样的情况|这|这是)?(?:具体)?(?:怎么操作|怎么处理|怎么办|如何解决|什么意思|"
        r"啥情况|怎么弄|怎么回事|什么原因|啥问题)|(?:它|这里|一直|仍然|就是|就|现在都是)?显示这样|要点哪个|这样对吗|"
        r"这样是不是出问题了|这样显示的|这是|我这里没有显示其他选项|.{0,12}(?:这种信息是怎么回事|什么原因.{0,15}显示这个)", short
    ):
        return Reply("截图核实", "已收到截图，请补充您刚才点了哪一步，方便工作人员对照页面核实。请遮挡账号、密码和订阅地址。", handoff=True)

    for pattern, reply in SUPPLEMENTAL:
        if pattern.search(text):
            return reply

    if re.fullmatch(r"(?:我|我这边)?(?:刚刚?|才)(?:买的|充钱|续的|买好)", short):
        return Reply("购买后核对", "请先查看原网站订单详情和套餐生效时间，暂时不要重复付款。若已扣款但权益不符，请发网站名称、订单号和付款时间供人工核实。")
    if re.fullmatch(r"(?:怎么|为什么|一直|还是|但是|这个|就是|我|也|这个也|显示没问题怎么)?(?:打不开|点不开|打开不了|无法访问|一直转圈|一直显示加载中)|怎么回事.*打不开", short):
        return Reply("打开异常", "请问是网站打不开、客户端无法启动，还是已连接却打不开某个应用？请告诉我设备系统和具体页面名称，若有提示请发打码截图。")
    if re.fullmatch(r"(?:[两一二三四五六七八九十\d]+个)+都不行|为什么就?只有这几个|一个也没有", short):
        return Reply("列表确认", "您指的是客户端的节点列表，还是网站教程里的下载账号？请告诉我页面名称和看到的提示，截图请遮挡账号、密码和订阅信息。")
    if re.fullmatch(r"(?:这个|我的|这个是|是)?(?:账[户号]|登录界面|登录账号问题|账号怎么弄|登录界面一直转圈圈怎么办)|(?:在|是)登录账号问题|"
                    r"(?:我)?没有id怎么办|(?:我)?没有id|(?:我的?|登录)密码(?:没问题|没有问题|是对的|没错|正确)", short):
        return Reply("账号确认", "您说的是网站注册账号、客户端订阅，还是应用商店登录？请说明卡在哪个页面和具体提示，不要发账号密码或验证码。")
    if re.fullmatch(
        r"(?:我|这个|这样|这个问题|这|这是|这种情况|这样的情况|那|我应该|看看|知道是|看不懂|是)?(?:具体|该|要|应该|到底)?"
        r"(?:怎么办|咋办|怎么弄|怎么操作|如何操作|怎么搞|怎么处理|怎么解决|如何解决|如何使用|怎么回事|什么情况|啥情况|"
        r"什么原因|什么意思|怎么了|为什么|有什么解决办法|怎么会这样|为什么会这样|能解决吗|现在需要做什么|需要做什么|"
        r"咋回事|啥问题|还有办法解决吗|还有其他解决办法|要点哪个|是不是出问题了|到底什么问题|应该选哪个|需要点哪里)(?:一下|下|吗|了|嘛|么|好几天了)?|"
        r"(?:最近两天|就是|选完就|仍然|就)?(?:一直)?显示这样|(?:最近两天|就是|选完就)一直这样", short
    ):
        if previous in {"购买后核对", "已购买", "付款未生效", "支付失败", "流量与周期"}:
            return Reply("订单澄清", "请问是付款时出现提示、已扣款但套餐没更新，还是套餐已生效却无法使用？已扣款请先不要再支付。")
        if previous in {"下载后操作", "下载安装", "客户端选择", "订阅操作", "连接确认", "导入失败", "连接故障", "网络中断"}:
            return Reply("客户端澄清", "您现在卡在安装、导入订阅还是连接这一步？请告诉我设备系统、客户端名称和页面提示。请勿发送订阅地址或二维码。")
        return Reply("问题澄清", "请告诉我卡在哪一步，是网站登录、下载软件、导入订阅、连接网络还是付款？再补充设备系统和页面提示即可。截图请遮挡个人信息。")
    return None


def route(content, rules, previous_topic=None, recent_image=False):
    """Select at most one local text response."""
    if is_placeholder(content):
        return Reply("正文不可用", None, silent=True)
    text = compact(content)
    details = detail_only(text, previous_topic, content)
    if details:
        return details
    # "人工智能" is not a request for a human operator.
    text = text.replace("人工智能", "ai")
    if re.fullmatch(r"(?:请问|你好|你是|是|,){0,4}ai(?:客服)?(?:可以回答|能回答|可以回复)?吗[。!?]*", text):
        return Reply("在线咨询", "我是智能客服。您可以直接说明问题，需要工作人员接手时请回复「人工」。")
    # Exclude negated requests from both the priority branch and custom keywords.
    if "人工" in text or "真人" in text:
        text = _without_declined_staff_requests(text)
        if re.fullmatch(r"(?:我|并|先|暂时|了|啊|[。!?,])*", text):
            return Reply("确认或致谢", None, silent=True)
    if "人工" in text or "真人" in text or _STAFF_NUDGE.search(text):
        if re.fullmatch(r"(?:你好|请问|您|你|这边|现在|,){0,5}是(?:真人|人工)(?:客服)?吗[。!?]*", text):
            return Reply("人工", "我是智能客服。我会请工作人员在这里跟进，您可以直接留言说明问题。", handoff=True)
        if re.search(r"(?:加|联系).{0,8}人工客服.{0,3}微信", text):
            return Reply("人工", "我会请工作人员在当前对话里跟进。这里无法确认私人微信联系方式，不用发送您的微信号。", handoff=True)
        if re.search(r"(?:人工)?客服.{0,6}(?:骂人|骂我|辱骂)", text):
            return Reply("人工", "抱歉给您带来不好的体验。我会请工作人员复核这段对话，已发过的内容不用再发。", handoff=True)
        if re.fullmatch(r"(?:请问|你好|有|有没有|想问下|你们|的){0,5}人工客服的?(?:电话|热线)(?:号码|吗|是多少)?[。!?]*", text):
            return Reply("人工", "我这里无法确认客服电话。我会请工作人员在本次对话里跟进，您无需留下私人号码。", handoff=True)
        reply = next((v for k, v in rules.items() if "人工" in k.split("|") and isinstance(v, str)), None)
        return Reply("人工", reply or "已收到您的人工客服请求。请留言说明问题，工作人员看到后会跟进。", handoff=True)

    if previous_topic in {"过期对象确认", "网络信息补充", "续费提醒", "连接故障"}:
        # A reported discrepancy takes precedence over further connection checks.
        short = text.strip("啊呀呢哦。!?,…")
        if EXPIRY_DISPUTE and re.fullmatch(
            r"(?:(?:但是|可是)?(?:我看|我)?(?:不是)?还?(?:有|剩)(?:[一二两三四五六七八九十百\d]{1,4}天|余额|流量)[啊呀呢,。]*)?"
            r"(?:但是?|可是|我的|原网站|网站|官网|网页|页面|系统|套餐|会员|还是|仍然|一直|上|为什么|怎么|却){0,6}"
            r"(?:显示|提示)(?:套餐|会员)?(?:已经?)?(?:到期|过期)了?", short
        ):
            return EXPIRY_DISPUTE[1]
        if re.fullmatch(r"我?(?:已经?|刚刚?)?扣款了?[,。]?(?:但是?|可是|还是|仍然)?(?:没(?:有)?|未)到账了?", short):
            return Reply("到账核实", "已扣款但未到账，请勿重复付款。工作人员会核对订单和套餐状态。"
                         "请只补充购买网站、订单号及付款时间，不用发送完整付款凭证。", handoff=True)
    if re.fullmatch(r"(?:我|订单|显示){0,3}(?:(?:已经?|刚刚?)(?:支付|付款|扣款|续费)(?:了|成功)?"
                    r"|(?:支付|付款|扣款|续费)(?:了|成功))[,。]?"
                    r"(?:但|却|还是|依然|仍然?|提示|显示|网站|套餐|会员|已){1,6}(?:到期|过期)了?[啊呀。!?]*", text):
        return Reply("到账核实", "付款后仍提示到期，请勿重复支付。工作人员会核对购买站点和原订单状态。"
                     "请只补充网站名称、订单号及支付时间，不要发送完整支付凭证。", handoff=True)

    # An explicit permission question is not evidence of a device login.
    if re.fullmatch(r"(?:我|请问|那|这个|共享|苹果|apple|下载|账号|id|教程里的){0,6}"
                    r"(?:可以|可不可以|能|能不能|需要|要)(?:登录到?|登录在|登在|在(?=.{1,8}登录))"
                    r"(?:系统设置|手机设置|设置|icloud)(?:里|里面)?(?:登录)?吗[?。!]*", text):
        return STORE_LOCATION
    for topic, pattern, message in PRIORITY:
        candidate = _DECLINED_REFUND.sub("", text) if topic == "退款" else text
        if topic == "退款" and "退回" in text and (
            previous_topic == "退款" or re.search(r"付费|付款|支付|费用|开通了|买了|订购|套餐|会员|订单", text)
        ):
            # “退回上一步” belongs to navigation. Only normalize a financial request.
            candidate = _DECLINED_REFUND.sub("", re.sub(r"(?<!费用)退回(?=下|一下|操作|[吗么吧了,。!?]|$)", "退款", text))
        if topic == "登录提醒":
            warning = _login_warning(text, previous_topic)
            if warning:
                return warning
        if re.search(pattern, candidate):
            if topic == "误登系统账号":
                # Ignore denied locations without discarding a second, genuine report.
                positive = _SYSTEM_DENIAL.sub("\n", text)
                if not re.search(pattern, positive) or re.search(
                    r"(?:如果|假如|万一|要是).{0,12}" + _SYSTEM_LOCATION
                    + r"|" + _SYSTEM_LOCATION + r".{0,8}(?:没(?:有)?|不是|并非|未曾)(?:显示|登录)?(?:了|过)?(?:共享|陌生)", positive
                ):
                    return _login_warning(text, previous_topic) or Reply(
                        "登录提醒", "请只在 App Store 使用下载账号，不要在系统设置中登录。"
                        "如果设置顶部是您自己的账号，请保留它，不要退出或抹掉设备。")
            if topic == "套餐迁移":
                if WEBSITE_LOGIN.search(text):
                    return WEBSITE_LOGIN_REPLY
                moved = after_transfer(text, previous_topic)
                if moved:
                    return moved
            # An escalation must win over a repeated answer (and its cooldown),
            # without overriding an unrelated refund or security request.
            if ((topic == "付款未生效" and previous_topic in PAYMENT_TOPICS)
                    or (topic == "续费后流量" and previous_topic == topic)
                    or (topic == "套餐迁移" and previous_topic in {"套餐迁移", "人工待迁移"})
                    or (topic == "下载账号入口" and previous_topic in APPLE_TOPICS)):
                follow = follow_up(text, previous_topic, recent_image)
                if follow and follow.handoff:
                    return follow
            if topic == "退款" and _requests_refund(candidate):
                if re.search(r"(?:试过了?|照做了|试了|重装了|按教程操作了).{0,18}(?:不行|用不了|没用|还是失败|无法使用)", candidate):
                    return Reply("退款", "您已尝试排查，先不用再重试。我会把退款申请和之前的尝试一并交给工作人员核实。"
                                 "如还没提供，请只补充购买网站和订单号，勿发送完整支付凭证。", handoff=True)
                return Reply("退款", "收到您的退款申请，我会请工作人员核实订单。如还没提供，请补充购买网站和订单号。"
                             "已经提供的资料不用重复发送，请勿发送完整支付凭证或银行卡信息。", handoff=True)
            if topic == "误登系统账号":
                return Reply(topic, message, handoff=True)
            if topic == "注销" and re.search(r"(?:苹果|apple|appstore)的?(?:id|账[户号])", candidate):
                return Reply("登录位置确认", "您是想在 App Store 退出下载账号，还是想处理自己的 Apple 账号？"
                             "客服无法代为注销 Apple 账号。请只说明所在页面，不要发送密码或验证码。")
            if (topic == "注销" and not re.search(
                r"假如|如果|不用|不要|不需要|不想|如何|怎么|取消|能否|能不能|可以申请|是否|能申请|多久|吗[?。!]*$", candidate
            ) and (re.search(r"(?:申请|我要|我想|请|帮我|麻烦)(?:办理|给我|将|把)?(?:注销|删除账号)", candidate)
                   or previous_topic == "注销" and re.fullmatch(r"确认注销(?:这[个一]账[号户])?[。!]*", candidate))):
                return Reply("注销", "已收到注销申请。我会请工作人员核实账号和剩余权益，当前未执行删除。"
                             "请勿发送密码或验证码。", handoff=True)
            if topic == "订单凭证" and previous_topic == topic and re.search(r"我问|到底|再问|究竟|能.{0,4}开.{0,2}票|开票吗", text):
                return Reply("开票核实", "我会请工作人员确认该网站能否开票，已发过的订单信息无需重复发送。请勿发送身份证件或银行卡信息。", handoff=True)
            if topic == "验证码" and re.search(r"appstore|苹果商店|应用商店|共享账号", text) and not re.search(r"邮箱|网站登录", text):
                return Reply(topic, "如果是教程里的下载账号，请只在 App Store 操作，先核对 iOS 教程中的验证说明。"
                             "若要求验证陌生手机号，请取消操作，不要向任何人索取或发送验证码。")
            if (topic == "支付失败" and re.search(r"(?:无法|不能|没法)续费", text)
                    and re.search(r"密码忘|忘(?:记|了)?.{0,5}密码|(?:重置|重制|找回)密码", text)
                    and not re.search(r"支付|付款|银行卡|扣款|二维码|苹果|apple|共享", text)):
                return Reply("网站密码", "请先恢复原网站登录。用注册邮箱在登录页选择「忘记密码」，通过最新的邮件重置密码。"
                             "如果已经操作过，请告诉我是没收到邮件、链接打不开，还是重置后仍无法登录。"
                             "请勿发送密码、验证码或重置链接。")
            if topic == "支付失败" and re.search(r"(?:支付宝|微信)(?:已经|已)?(?:支付|付款)成功", text) and not re.search(
                r"还没|没有|未能|如果|没(?:有)?成功|成功了吗", text
            ):
                return Reply("购买后核对", "已有一种方式付款成功，请不要再用其他方式支付同一订单。"
                             "先核对原网站订单是否显示已支付。若重复扣款或未生效，请告诉我付款时间及订单号末几位，截图请遮挡支付信息。")
            if topic == "付款未生效" and re.search(
                r"(?:苹果账号|苹果id|appleid|共享账号|美区账号|下载账号).{0,5}(?:没|未|不)(?:更新|显示|刷新)", text
            ):
                return Reply("下载账号入口", APPLE_REPLY)
            return Reply(topic, message)

    specific = _device_or_plan_question(text, previous_topic) or account_followup(text, previous_topic)
    if specific:
        return specific

    # A bare rejection can describe the download account. Keep explicit site
    # resets here and resolve the short error against the preceding question.
    if DOWNLOAD_PASSWORD_ERROR.search(text):
        return STORE_REVIEW if previous_topic == "商店登录" else STORE_LOGIN_REPLY
    if ((PASSWORD.search(text) or re.search(r"密码.{0,4}(?:过期|失效)", text))
            and (previous_topic in {"网站密码", "网站登录", "网站账号核对", "原站登录"}
                 or not BARE_PASSWORD_ERROR.fullmatch(text))
            and (not STORE.search(text) or re.search(r"(?:网站|官网|网页)的?(?:登录)?密码", text))
            and "解压" not in text and "压缩包" not in text):
        return Reply("网站密码", "请在原注册网站的登录页点「忘记密码」，用注册邮箱收取重置邮件。若链接打不开，请将最新邮件中的完整链接复制到系统浏览器打开，并检查垃圾箱。仍有问题请发网站域名和打码截图，请勿发送密码、重置链接或验证码。")

    in_app_browser = FAQ.get("微信内打开")
    if in_app_browser and in_app_browser[0].search(text) and not re.search(r"微信支付|苹果账[户号]|苹果id|appleid|appstore", text):
        return in_app_browser[1]
    if WEBSITE_LOGIN.search(text):
        return WEBSITE_LOGIN_REPLY

    if len(text) <= 40 and (THANKS.fullmatch(text) or re.fullmatch(
        r"(?:好的?|嗯嗯)[,。]?我(?:现在|这就|马上)试(?:试|一下)[哈啊。!]*", text
    )):
        return Reply("确认或致谢", None, silent=True)

    if previous_topic in {"人工已迁移", "迁移后导入"}:
        moved = after_transfer(text, previous_topic)
        if moved:
            return moved
    network_answer = network_dialogue_reply(text, previous_topic)
    if network_answer:
        return network_answer
    apple_request = matches_apple_request(text)
    if not apple_request:
        progress = import_progress(text, previous_topic)
        if progress:
            return progress
    if previous_topic or recent_image:
        answer = follow_up(text, previous_topic, recent_image)
        if answer:
            return answer
    if previous_topic and FOLLOW_UP.fullmatch(text.rstrip("啊呀呢哦。!?,…")):
        return Reply("仍未解决", "收到，您已经试过了。请补充卡住的步骤和打码后的报错截图，工作人员会结合前面的消息核实。请遮挡账号、密码、验证码和订阅链接。", handoff=True)

    if previous_topic in {
        "登录提醒", "验证码", "网站密码", "登录排查", "支付失败", "商店验证", "网站登录", "商店验证提示",
        "登录异常", "密码查询", "账号确认", "商店退出", "账号切换", "注册网址", "注册邮箱", "人工跟进",
        "人工账号排查", "人工网络排查", "人工已指导", "人工待迁移", "人工密码核实", "先前排查", "下载方式核对",
    } and re.fullmatch(r"(?:还是|提示|显示)?(?:验证失败|未知错误)[!。?]*", text):
        return Reply("验证跟进", "请暂停反复尝试，并发一张已遮挡个人信息的报错截图，方便人工核实。请勿发送密码或验证码。", handoff=True)

    if apple_request:
        verification = FAQ.get("商店验证提示")
        if verification and verification[0].search(text):
            return verification[1]
        if LOGIN.search(text) or re.search(PASSWORD_REJECTED, text) or "未知错误" in text:
            return STORE_REVIEW if previous_topic == "商店登录" else STORE_LOGIN_REPLY
        return Reply("苹果账号", APPLE_REPLY)

    paid = _asserted_payment(text, PAID)
    recent_purchase = previous_topic in {"已购买", "购买后查看", "付款未生效", "续费后流量", "购买后核对", "人工已迁移", "迁移后导入",
                                         "更新订阅", "导入步骤", "教程位置", "恢复客户端"}
    decision = account_or_service_reply(text, previous_topic, paid) or configured_reply(text, rules, paid)
    # Don't let a disputed reminder replace a specific answer about login or installation.
    if (EXPIRY_DISPUTE and (decision.check_renewal or decision.topic in {"未匹配", "已购买", "价格"})
            and not re.search(r"邮件|链接|二维码|密码|支付码|怎么.{0,6}使用|怎么.{0,4}续费", text)
            and EXPIRY_DISPUTE[0].search(text)):
        return EXPIRY_DISPUTE[1]
    if decision.topic == "未匹配":
        extra = supplemental_reply(text, previous_topic, recent_image)
        if extra:
            return extra
    if decision.check_renewal and (recent_purchase or REMAINING_TERM.search(text) or re.search(
        r"邮件|链接(?!不上)|二维码|密码|订单|支付码|证书|(?:套餐|会员).{0,12}(?:才|应该).{0,10}到期|(?:还有|剩余|有)流量|重新开通", text
    )):
        return Reply(decision.topic, decision.content)
    return decision


def _multiple_accounts(short, previous):
    """An attempt alone is not a failed login. Bare IDs need store context."""
    store = previous in APPLE_TOPICS or re.search(r"(?:苹果商店|appstore|苹果|apple|共享|下载用的)的?(?:账[号户]|id)", short)
    if store and re.fullmatch(
        r"(?:请问|你好|您好|,){0,3}(?:如果|假如|万一|要是|假设|是不是|会不会)"
        r"(?:这|几个|多个|两个|所有|全部|苹果商店|appstore|苹果|apple|共享|的){0,5}(?:账[号户]|id)"
        r"(?:全部|全都|都)?(?:被|已)?(?:锁定|锁|禁用|无法登录|登录?不进去|用不了)了?(?:怎么办|咋办|吗)?", short
    ):
        return STORE_LOGIN_REPLY
    tried = re.match(r"(?:是不是|是否)?(?:我|这|已经?|全部|所有|几个|多个|每个|[两二三四五2-5]个){0,4}"
                     r"(?:苹果商店|appstore|苹果|apple|共享)?的?(?:账[户号]|id)都试(?:过了?|了)[,。]?", short)
    if tried:
        result = short[tried.end():]
        if re.fullmatch(r"(?:现在|已经?|都){0,2}(?:(?:可以|能)(?:正常)?(?:用|登录)|登录成功|没(?:有)?(?:问题|报错)|好)"
                        r"了?(?:,?谢谢)?", result):
            return Reply("确认或致谢", None, silent=True)
        if store and re.fullmatch(r"(?:但|还是|仍然?|全都|全部|都){0,3}"
                                  r"(?:不行|没用|报错|失败|登录失败|登录?不(?:上|了|进去)|(?:显示|提示)这个)了?", result):
            return STORE_REVIEW
        if not result or re.fullmatch(r"才能换(?:账号)?|还有吗|要换一个吗|是不是都锁了", result):
            if store or previous == "人工账号排查":
                return Reply("多账号确认", "不用再换号尝试。请问登录是否仍有报错？只需说明提示文字，不要发账号、密码或验证码。")
            return Reply("账号确认", "请问您尝试登录的是网站账号还是 App Store 下载账号？"
                         "如果仍有报错，请只说提示文字，不要发送账号或密码。")

    question = (r"(?:[,。]?(?:怎么办|咋办|怎么回事|咋回事|还有吗|(?:是否有|有没有|还有|能否提供|可以换)"
                r"(?:其他|新|别)的?(?:账[号户]|id)?(?:提供)?吗?))?")
    failure = r"(?:无法使用|用不了|不能用|无法登录|登录失败|登录?不(?:上|进去|了))了?"
    if re.fullmatch(
        r"(?:你好|您好|你们的?|提供的|教程里?的?|,){0,4}(?:所有|全部|这几个|这两个)?"
        r"(?:appstore|苹果商店|苹果|apple|共享|下载用的)的?"
        r"(?:(?:所有|全部|这几个|这两个)账[号户]都?|账[号户](?:全都|全部|都))" + failure + question, short
    ) or previous in APPLE_TOPICS and re.fullmatch(
        r"(?:你们?|教程里?)(?:提供|给)(?:我)?的(?:这些|这几个)?(?:苹果|apple|共享)?(?:id|账[户号])"
        r"(?:全部|全都|都)" + failure + question, short
    ):
        return STORE_REVIEW
    return None


def _device_or_plan_question(text, previous):
    """Distinguish compatibility and plan changes from outages or price lookups."""
    short = text.strip("啊呀呢哦。!?,…")
    if re.fullmatch(r"(?:请问|你好|您好|那|,){0,3}(?:要|该|我该|我)?(?:怎么|如何|怎样)连接", short):
        return Reply("连接步骤", "请先打开购买网站的「使用教程」，按设备系统安装对应客户端。"
                     "按教程登录或导入订阅后，选择一个有延迟数值的节点，点击「连接」。"
                     "如果界面不同，请告诉我设备系统和客户端名称，不要发订阅链接。")
    if re.fullmatch(r"(?:请问|你好|您好|,){0,3}(?:这个|这样|用这个)(?:会|会不会)被封(?:号)?吗?", short):
        return Reply("开通前咨询", "您担心的是哪个网站或应用的账号？不同平台的使用规则不同，"
                     "无法保证不会被限制。只需告诉我平台名称，不用提供账号。")
    if re.fullmatch(r"(?:(?:这个|这样)会被封(?:号)?吗[?,。]*)?(?:请问|那|是|是不是|我){0,3}"
                    r"(?:充|充值|购买|买|开通|付费)(?:了|套餐|会员){0,2}(?:以后|之后|后)?"
                    r"(?:就|是|可以|能|能不能){1,3}(?:看|用|使用|访问|打开)(?:外网app(?:例如|比如)?)?"
                    r"(?:chatgpt|gpt|claude|gemini)(?:这种|之类的)?(?:吗|么)?", short):
        return Reply("开通前咨询", "套餐提供网络连接服务，不含第三方应用的账号或会员。"
                     "能否使用还取决于该平台的服务范围和账号状态，购买套餐不能保证可用或不受限制。")
    if re.fullmatch(r"(?:请问|你好|您好|你们|这里|这边|我|,){0,5}"
                    r"(?:(?:支持|可以用|能用|能不能用|可以使用)muse|muse(?:可以|能用|支持|能不能用))(?:吗|么)?", short):
        return Reply("客户端选择", "请告诉我购买网站名称和设备系统，方便核对该站是否支持 Muse。"
                     "也可以先看原网站「使用教程」里列出的客户端。请不要发送订阅链接或账号密码。")
    if re.fullmatch(r"(?:请问|你好|您好|你们|这里|这边|有|是否|能否|能|可以|会|,){0,6}"
                    r"(?:提供|给|发我|有)(?:一个)?(?:苹果|apple|共享)?(?:id|账号)"
                    r"(?:用来|可以|供我)?下载(?:小火箭|shadowrocket)(?:app)?(?:吗|么)?", short):
        return Reply("下载账号入口", APPLE_REPLY)
    accounts = _multiple_accounts(short, previous)
    if accounts:
        return accounts
    if re.fullmatch(r"(?:请问|我|想|要|自己|怎么|如何|怎样){1,6}注册(?:一个|个)?"
                    r"(?:海外|国外|外区|美区)(?:苹果|apple)?(?:id|账号)(?:怎么注册)?", short):
        return Reply("苹果注册", "如果想自己注册 Apple 账号，请查看原网站 iOS 教程中的注册说明，"
                     "按 Apple 页面要求使用自己的信息。客服不会代注册，请勿发送密码或验证码。"
                     f"如果只是下载应用，{TUTORIAL_STEPS}{UPDATE_NOTICE}仅在 App Store 登录。")
    used = re.search(r"(?:使用了?|用掉了?|已用)\s*(100|\d{1,2})%的?流量", short)
    if used and re.search(r"什么(?:意思|含义)|指什么|怎么理解", short):
        remaining = 100 - int(used[1])
        return Reply("流量与周期", f"如果页面显示本期流量已使用 {used[1]}%，本期就约剩 {remaining}%。"
                     "这个比例按流量周期计算。套餐有效期和流量重置日可以分别在套餐页查看。")
    if re.fullmatch(r"(?:请问|你好|这|这个|你们|的|,){0,5}网速(?:太慢了?|能解决吗|这么慢|很慢)[,。]?(?:我|都|还){0,3}不敢续费", short):
        return Reply("速度与选线", "先不用急着续费。请在同一网络下测试几个不同节点，选延迟较低的试一下。"
                     "如果都慢，请告诉我运营商和使用的客户端，方便确认是否只在某一网络下出现。")
    if (re.search(r"(?:苹果商店|appstore).{0,10}(?:邮箱|邮件地址)(?:或|或者)(?:电话|手机)(?:号码|号)?登录", text)
            and not re.search(r"失败|不了|不上|锁定|设置|验证码|账号被|icloud", text)):
        return Reply("商店登录入口", "这是 App Store 的登录步骤。请确认当前打开的是 App Store，"
                     "不要在系统设置中登录下载账号，也不要把邮箱、密码或验证码发到聊天里。")
    if (_POSSIBLE_ONLY.search(short)
            and re.search(r"(?:热点|wi-?fi).{0,10}(?:热点|wi-?fi).{0,6}都(?:不行|连不上|超时)", short)):
        return Reply("网络对照结果", "请用同一个节点分别在 Wi-Fi 和手机热点下测试。"
                     "如果两边都失败，告诉我客户端显示的是超时、连接失败，还是已连接但打不开网页。")
    match = re.fullmatch(r"(?:你好|请问|,|我|我的){0,4}(ipad|苹果平板|华为)(?:好多|的)?(?:手机|平板)?"
                         r"(?:不?能用|不?可以用|支持|能不能用|支不支持)(?:吗|吧|么|嘛)", short)
    if match:
        if match[1] == "华为":
            return Reply("设备兼容", "请先在「设置」的「关于手机」里查看系统版本。能安装安卓应用的机型可参考安卓教程。"
                         "若不支持安卓应用，请告诉我机型和系统版本，方便核实。")
        return Reply("设备兼容", "iPad 可以先按原网站的 iPhone（iOS）教程操作。若应用商店提示不兼容，请告诉我 iPadOS 版本和提示文字。")
    if re.search(r"重置(?:点不了|不了|失败|无法操作).{0,14}提前开启|提前开启.{0,14}重置(?:点不了|不了|失败)", text):
        return Reply("流量与周期", "重置流量和提前开启下个周期是两项操作。重置按钮报错时先别改点提前开启，"
                     "请核对页面写的生效日、下次重置日和到期日。若提示不清楚，请发打码后的页面，避免误改周期。")
    if previous in {"流量核对", "流量与周期", "重置结果"} and re.search(r"(?:套餐|周期).{0,5}提前了?\d{1,3}天", text):
        return Reply("流量与周期", "仅凭提前的天数无法确认下次重置时间。请看套餐详情里的「下次流量重置日」，"
                     "再对照订单到期日。不要假定原定日期还会再重置一次。")
    if re.search(r"(?:开了|买了|现在是|在用).{0,10}半年.{0,10}(?:换成|转成|升级到).{0,10}半年", text):
        return Reply("续费与升级", "您是想保留半年周期，只换套餐档位。请先看原订单有没有变更档位的选项，"
                     "没有的话先别下新订单。能否补差价、剩余时间如何处理，需要按原站规则核实。")
    if re.fullmatch(r"(?:你们?|这|网站|就|只|是|有){1,7}(?:两|2)个套餐(?:对吗|吗)?[,。]?"
                    r"(?:月付?|每月)?\d{1,4}(?:元|块)?(?:和|还是)\d{1,4}(?:元|块)?的?吗?", short):
        return Reply("套餐对比", "请在购买页选同一个计费周期，再看列出的套餐名称和价格。"
                     "仅凭这两个金额无法确认是否只有两档，也不能确定都是月付。您可以发打码后的套餐列表。")
    return None


def _reset_mail_followup(text, previous):
    """A missing reset email needs a different response from a broken link."""
    resetting = previous in {"网站密码", "密码链接排查"}
    if not resetting and not (PASSWORD.search(text) or re.search(r"(?:重置|找回)邮件", text)):
        return None
    if STORE.search(text) or re.search(r"如果|假如|要是|万一|不是收不到|已(?:经)?收到|收到[了啦]|"
                                       r"订单|发票|付款|支付|注册验证|注册邮件|订阅|短信|邮箱密码", text):
        return None
    missing = r"(?:收不到|没(?:有)?收到|未收到|无法收到|收不着)"
    if not (re.search(missing + r".{0,10}(?:邮件|电邮)|(?:邮件|电邮|邮箱).{0,8}" + missing, text)
            or resetting and re.fullmatch(r"(?:垃圾箱|垃圾邮件里?|还是|也|一直|仍然|我){0,4}" + missing + r"[啊呀。!]*", text)):
        return None
    if resetting:
        return Reply("密码邮件核实", "先不用再申请重置。请只告诉我原网站域名和大致申请时间，"
                     "工作人员会核实重置邮件的发送情况。请勿发送密码、验证码或重置链接。", handoff=True)
    return Reply("网站密码", "请核对是否在原网站使用注册邮箱申请重置，并检查垃圾邮件和拦截记录。"
                 "如果仍收不到重置邮件，请告诉我原网站域名和大致申请时间，不要发送密码、验证码或重置链接。")


def _login_followup(text, previous):
    """Keep store credentials separate from the customer's website login."""
    short = text.strip("啊呀呢哦。!?,…")
    choice = _registration_choice(text, previous)
    if choice:
        return choice
    if re.fullmatch(r"(?:我|原来|之前|的|旧|原){1,5}账[户号](?:登录?不了|登录?不上|无法登录)了?[,。]?"
                    r"(?:我|刚|现在|就|又){0,4}重新注册(?:好了?|了|成功了?)(?:[a-z0-9._+-]+@[\w.-]+)?", short):
        if "@" not in short and previous not in {"旧站权益", "人工待迁移", "原套餐核实"}:
            return Reply("重新注册核实", "原账号和新账号是在同一个网站注册的吗？旧账号上是否还有套餐或订单？"
                         "请先只说原站名称，暂时不用重新购买，也不要发送密码或验证码。")
        return _REGISTERED_AGAIN
    if previous == "重新注册核实" and re.search(r"还有套餐|有订单|没到期|没过期|(?:套餐|会员|订单).{0,8}(?:怎么办|找不到|不见|没了)", short):
        return _REGISTERED_AGAIN
    if previous in {"登录排查", "登录异常", "密码查询"} and re.fullmatch(
        r"(?:我|我的|说的|用的){0,3}不是(?:苹果|apple|appstore)(?:手机|的|账[号户]|id|商店){0,3}", short
    ):
        return Reply("网站登录", "明白了。请问您是在购买网站还是客户端登录？如果是网站，请用原注册邮箱在登录页选择「忘记密码」。"
                     "请勿发送密码、验证码或重置链接。")
    if re.search(r"(?:外网|海外|外区|非国区)apple(?:账[号户]|id)", text):
        return STORE_LOGIN_REPLY if LOGIN.search(text) else Reply("苹果账号", APPLE_REPLY)
    if re.fullmatch(r"(?:你好|你们|给的|发我|提供的|这个|几个|这些|外网|,){0,5}(?:id|外网账[号户])"
                    r"(?:都|已|全部){0,2}(?:失效|无法使用|用不了|锁了)了?[,。]?(?:有没有新的|下不了小火箭)?", short):
        if "小火箭" in short or previous in APPLE_TOPICS:
            return STORE_REVIEW if previous == "商店登录" else STORE_LOGIN_REPLY
        return Reply("账号确认", "请问用不了的是购买网站的账号，还是 App Store 的下载账号？"
                     f"如果是下载账号，{TUTORIAL_STEPS}{UPDATE_NOTICE}请勿发送账号或密码。")
    if re.search(r"(?:[两二三四五2-5]个|几个|多个).{0,12}(?:一个密码错了?.{0,6}一个账[户号]锁了|账[户号]密码我?都用不了)", short):
        if previous in APPLE_TOPICS:
            return STORE_REVIEW
        return Reply("账号确认", "先不要重置他人的密码。请问是购买网站登录失败，还是教程中的多个下载账号都无法使用？"
                     "请只说明页面和错误提示，不要发账号或密码。")
    if previous == "人工账号排查":
        if re.fullmatch(r"(?:我|这|那)?(?:所有|全部|[两二三四五2-5]个)的?账[号户]都(?:登录?|登录试|试)(?:过了?|了)", short):
            return Reply("多账号确认", "先不用再试其他账号。是这些账号登录时都报错，还是退出后仍收到登录提示？"
                         "请只说明提示内容，不要发送账号、密码或验证码。")
        if re.fullmatch(r"(?:就是|是)?(?:这个|那个)账[户号][,。]?(?:能不能|能否|可以)(?:帮我)?(?:解决|处理)一下吗?", short):
            return Reply("进度核实", "我会请工作人员核实您刚才说明的账号问题。已经提供的信息不用再发，"
                         "请勿发送密码或验证码。", handoff=True)
    if previous == "多账号确认" and re.fullmatch(r"(?:全部|全|都)(?:是这样|一样|不行|登不上|登录不了|报错)的?", short):
        return Reply("登录复查", "多个账号都出现同样的问题，请先停止尝试。工作人员会结合前面的提示核实，"
                     "不用再发账号、密码或验证码。", handoff=True)
    if (previous in {"问题澄清", "登录排查", "网站密码", "账号确认"} and short == "id") or re.fullmatch(r"(?:显示|提示)?异常[,。]?id", short):
        return Reply("账号确认", "请问是 Apple ID、网站账号，还是订单 ID 出现异常？"
                     "只需说出类型和提示内容，不要发账号、密码或验证码。")
    if re.fullmatch(r"(?:你们的|教程里的|共享的)?(?:i?os)?(?:苹果商店|苹果|apple|appstore|美区|共享)的?(?:id|账号|账户)"
                    r"(?:现在)?(?:全都|全部都?|都)(?:提示|显示)?异常了?(?:[,。]?(?:咋回事|怎么回事|怎么办))?", short):
        return Reply("商店复查", "请先停止反复登录 App Store。若是教程里的下载账号，付费后可刷新原网站的 iOS 教程。"
                     f"{UPDATE_NOTICE}工作人员会核实多个账号异常的情况，请勿发送账号、密码或验证码。", handoff=True)
    if previous in _LOGIN_WARNINGS and re.fullmatch(
        r"(?:我|也|一直|还是|现在|依然|仍然|试了|,){0,5}" + _EXIT_FAILURE + r"了?", short
    ):
        return _LOGIN_REVIEW
    if re.fullmatch(r"(?:你好|请问|您好|,){0,3}(?:教程里?的?|下载用的?|共享的?|商店的?)?"
                    r"(?:苹果|apple|appstore)?(?:账[号户]|id)(?:是|每天|一般)?几点(?:会|才)?"
                    r"(?:自动)?(?:更新|更换|刷新)(?:一次|的|吗)?", short):
        return Reply("账号更新时间", f"如果您问的是下载用的苹果账号，{UPDATE_NOTICE}{TUTORIAL_STEPS}{STORE_SAFETY}")
    if (re.search(r"(?:appstore|苹果商店)(?:的|外网|外区|美区|海外|共享|下载){0,3}(?:账[号户]|id)", short)
            and re.search(r"(?:你们的?)?(?:网站|教程)(?:里|里面|上|提供)的(?:这|那)?(?:[两二三四五2-5]个)?$", short)
            and not re.search(r"自己的|个人|网站登录|不是|没有|未登录", short)):
        return STORE_LOGIN_REPLY

    # An Apple ID alone does not identify the login location. Ask once before
    # treating a reported mistake outside the App Store as a potential lockout.
    mistaken = re.search(r"(?:登(?:录)?错|误登|不小心登).{0,12}(?:apple|苹果)(?:id|账[号户])", short)
    if mistaken and re.search(r"(?:没(?:有)?|不是|并非)登(?:录)?错|如果|假如|密码", short):
        mistaken = None
    if mistaken or previous in _LOGIN_WARNINGS:
        location = short[mistaken.end():].lstrip(",。") if mistaken else short
        if re.fullmatch(r"(?:我)?(?:不是在?|不在)(?:苹果|应用)?(?:商店|(?:app)?store)(?:里|登录的|登的|的?账号)?"
                        r"|我?(?:不小心)?(?:登(?:录)?到|在)(?:手机|系统)?设置里(?:面)?(?:登录?的?|了)?"
                        r"|(?:共享|下载)?账号显示在(?:手机|系统)?设置(?:顶部|最上面)"
                        r"|(?:是|显示|提示)?在?(?:手机)?(?:苹果|系统)?设置(?:里(?:面)?|顶部|最上面)?"
                        r"(?:(?:还|仍然|一直)?(?:显示|登录)(?:的|着)?)?是?(?:(?:别人的|陌生的?|共享的?|那个|该)(?:账[户号]|id)?)?"
                        r"|(?:手机|设备)?(?:提示|出现|显示)?了?激活锁", location):
            return _WRONG_SYSTEM_LOGIN
        if re.fullmatch(r"(?:只是|是|仅在|只在|在)?(?:苹果|应用)?(?:商店|appstore)(?:里|登录的|登的)?"
                        r"|(?:手机|系统)?设置(?:里|顶部|最上面)?(?:显示的?)?是我自己的?(?:账[户号]|id)?", location):
            return Reply("商店退出", "如果仅在 App Store 登录了下载账号，请在商店头像页退出该账号。"
                         "请保留系统设置中的个人账号，不要在设置里登录下载账号，也不要发送密码或验证码。")
        if mistaken:
            return Reply("登录位置确认", "请先停止操作。登错的账号仅显示在 App Store 头像页，还是出现在手机系统设置顶部？"
                         "请只说明位置，不要发送账号、密码或验证码，也不要抹掉设备。")

    if re.fullmatch(r"(?:我|在|你好|您好|,){0,3}登录(?:苹果|apple)(?:id|账[号户])?(?:时|后|一直|提示|显示|发生){0,4}"
                    r"(?:未知错误|错误|出错|失败)", short):
        if previous in APPLE_TOPICS:
            return STORE_REVIEW if previous == "商店登录" else STORE_LOGIN_REPLY
        return Reply("登录排查", "请问是 App Store 里的下载账号，还是您自己的 Apple 账号？"
                     "请只说明登录位置和打码后的报错，不要发送账号、密码或验证码。")
    if previous in APPLE_TOPICS | {"登录排查"} and re.fullmatch(
        r"(?:我说的|我指的)?是?(?:安装|下载)(?:小火箭|shadowrocket)(?:用)?的(?:账[号户]|id)", short
    ):
        return Reply("商店登录", "明白，是在 App Store 下载 Shadowrocket 用的账号。"
                     "请只告诉我页面提示的是密码错误、账号锁定，还是其他报错。不要发送账号、密码或验证码。")
    if previous == "商店登录":
        # Correcting the subject is not evidence of another login attempt.
        account = r"(?:我[说指问]的)?是?共享的?(?:苹果|apple)?(?:账[号户](?:id)?|id)(?:不能用|用不了)?"
        correction = r"不是(?:节点|网络|线路)(?:的?问题)?"
        if re.fullmatch(r"(?:我[说指问]的)?是?(?:原?网站|官网|网页)的?账[号户](?:不能用|用不了)(?:[,。]?" + correction + r")?", short):
            return WEBSITE_LOGIN_REPLY
        if re.fullmatch(account + r"[,。]?" + correction + "|" + correction + r"[,。]?" + account, short):
            return Reply("商店登录", "明白了，是 App Store 里的共享账号。是点登录时就失败，还是登录后点下载才失败？"
                         "回复「登录失败」或「下载失败」即可，请勿发送账号、密码或验证码。")
        if re.fullmatch(r"(?:我|已经?|试了|试过|又|重新|还是|仍然|依然|,){0,5}"
                        r"(?:刷新(?:了|过)(?:教程)?|重试(?:了|后|过)|点?登录|(?:登录后)?点?下载)(?:了|就|才|时|的时候|后|还是|仍然|依然|也|,){0,4}"
                        r"(?:失败|不行|没用|用不了|没有反应|没反应)了?", short):
            return STORE_REVIEW
    if ((previous in APPLE_TOPICS or "共享账号" in text) and re.search(r"被锁|锁定|禁用", text)
            and re.search(r"(?:重置|重制|更改|修改)密码", text)
            and not re.search(r"网站|官网|网页|邮箱|自己的|个人|支付", text)):
        return Reply("商店复查", "请先停止尝试登录，不要重置共享账号的密码。工作人员会核实下载账号状态。"
                     "如需补充，请只发打码后的 App Store 报错，遮挡账号、密码和验证码。", handoff=True)

    reset_target = r"(?:(?:修改|更改|重置|重制|找回)密码|密码重置)的?(?:网址|页面|网页|链接)"
    failed = r"(?:打不开|无法打开|点不开|失效|过期)"
    broken_reset = (re.search(reset_target + r"(?:还是|一直|仍然|也)?" + failed + "|" + failed + reset_target, text)
                    or previous in {"网站密码", "密码链接排查"} and re.fullmatch(
                        r"(?:我|还是|一直|也|现在){0,3}(?:打不开|点不开|无法打开)(?:邮件里?的?|重置的?)?"
                        r"(?:链接|网址|页面)(?:怎么回事|怎么办)?"
                        r"|(?:修改|更改|重置|找回)密码(?:还是|仍然)?(?:打不开|无法打开|点不开)", short))
    if previous == "密码链接排查" and (broken_reset or re.fullmatch(
        r"(?:我|最新的|新的|重置|邮件里的|链接|网址|页面|试了|,|还是|也|仍然|依然){0,6}(?:打不开|无法打开|失效|过期)了?", short
    )):
        return Reply("密码链接核实", "先不用再点失效的链接。请只提供原网站域名和打码后的错误提示，工作人员会核实重置页面。"
                     "不要发送完整链接、密码或验证码。", handoff=True)
    if broken_reset and not STORE.search(text):
        return Reply("密码链接排查", "旧链接打不开时，请在原网站重新申请一次密码重置，只使用最新一封邮件，"
                     "在系统浏览器打开。若仍打不开，请只告诉我报错提示，不要发送重置链接、密码或验证码。")
    return _reset_mail_followup(text, previous)


def account_followup(text, previous):
    """Distinguish an action requiring staff from advice on self-service."""
    login = _login_followup(text, previous)
    if login:
        return login
    short = text.strip("啊呀呢哦。!?,…")
    if previous == "商店登录" and short in {"我是这样做的", "我是这么做的", "我就是这么做的"}:
        return Reply("商店登录", "您已按教程操作。现在是登录时提示账号锁定、要求验证，还是登录后无法下载？"
                     "只需告诉我具体提示，不用发账号和密码。")
    if previous == "入口确认" and re.search(
        r"(?:之前买|原来买|原套餐|购买过|还有.{0,4}到期).{0,45}(?:找不到|没找到|不见了|没了)", short
    ) and not re.search(r"如果|假如|要是", short):
        return Reply("权益核实", "我会请工作人员核对原订单所属的网站和套餐有效期。已经发过的资料不用重发，"
                     "请先不要再次付款。", handoff=True)
    if previous == "账号确认" and re.fullmatch(r"(?:台区|外区|海外|美区)?(?:苹果|apple)id", short):
        return STORE_LOGIN_REPLY
    if re.fullmatch(r"(?:安卓|android)(?:的)?(?:下载好了|安装好了)?(?:可以|能)打开[,。]?"
                    r"(?:但是?|可是)?win(?:dows)?(?:10|11)?的?(?:打不开|点不开|无法启动)", short):
        return Reply("电脑启动", "安卓端能打开，请先保留现有配置。Windows 上是安装包打不开，还是客户端安装后无法启动？"
                     "如有提示，请只发打码后的错误文字或截图，不要关闭系统防护。")
    if re.fullmatch(r"(?:我|的|兔子冲浪|云猫|萌猫|灵溪|电脑|windows|安卓){0,6}(?:客户端|软件|app)"
                    r"下载(?:了|好了|完了)[,。]?点(?:了|开)?没(?:有)?反应(?:是为什么|怎么办)?", short):
        return Reply("启动排查", "请先确认是双击安装包没有反应，还是安装后启动客户端没反应。"
                     "请补充所用系统和页面提示，不要关闭安全防护。")
    if previous in {"流量与周期", "流量核对", "付款未生效"} and "@" in text and re.fullmatch(
        r"(?:mac(?:os)?|ios|iphone|win(?:dows)?(?:10|11)?|安卓|android|灵溪|灵犀|兔子冲浪|云猫|萌猫|加速器|[,。]){1,6}",
        re.sub(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", "", short),
    ):
        return Reply("资料补充", None, silent=True)
    if previous == "商店登录" and short in {"我应该怎么弄", "怎么办", "怎么搞", "这个怎么处理下", "怎么处理"}:
        return Reply("下载方式核对", "请先停止反复登录。刷新原网站的 iOS 教程后，是没有可用账号，还是 App Store 提示锁定或验证失败？"
                     "只说提示即可，不用提供账号或密码。")
    if previous == "下载方式核对" and short in {"还是没有可用账号", "没有可用账号"}:
        return Reply("下载核实", "我会请工作人员结合前面的问题核对下载方式。请勿发送账号、密码或验证码。", handoff=True)
    if re.fullmatch(r"(?:我|又|刚|刚刚|重新|再){1,5}(?:买|购买)了?(?:一个|一次|套餐|会员)?[,。]?"
                    r"(?:然后呢[,。]?)?账[号户]还是(?:跟|和)?(?:原来|之前|上次)的?(?:一模)?一样", short):
        return Reply("账号购买核对", "先不要重复购买。您说的是购买网站的登录账号，还是 iOS 教程里的下载账号？"
                     f"如果是下载账号，付费后刷新原网站的 iOS 教程即可。{UPDATE_NOTICE}请勿发送账号或密码。")
    if previous == "账号购买核对" and re.fullmatch(r"(?:不带|怎么|也太)?(?:这么|这么做也太)?坑(?:人)?的?吧?", short):
        return Reply("购买核实", "抱歉让您有这样的体验。请先不要再付款，工作人员会核对购买记录和您看到的账号页面。"
                     "如有重复扣款，请只补充付款时间，不要发送完整凭证。", handoff=True)
    if re.fullmatch(r"(?:我的?)?账[户号]还是原来的(?:吗|么)?", short):
        return Reply("账号确认", "您问的是原网站的登录账号，还是新站需要重新注册？"
                     "请告诉我当前网站名称和要操作的步骤，不要发送账号或密码。")
    if re.fullmatch(r"(?:(?:要不|麻烦|请|能否|可以|你|您|帮我|给我){1,5}开(?:通)?(?:一下|个)(?:会员|套餐)?[,。]?"
                    r"我试(?:一下|试)(?:看)?(?:还)?(?:断不断|能不能用|行不行)了?|"
                    r"(?:请|麻烦)?(?:帮我|给我)(?:开通?|加)(?:个|一下)(?:会员|套餐)(?:我)?(?:先)?试(?:用|试|一下))", short):
        return Reply("试用核实", "试用和开通需要工作人员核实。请先不要重复下单，已有的注册信息不用再发。", handoff=True)
    if re.fullmatch(r"(?:你好[,。]?)?(?:推特?|twitter|x)在(?:苹果|应用|app)?(?:商店|store)下载不了", short):
        return Reply("商店搜索", "是商店里搜不到应用，还是点下载后报错？请告诉我设备系统和商店提示，"
                     "不要发送账号、密码或验证码。")
    if re.fullmatch(r"(?:请问|你好|,){0,3}(?:(?:有没有|有|还有|在哪|哪里|怎么|如何)"
                    r"(?:其他|别的)?(?:渠道|地方|途径)?(?:可以|能)?下载(?:推特|twitter|x)(?:吗|app)?"
                    r"|(?:发|给)我一?个(?:安卓|苹果)?(?:推特x?|twitter|x)的?下载(?:链接|网址)?)", short):
        return Reply("应用下载", "请在设备的官方应用商店搜索 X（原 Twitter），核对应用名称和开发者。"
                     "若在 App Store 搜不到，请先核对商店地区和页面提示。不要安装陌生来源的安装包或发送账号密码。")
    if re.fullmatch(r"(?:你好|请问|您好|,){0,3}(?:怎么|如何)(?:在网站)?注册[?。!]*", text):
        return Reply("注册", "请在要使用的网站首页选择注册，用能接收验证邮件的邮箱完成注册。已有订单请先核对原购买网站，不用重复注册。")
    if re.fullmatch(r"(?:我|现在|一直|但是|还是|又|提示|显示|都){0,4}登(?:上去|录后|录时|录)(?:一直|提示|显示|都|就){0,4}(?:错误|出错|失败)[啊。!?,]*", text):
        return Reply("登录排查", "出错的是网站登录页、客户端，还是 App Store？请只告诉我页面名称和报错提示，不要发账号、密码或验证码。")
    if re.search(r"(?:苹果商店|appstore).{0,12}(?:找不到|没有|搜不到|搜不出来|搜索不到)"
                 r"(?:flclash|clash|shadowrocket|小火箭)(?:应用|软件)?(?:[?。!,啊呀呢]|$)", text):
        return Reply("商店搜索", "请先对照原网站「使用教程」的 iOS 页面，核对 App Store 里的应用全名、"
                     "开发者和当前商店地区。若搜不到，请只告诉我教程中的应用名称和商店提示。"
                     "请勿安装来源不明的同名应用，也不要发送密码或验证码。")
    if re.search(r"(?:港区|美区|台区|商店|appstore).{0,16}(?:找不到|没有|搜不到|搜不出来)(?:chat)?gpt", text):
        return Reply("商店搜索", "请先确认是 App Store 搜不到应用，还是已安装但打不开。"
                     "商店上架情况以当前商店页面为准，若已安装，请补充打开后的提示。")
    if re.fullmatch(r"(?:还是|仍然)(?:一样|同样)的?问题[,。]?(?:我|是|需要|要|应该|必须){0,4}"
                    r"重启(?:一下)?(?:ipad|iphone|手机|平板|设备)吗[。!?]*", text):
        return Reply("问题复发", "可以重启设备一次，已试过就不用再重启。如果是登录验证失败，请先暂停登录。"
                     "我会请工作人员结合之前的报错核实，请勿发送账号、密码或验证码。", handoff=True)
    if re.search(r"(?:还是|仍然)一样.{0,12}(?:重启|重装)|(?:登录后|登录了).{0,8}(?:仍然|还是)无法工作", text) and not re.search(
        r"升级|更新完|更新后|系统设置|账号|验证码|付款|支付", text
    ):
        return Reply("问题复发", "先别重复安装。请告诉我卡在网站登录、客户端启动、导入订阅还是连接后的访问，"
                     "以及当前错误提示。工作人员会结合上文核实，已发过的信息不用重发。", handoff=True)
    if re.search(r"(?:续费|充值)(?:了|之后|以后|后){1,2}(?:就|总是|经常|一直|反复){1,4}出现(?:这个|这种|同样的)问题", text):
        return Reply("续费后复查", "先不要重复付款。请确认是套餐状态没更新，还是套餐有效但客户端仍反复出错？"
                     "工作人员会结合上文核对，已经提供的资料不用重发。", handoff=True)
    if re.search(r"(?:麻烦|请|帮忙|帮我|给我|能否帮我){1,4}(?:帮我|给我)?重置(?:一下|下)?(?:本月|套餐)?流量", text) and not re.search(
        r"不用|不要|不需要|不想|怎么|如何|自己|如果|假如", text
    ):
        return Reply("流量核对", "重置流量需要先核对套餐规则和重置日期，工作人员会继续跟进。"
                     "请提供购买网站和套餐名称，已经提供过的不用重发。", handoff=True)
    if re.search(r"(?:看不见|看不到|查不到|查一下|帮我查|你们那边|你那边).{0,10}(?:我|已|刚).{0,4}(?:续费|付款|充值|支付)了", text):
        return Reply("到账核实", "请勿重复支付。工作人员会核对本次付款和套餐生效情况。"
                     "如尚未提供，请补充购买网站、付款时间及订单号末几位，截图请遮挡支付信息。", handoff=True)
    if re.search(r"流量.{0,18}(?:结转|累积|累计|转到下个月|清零)|(?:结转|累积).{0,8}流量", text):
        return Reply("流量结转", "请在原网站查看该套餐的流量重置日和结转说明。若写明每个周期清零，"
                     "剩余流量不会转到下个周期。若未写明，请告诉我网站和套餐名，方便核实。")
    if re.search(r"(?:购买|买|付费|开通)(?:套餐|会员)?[了后以,]{0,4}才(?:可以|能)(?:下载|订阅|使用)", text):
        return Reply("开通前咨询", "下载客户端和使用订阅是两步。请先查看网站的设备教程，下载入口以教程为准。"
                     "需要生效的套餐才能使用订阅，付费后请刷新教程页面再导入。已有套餐无需重复购买。")
    if (previous == "开通前咨询" and re.fullmatch(
        r"我?(?:刚|已经|已)?(?:买|购买|支付|付款|开通)了(?:套餐|会员)?[,。]?(?:然后呢|下一步呢?|接下来呢?|怎么用)[啊呀?。!]*", text
    )):
        return Reply("开通与导入", "订单已生效后，刷新原网站对应系统的使用教程。"
                     "已装客户端就直接看最后一步，导入订阅并更新节点。现在是还没有下载，还是导入时卡住了？")
    if "商店下载费用" in FAQ and re.search(r"(?:(?:苹果|美区|外区|apple|appstore|商店).{0,14}下载|小火箭|shadowrocket).{0,6}(?:收费|要钱|花钱|付费|还要买)", text):
        return FAQ["商店下载费用"][1]
    if re.search(r"(?:苹果商店|appstore).{0,15}(?:语言|英文|中文)", text):
        return Reply("商店语言", "请先确认只有 App Store 的文字变化，还是系统设置也变了。"
                     "如果只是商店界面，请检查当前商店账号及地区，下载后退出共享账号并换回自己的账号。不要在系统设置里登录共享账号。")
    if re.search(r"(?:手机|平板|电脑).{0,24}(?:手机|平板|电脑).{0,18}(?:其他账[户号]|互相影响|有影响)", text):
        return Reply("设备限制", "不同设备可按各自的系统教程选择客户端。使用同一订阅时，请留意套餐允许的同时在线设备数。"
                     "请只在 App Store 使用下载账号，不要把它登录到系统设置里。")
    if (previous == "商店登录" and re.search(r"(?:都试|都尝试|换了|也试).{0,10}(?:不行|没用|失败|这样)", text)
            and not re.search(r"网站|网页|节点|线路|网络|支付|如果|没试", text)):
        return STORE_REVIEW
    if re.search(r"(?:共享|外区|苹果|美区|apple).{0,10}(?:账号|账户|id).{0,8}(?:冻结|被封)", text) and not re.search(r"自己的|个人|网站账号", text):
        return STORE_REVIEW if previous == "商店登录" else STORE_LOGIN_REPLY
    if previous in {"导入失败", "导入未跳转", "订阅操作"} and re.search(r"(?:按照?|照着).{0,6}教程.{0,7}(?:来的|操作的|做的|还是)", text):
        return Reply("导入状态核对", "按教程操作后，是点导入没跳转，还是已经打开客户端但更新失败？"
                     "请告诉我卡在哪一步和报错文字。截图请遮挡订阅地址和二维码。")
    return None


_POSSIBLE_ONLY = re.compile(r"如果|假如|万一|要是|假设|还?没(?:有)?试|还?没(?:有)?测试|尚未尝试")
_RECOVERED = re.compile(r"(?:现在|后来|最后(?:一个)?|已经|又)?(?:成功了|正常了|能用了|解决了|可以用了|可以了|好了)(?:,?谢谢)?[。!]*$")
_UNPAID_IMPORT = re.compile(r"(?:还?没(?:有)?|尚未|未)(?:买|购买|付费|付款|开通)(?:套餐|会员)?")


def _link_problem(text, previous):
    """The destination matters more than generic words like '网址' or '打不开'."""
    if not re.search(r"打不开|点不开|无法打开|无法访问|进不去|网址无效|点不进", text):
        return None
    if re.search(r"网站首页|官网首页|付款|支付|密码|重置|如果|假如", text):
        return None
    import_link = re.search(r"(?:导入|订阅).{0,8}(?:链接|地址|网址|url)|(?:链接|网址).{0,8}导入不了", text)
    if import_link or (previous in {"导入失败", "导入未跳转", "导入状态核对", "订阅操作"} and re.fullmatch(
            r"(?:这个|那个|新的)?(?:链接|地址|url)(?:还是|依旧|也)?(?:打不开|点不开|无法打开)[了啊呀呢。!?]*", text)):
        if _UNPAID_IMPORT.search(text):
            return Reply("开通前查看", "请先确认原网站是否已有生效的套餐。未开通时可能无法导入，已有订单请先核对状态，不用重复购买。")
        if (previous == "导入未跳转" and re.search(r"都试过|[两二2]个.{0,6}都打不开|手动.{0,8}也", text)
                and not (_POSSIBLE_ONLY.search(text) or _RECOVERED.search(text))):
            return Reply("导入复查", "我会请工作人员核实导入入口。请确认原网站的套餐是否已生效，"
                         "以及有没有试过在客户端从剪贴板导入。已经试过不用再试，请勿发送订阅链接或二维码。", handoff=True)
        return Reply("导入未跳转", "订阅地址用于客户端导入。请确认套餐已生效，用系统浏览器打开对应教程，"
                     "如果一键导入没有跳转，请复制订阅地址，在客户端从剪贴板导入。不要把地址或二维码发到聊天里。")
    if re.fullmatch(r"(?:你好|请问|我的|网站|官网|首页|的|苹果|ios|使用|,){0,6}教程(?:页面|链接)?"
                    r"(?:一直|还是|也)?(?:打不开|无法打开|无法访问|点不开|进不去|点不进去)[了呀啊。!?]*", text):
        return Reply("教程位置", "请用购买时的邮箱登录原网站，确认套餐已生效，再刷新「使用教程」页面。"
                     "已经付费不用重复购买。请告诉我是页面无法加载、提示购买，还是找不到对应设备的教程。")
    if re.search(r"小火箭|shadowrocket", text) and re.search(r"下载.{0,8}网址无效|无法下载.{0,8}网址", text):
        return Reply("下载受阻", "请从原网站刷新 iOS 教程，核对下载入口。是进入 App Store 前就显示网址无效，"
                     "还是打开商店后提示应用不可用？请只提供报错文字，不用发链接或账号。")
    if previous in APPLE_TOPICS | {"登录排查", "商店验证提示"} and re.fullmatch(
        r"(?:上面|刚刚|刚才)?(?:智能客服|客服|你们?)给的(?:网页|链接)打不开[了啊。!?]*", text
    ):
        return Reply("链接确认", "打不开的是登录网站、iOS 教程，还是下载页面？请只说页面名称，"
                     "不要粘贴带参数的链接。若要查看下载账号，请在付费后的原网站刷新 iOS 教程。"
                     f"{UPDATE_NOTICE}")
    return None


def account_or_service_reply(text, previous_topic, paid):
    # Narrow cases that generic login, price and connectivity keywords swallow.
    reported = not (_POSSIBLE_ONLY.search(text) or _RECOVERED.search(text))
    if (re.search(r"(?:手动和一键|一键和手动)(?:导入)?都(?:不行|失败|没用|无法导入)", text)
            and "导入" in text and reported and not _UNPAID_IMPORT.search(text)):
        return Reply("导入复查", "手动和一键导入都已尝试，先不用重复操作。工作人员会核实订阅状态和导入报错。"
                     "请只补充尚未提供的设备系统和网络类型，不要发送订阅地址或二维码。", handoff=True)
    comparison = re.search(
        r"(?:(?:热点|流量|wi[-‐]?fi|宽带|校园网|电信|移动|联通).{0,14}(?:热点|流量|wi[-‐]?fi|宽带|校园网|电信|移动|联通)"
        r"|[两2多][个种]网络).{0,6}都(?:试过|试了|失败|不行|超时|连接?不上|用不了|不能用)", text
    )
    if comparison:
        # A question about a possible result isn't a test. A request for help
        # after a reported failure ("都超时，能处理吗") still needs attention.
        if re.search(r"(?:是不是|是否|会不会|有没有可能|没(?:有)?说|并?不是|还没换)[^,。]{0,14}$",
                     text[:comparison.end()]) or re.fullmatch(r"了?是?吗[?。!]*", text[comparison.end():]):
            return Reply("网络对照结果", "请以实际测试结果为准。是两种网络都失败，还是只有一种网络异常？"
                         "如果还没测试，可以用同一节点分别试一次。")
        if re.search(r"[,。](?:现在|已经|重启后|后来|刚才)(?:就|已)?(?:恢复了|恢复正常了?|正常了|好了|能用了)(?:,?谢谢)?[。!]*$",
                     text[comparison.end():]):
            return Reply("确认或致谢", None, silent=True)
    if reported and (comparison or re.search(
        r"(?:重新导入了|更新订阅过了|都试过了).{0,5}(?:也|还是|仍然)(?:不行|没用|连不上|不能用)"
        r"|(?:已重启|重启过了|重启了|重启(?:手机|电脑|设备|客户端)?后).{0,12}(?:节点.{0,4}超时|连接?不上|无法连接|还是没(?:有)?网)", text
    )):
        return Reply("排查后核实", "您已做过排查，请只补充尚未提供的设备系统、客户端名称和打码后的报错，工作人员会继续核实。请遮挡订阅链接和二维码。", handoff=True)
    if HIGH_LATENCY.search(text) and not re.search(
        r"(?:验证码|邮件|到账|支付|付款|订单|客服|回复)(?:的|有|有点)?延[迟时]|套餐对比|哪个套餐|延迟[高大](?:还是|吗)", text
    ):
        return SPEED_REPLY
    question = _order_question_reply(text, previous_topic)
    if question:
        return question
    link = _link_problem(text, previous_topic)
    if link:
        return link
    if re.fullmatch(r"(?:请|麻烦|能不能|可以|给我|发我|一个|个){1,6}买账[户号]的?(?:网址|链接)[吗。!?]*", text):
        return Reply("账号确认", "您是想购买网站套餐，还是想找下载应用用的 Apple 账号？"
                     f"如果是下载应用，{TUTORIAL_STEPS}{UPDATE_NOTICE}请勿发送密码。")
    if previous_topic == "更新订阅" and re.fullmatch(r"(?:我|还|需|是|要|必须){0,5}重新下载(?:客户端|软件)?[吗么。!?]*", text):
        return REIMPORT
    if re.search(r"(?:原本|原来|剩下|剩余)的?(?:天数|时长).{0,7}(?:不能更新|没更新|没加回来|不对|没了)", text):
        if not reported:
            return Reply("流量与周期", "请以订单上的生效时间和套餐到期日为准。如果剩余时间与页面说明不一致，"
                         "先不要重复付款，可让工作人员核对原订单。")
        return Reply("权益核实", "请先不要再次续费。工作人员会核对原套餐剩余天数与新订单的生效日期。"
                     "如已提供订单信息就不用重发。", handoff=True)
    if (previous_topic in {"付款未生效", "续费后流量", "流量核对"} and re.search(
            r"(?:额度|套餐|订阅).{0,6}没到期.{0,14}(?:流量|额度|\d+[gmt]b?).{0,4}用完", text)
            and not re.search(r"为什么|怎么|哪里|未用完|没有用完", text)):
        return Reply("流量与周期", "套餐有效期和流量重置日可能不同。请先核对原网站的新订单是否已生效、"
                     "下次流量重置日是哪天。已付款不用重复购买。如果已过重置日仍未恢复，请告诉我。")
    if re.search(r"(?:win(?:dows)?7|win七)(?:系统|电脑|的|[,。]){0,3}.{0,6}(?:怎么操作|能用吗|怎么下载|装哪个|能不能用|支持吗)"
                 r"|(?:能不能用|支持|兼容)win(?:dows)?7", text):
        return Reply("系统版本核对", "请先在购买网站的 Windows 教程核对客户端的最低系统要求。"
                     "若未列出 Windows 7，请告诉我客户端名称和系统是 32 位还是 64 位，工作人员会核实兼容性。请勿安装来源不明的旧版本。")
    if re.search(r"(?:下载|安装)(?:完了?|好|完成|了|以后|之后|后).{0,12}(?:打不开|闪退|启动不了|无法运行)"
                 r"|(?:下载|安装).{0,10}(?:打不开|闪退).{0,10}(?:没|无).{0,5}(?:提示|报错)", text):
        return Reply("启动排查", "请确认是安装包点不开，还是安装后的客户端无法启动。请告诉我客户端名称、系统版本，"
                     "以及打开时是闪退、没反应还是有提示。若系统拦截，请先保留安全防护，发打码的提示截图核实。")
    for name in ("更新后故障", "应用访问", "续费与升级", "套餐对比", "部分线路异常", "网络切换", "校园网络", "原套餐核实",
                 "已连接无法访问", "开通与导入", "手机注册", "节点测速"):
        entry = FAQ.get(name)
        if entry and entry[0].search(text):
            return entry[1]
    if LOGIN.search(text) or BARE_PASSWORD_ERROR.fullmatch(text) or re.search(
        r"(?:共享|外区|海外|商店|提供的).{0,5}(?:账号|账户|id|号).{0,9}(?:密码|失效|异常|错误|不能用|用不了)"
        r"|验证失败|未知错误|(?:账号|账户).{0,6}(?:都不管用|登不進|登录都失败)|id异常", text
    ):
        if (STORE.search(text) or re.search(r"商店|提供的|给的|下载|几个账号", text)
                or previous_topic in APPLE_TOPICS and not re.search(r"网站|官网|网页|邮箱|支付|订单|自己的|个人", text)):
            return STORE_REVIEW if previous_topic == "商店登录" else STORE_LOGIN_REPLY
        if previous_topic == "登录排查":
            return Reply("登录复查", "请发一张只保留页面名称和报错提示的打码截图，工作人员会核实登录问题。请遮挡账号、密码和验证码。", handoff=True)
        return Reply("登录排查", "请问是原网站、教程里的 App Store 下载账号，还是个人 Apple 账号无法登录？请说明报错出现在哪个页面，不要发送密码或验证码。")

    if re.search(r"流量.{0,9}(?:重置|用完|清除|负数|剩余|还有多少|不对|异常|用得|用的|没了)|(?:重置|重制|没|剩余).{0,5}流量|提前开启|额度用完", text):
        return Reply("流量核对", "请在原网站的套餐页核对已用流量、剩余流量、重置日和到期日。续费与重置流量可能是不同操作，提前开启下个周期前请先看页面说明。若无法重置或数值异常，请提供网站域名、注册邮箱和打码截图供人工核实。")
    if re.search(r"几[个台]设备|设备.{0,5}(?:限制|同时|几[个台])|[两一二三四五六七八九十\d]+[台个](?:设备|客户端)|同时.{0,6}(?:用|登录|连接)", text):
        return Reply("设备限制", "请查看原网站套餐详情中的设备数或同时在线限制。不同套餐的计算方式可能不同，请发网站名称和套餐名称，方便核实多台设备能否同时使用。")
    if re.search(
        r"(?:网站|官网|网页|网址|域名|教程).{0,8}(?:打不开|无法打开|进不去|失效|点不进)"
        r"|(?:打不开|进不去|给我|发我|无法进入).{0,10}(?:网站|官网|网页|网址|教程|链接)"
        r"|(?:新|最新|官方|原来)的?(?:网址|域名|官网)|官网(?:网址|地址|域名)|网址[是在呢]|(?:网址|链接).{0,8}(?:给我|发我)", text
    ):
        return Reply("网站入口", "请告诉我原网站名称或您记得的域名，方便核实对应入口。若已有完整网址，请复制到系统浏览器打开，并切换 Wi-Fi 或手机流量测试。请勿发送带登录凭据的链接。")

    if re.search(
        r"(?:导入|订阅|更新配置|获取节点).{0,28}(?:失败|不了|不进|不成功|没反应|错误|报错|空白|无法|没有|不显示|没用|无效|不行|过期|显示这样|一大串英文|跳转|邮件里启动)"
        r"|(?:不能|无法|没法).{0,5}(?:导入|订阅|更新|获取节点)|没(?:有|看到)节点|节点导不进"
        r"|(?:tls|tsl|ssl|主机名|url|证书).{0,12}(?:错误|无效|失败)|无效的配置", text
    ):
        return Reply("导入失败", "请先在原购买网站确认套餐已生效，再按对应系统的教程重新复制订阅，在客户端手动导入并更新。若列表仍为空或报错，请切换手机热点测试，并发客户端名称和打码后的错误截图。请勿发送订阅链接或二维码。", check_renewal=not paid)
    if re.search(r"(?:下载|安装|软件|客户端|程序|桌面|app).{0,12}(?:不了|不下|失败|打不开|点不开|无法运行|运行不了|无法启动|拦截|不适配)|无法下载|开发者未验证|老版本", text):
        return Reply("下载安装", "请问是下载失败、安装失败，还是安装后打不开？请发设备系统版本、客户端名称和打码后的报错截图。请从原网站教程选择匹配系统的版本，遇到安全拦截请先核实来源，不要关闭系统防护。")
    if re.search(r"超时|timeout|没(?:有)?网(?:络)?|连接?不上|链接不上|连不了|(?:无法|没办法)连接?|不能用|没法用|无法使用|用不了|不好使|全挂|没几个能用|(?:节点|连上|vpn).{0,10}(?:没数字|没反应|打不开|不行|失效|error|加载不出)", text):
        return Reply("连接故障", "请先在客户端更新订阅并测试延迟，选有延迟数值的节点连接。如果全部超时，切换 Wi-Fi 和手机热点各试一次。若仍无法连接，请只补充尚未提供的设备系统、客户端名称、网络运营商和打码后的节点列表截图。", check_renewal=not paid)
    if previous_topic == "已购买" or paid:
        if re.search(r"(?:小火箭|shadowrocket|clash|客户端|软件|app)", text) and re.search(
            r"未安装|没(?:有)?(?:下载|装)|删掉了|卸载了|已经删除", text
        ):
            return Reply("恢复客户端", "请用购买套餐的邮箱登录原网站，打开「使用教程」，按当前设备的教程安装客户端，再按最后一步导入订阅。已有生效套餐无需重复购买。")
        if CLIENT_INSTALLED.search(text) and not re.search(r"怎么续费|还没续费|如何续费|续费多少钱", text):
            return REIMPORT
    if re.search(r"(?:怎么|如何|在哪).{0,5}重新导入(?:订阅|节点|配置)?|续费.{0,10}(?:重新下载|重新安装|导入|怎么用|怎么使用|下一步|怎么操作)", text):
        return REIMPORT
    if re.search(r"如何更新|怎么更新|更新节点|刷新订阅|更新订阅", text):
        return Reply("更新订阅", "同一网站续费后，通常可在客户端的订阅或配置列表中找到原订阅，点击更新或刷新，再选择节点连接。若订阅地址已更换，请从原网站重新导入。找不到更新入口请告诉我客户端名称。")
    invitation = FAQ.get("邀请链接")
    if invitation and "邀请链接" in text and re.search(r"怎么使用|如何使用|怎么用|咋用", text) and invitation[0].search(text):
        return invitation[1]
    if re.search(r"怎么使用|如何使用|怎么用|咋用|怎么下载|如何下载|软件下载|教程|(?:买|付|充值|已付|给钱).{0,8}(?:然后呢|下一步|操作|怎么弄|怎么安装|使用方法)", text):
        return Reply("使用教程", "登录原网站后，在首页下拉找到「使用教程」，选对应设备系统下载客户端。套餐生效后，从同一网站导入订阅，更新后选择节点连接。请告诉我使用的设备和卡在哪一步。")
    if re.search(r"如何注册|注册账号|不能注册|创建账[户号]失败", text):
        return Reply("注册", "请用系统浏览器打开要使用的网站，在登录页选择注册，填写可正常收信的邮箱。若无法提交，请发网站域名和打码后的错误截图，请勿发送密码或验证码。")
    if re.search(r"(?:买|续费|付[费款钱]?|支付)(?:成功|完)?了?(?:套餐|会员)?(?:以后|之?后)?"
                 r"(?:就|马上|立刻|直接|才)?(?:能|可以)(?:直接)?(?:用|使用|连接)(?:吗|么|嘛|[?])", text):
        return Reply("开通前咨询", "请先核对套餐支持的设备和生效时间。套餐生效后，在原网站打开对应设备的使用教程，导入或更新订阅后再连接。已有有效套餐无需重复购买。")
    if re.search(r"怎么收费|优惠(?:码|券)?|月付还是年付|(?:套餐|会员).{0,15}(?:区别|差异|不同|速率)|买一个月", text):
        return Reply("套餐咨询", "不同网站的套餐周期、流量、速率和优惠规则各不相同。请发网站名称和想了解的套餐名称，方便核实。已购买的套餐周期可以在原网站的订单详情中查看。")
    if paid or re.fullmatch(r"(?:刚刚?|已经|我)?(?:购买|续费|买套餐|充值|付款|缴费)了[呀啊呢的。!]*", text):
        return Reply("已购买", "请先不要重复购买。请在原网站核对订单是否已支付，刷新套餐页面。已生效可按使用教程导入或更新订阅。若仍未更新，请发网站域名和订单号给人工核实。")
    if re.search(r"太卡|很卡|卡顿|不稳定|网速慢|太慢|很慢|好慢|选.{0,6}节点|节点.{0,6}(?:选|慢|卡)", text):
        return SPEED_REPLY

    return None


def configured_reply(text, rules, paid):
    # Keep custom keyword replies, but never let a greeting mask a real question.
    greeting = None
    for keywords, reply in rules.items():
        if not isinstance(reply, str):
            continue
        for term in keywords.split("|"):
            key = compact(term)
            if not key or key not in text:
                continue
            if key in ("你好", "您好", "在吗"):
                greeting = reply
                continue
            if key == "进去" or (key == "卡" and re.search("电话卡|银行卡|校园卡|手机卡", text)):
                continue
            return Reply(keywords.split("|")[0], reply)
    if len(text) <= 40 and re.fullmatch(
        r"(?:你好|您好|有人|客服|请问|在吗|在么|吗|在不在|你还在吗|现在有客服|哈喽|滴滴|[,.!?。~])+", text
    ):
        return Reply("问候", greeting or "您好，请问是哪个网站，遇到了什么问题？")
    return Reply("未匹配", None, check_renewal=bool(re.search(r"帮我看一下|套餐到期|到期了|过期了", text)) and not paid)


def _asserted_payment(text, pattern):
    for event in pattern.finditer(text):
        before = text[max(0, event.start() - 16):event.start()]
        after = text[event.end():event.end() + 16]
        if re.search(r"(?:如果|要是|假如|假设|万一|是否|是不是|有没有|一旦|准备|打算|计划|等我|需要).{0,12}$"
                     r"|(?:想|怎么|如何|没(?:有)?|未|不(?:是|想|要|用)?|别)(?:再|能|算|算是|确认)?$", before):
            continue
        if (re.match(r"(?:套餐|会员)?(?:吗|嘛|么|没(?:有)?[?。!]*$|的话|(?:之?后|以后)?(?:才|可以|会(?!员)|就能|能|[?]))", after)
                or re.search(r"(?:^[,。]?(?:但(?:是)?|还|仍然|还是|提示)?|支付|付款|续费|购买|充值)"
                             r"(?:没(?:有)?成功|未成功|失败|不成功)", after)):
            continue
        return True
    return False


def payment_context_at(content, now, previous_at):
    """Keep only the time of a credible payment or remaining term, in seconds."""
    text = compact(content)
    if _asserted_payment(text, _PAYMENT_EVENT) or _asserted_payment(text, REMAINING_TERM):
        return now
    if previous_at is not None and 0 <= now - previous_at < CONTEXT_SECONDS:
        return previous_at
    return None


def _order_question_reply(text, previous_topic):
    """Identify an existing purchase separately from questions about a new plan."""
    site = r"(?:哪一?[个家]?|什么)(?:网站|站点?|平台|加速器)"
    if (re.search(r"(?:订单|账单|付款截图|支付截图|支付记录|付款记录|已付款|已支付|买的|购买的).{0,22}"
                  r"(?:属于|是|来自|对应|归属|请问)" + site, text)
            or re.search(r"(?:忘了?|不记得|记不清|想不起).{0,10}" + site + r"(?:上|里)?(?:买|购买|订购|付款|开通|续费)", text)
            or re.search(r"(?:忘了?|不记得).{0,5}(?:买|购买|付款)(?:套餐)?(?:时)?的(?:网站|站点|平台)"
                         r"|(?:买了|购买了|已付款).{0,10}(?:忘了?|不记得)(?:原来?的?)?(?:网站|站点|平台)", text)
            or re.search(site + r"(?:上|里)?(?:买|购买|订购|付款|开通|续费)的[呀呢啊了?。!]*$", text)
            or previous_topic in {"已购买", "购买后核对", "付款未生效", "订单澄清"} and re.fullmatch(
                r"(?:请问|那)?(?:这笔|这个|这|它)?(?:是|属于|对应)" + site + r"的?[呢呀啊?。!]*", text)):
        return Reply("订单归属", "请先在购买时的邮箱查找订单邮件，核对站点名称，再对照账单里的商户名称。"
                     "仅凭付款截图无法确定网站。仍不确定时，只需提供商户名称和打码后的订单号末几位，工作人员会协助核实。"
                     "请勿发送支付凭证、银行卡号或验证码。", handoff=True)

    plan_context = previous_topic in {"套餐咨询", "套餐对比", "套餐规格", "套餐速率", "月付周期", "价格"}
    if (plan_context or re.search(r"月付|月卡|包月|[一1]个月|按月|套餐|会员", text)) and re.search(
        r"自然月|(?:按|从)(?:购买|开通|生效)(?:日|当日|当天)(?:开始|来)?算|按(?:30天|三十天)(?:来算|算|还是)"
        r"|(?:是不是|会不会)(?:到)?(?:月底|月末)(?:就|会)?(?:到期|清零|重置)|(?:月底|月末)(?:就|会)?(?:到期|清零|重置)吗", text
    ):
        return Reply("月付周期", "月付是否按自然月计算，以对应网站的套餐说明为准。请在订单详情核对生效日和到期日，"
                     "再到用量页查看流量重置日。两者可能不同，不能只按月底推算。页面未说明时，请告诉我网站和套餐名称。")
    if (plan_context or re.search(r"套餐|会员|月卡|包月|买[一1]个月|(?:初|中|高)级版|企业版|vip", text)) and re.search(
        r"(?:速率|带宽|网速|限速|速度)(?:上限|限制)?(?:是|为|有|能到|能达到)?(?:多少(?!钱|元|块|天|秒)|几兆|多大|多快)", text
    ):
        return Reply("套餐速率", "请查看对应网站的套餐详情中标注的速率上限。Mbps 表示连接速率，GB 表示可用流量。"
                     "实际速度还受网络和线路负载影响。页面未注明上限时，请告诉我网站和套餐全名，方便核实。")
    return None
