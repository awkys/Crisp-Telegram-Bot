"""Bounded, per-conversation context. No message bodies or arbitrary rule labels."""

import re
from dataclasses import dataclass, replace
from typing import Optional

from apple_accounts import STORE_SAFETY, TUTORIAL_STEPS, UPDATE_NOTICE
from handoff_followup import before_handoff, clarification_result
from install_followup import install_followup
from navigation import EntryReply
from network_followup import network_followup
from support import (
    APPLE_TOPICS, CONTEXT_SECONDS, EXPIRY_DISPUTE, IMAGE_CONTEXT_SECONDS, NETWORK_TOPICS,
    PAYMENT_TOPICS, STAFF_FOLLOW_UP_SECONDS, STAFF_REQUEST_SECONDS, STORE_LOCATION, STORE_REVIEW, WEBSITE_LOGIN_REPLY,
    Reply, after_transfer, compact, context_topic,
    network_resolved, payment_context_at, route,
)


@dataclass(frozen=True)
class _Memory:
    at: float
    step: Optional[str] = None
    new_site: bool = False
    device: str = ""
    carrier: str = ""
    attempts: tuple = ()
    symptom: str = ""
    entry: Optional[tuple] = None


# Only these locally defined labels can enter the summary sent to staff/the model.
_SETUP = NETWORK_TOPICS | {
    "使用教程", "恢复客户端", "开通与导入", "人工指导导入", "导入操作确认", "安装后导入",
    "订阅操作", "导入状态核对", "安装环境", "下载页面", "下载后操作", "下载安装",
    "启动排查", "网络变化", "设备对比", "地区补充", "人工已迁移",
    "下载受阻", "客户端选择", "应用版本", "速度澄清", "下载速度", "线路列表", "连接步骤",
    "应用访问", "应用下载", "应用更新", "问题澄清", "首次使用", "如何使用", "定位下载", "电脑启动", "安装后打不开",
    "导入保存", "配置授权", "版本核对", "客户端入口核对", "配置模式选择", "iOS配置模式",
}
_KNOWN = _SETUP | APPLE_TOPICS | PAYMENT_TOPICS | {
    "登录提醒", "验证码", "网站密码", "登录排查", "网站登录", "商店退出", "商店验证",
    "网站账号核对", "原站登录", "登录异常", "账号确认", "商店验证提示", "系统验证确认", "个人苹果账号",
    "套餐迁移", "迁移前确认", "续费提醒", "流量核对", "套餐咨询", "套餐对比", "注册",
    "人工待迁移", "人工账号排查", "人工浏览器排查", "人工已指导", "人工跟进", "先前排查",
    "人工优惠说明", "人工密码核实", "微信内打开", "网页要求登录", "苹果", "商店下载费用",
    "网站找回", "网站入口", "订单凭证", "流量与周期", "旧站权益", "密码查询", "退款", "注销",
    "请求重发", "支付状态确认", "过期对象确认", "明细范围", "人工已重置", "登录状态核对", "验证码来源",
    "套餐规格", "套餐速率", "月付周期", "价格", "注册网址", "注册邮箱", "登录安全核实",
    "开通前咨询", "服务范围", "商店语言", "商店搜索", "流量结转", "设备限制", "登录位置确认", "密码链接排查",
    "购买入口", "确认网站", "网站主站", "网站备用入口", "入口与客户端", "入口确认", "多账号确认", "账号购买核对", "重新注册核实",
}
_DEVICES = {
    "iOS": r"苹果手机|苹果平板|iphone|ipad|ios",
    "安卓": r"安卓(?:手机)?|android",
    "Windows": r"windows|win(?:7|10|11)",
    "macOS": r"苹果电脑|mac(?:os|book)?",
}
_CARRIERS = ("移动", "联通", "电信", "广电")
_CARRIER = re.compile(r"(?<!不是)(?<!非)(?:中国)?(" + "|".join(_CARRIERS) + r")(?!端|到|数据)")
_DETAIL = re.compile(
    r"(?:我|是|在|使?用的?|这边|手机|系统|中国|运营商){0,6}(?:"
    + "|".join((*_DEVICES.values(), *_CARRIERS, "移动数据")) + r")(?:系统|网络下?|宽带下?|的)?"
    r"|我?只有(?:手机|电脑)"
)
_TRIED = {
    "重启": r"重启(?:过|了|也没用)|已经重启",
    "换网": r"(?:换|切换|试)(?:过|了)(?:手机)?(?:热点|网络|wi-?fi|流量)|(?:热点|wi-?fi)试过",
    "重装": r"重装(?:过|了)|重新安装了",
    "更新订阅": r"更新(?:过|了)订阅|订阅(?:已|已经)?更新(?:过|了)|已(?:经)?更新订阅",
    "重新导入": r"重新导入(?:过|了)|已(?:经)?重新导入",
}
_ACTION = re.compile(r"(?:我|已经?|刚刚?|也|都|,|。){0,4}(?:" + "|".join(_TRIED.values())
                     + r")(?:了|手机|电脑|客户端|订阅){0,3}")
_RESOLVED = re.compile(r"(?:(?:你好|您好|谢谢|好的|嗷嗷)[,。!]*){0,2}(?:问题|我|vpn)?"
                       r"(?:已(?:经)?解决|(?:已(?:经)?|现在|都)?(?:解决了|能用了|可以用?了|恢复正常了?|好了|行了))"
                       r"(?:,?谢谢[您你]?)?[。!~]*")
_SOCIAL = {"问候", "在线咨询", "AI", "未匹配"}
_SYMPTOMS = {
    "节点超时": r"(?:连接|节点|全部|所有|全都|都|测速|延迟)(?:全[部都]?|均|显示|都){0,2}(?:超时|timeout)",
    "列表为空": r"没有节点|列表为空|节点列表空白",
    "已连接但无法访问": r"已?连接(?:上|成功)?(?:了|却|但是?|后|也){0,3}(?:没网|打不开|不能上网|无法访问)",
}
_TIMEOUT_CHECK = Reply("网络对照结果", "请告诉我同一节点在 Wi-Fi 和手机热点下是否都超时。"
                       "如果只有一种网络可用，直接告诉我即可，已经测试过就不用再测。")
# Recognize only standalone copies of old canned replies. A customer question
# appended to such a quote must still reach the normal intent and privacy rules.
_QUOTED_REPLY = re.compile(
    r"请按顺序排查:确认登录的是购买套餐对应网站,套餐未到期且流量充足"
    r"|请登录您注册的对应官网,在套餐或购买页面按提示操作。请以当前网站页面"
    r"|(?:进入首页或)?套餐页面,选择适合的套餐并按页面提示付款即可。套餐价格、优惠活动和支付方式"
    r"|亲,系统检测到您的账号套餐已过期,当前可能无法正常使用。请登录"
)


def quoted_reply(content):
    return bool(_QUOTED_REPLY.fullmatch(compact(content).strip("“”「」。…")))


def _active(session, now):
    remembered = session.get("dialogue")
    if remembered and 0 <= now - remembered.at < CONTEXT_SECONDS:
        return remembered
    topic, stamp = session.get("lastAutoReply", (None, 0))
    # A solved case stays on manual pause until the deadline, but does not
    # create a generic "人工跟进" context when that pause ends.
    resolved = session.get("resolvedRevision") == session.get("manualRevision", 0)
    previous = context_topic(now, topic if topic in _KNOWN else None, stamp,
                             None if resolved else session.get("manualUntil"), session.get("staffTopic"))
    return _Memory(now, previous, previous == "人工已迁移")


def _attempts(text):
    statements = [s for s in re.split(r"(?<=[。?!,])", text)
                  if not re.search(r"[?]|还没|没(?:有)?试|没有|并未|能否|要不要|如果|怎么", s)]
    return tuple(name for name, pattern in _TRIED.items() if any(re.search(pattern, s) for s in statements))


def is_resolved(content):
    text = compact(content)
    recovered = (re.search(r"[,。](?:但|但是|不过)?(?:现在|后来|后面|最后(?:一个)?|刚才|刚刚|已经)(?:已经?|又|就)?"
                           r"(?:好了|恢复正常了?|能用了|可以用了|解决了)(?:,?谢谢)?[。!]*$", text)
                 and re.search(r"导入|节点|连接|重启|登录|试过|试了|天数|时长|热点|wi[-‐]?fi", text)
                 and not re.search(r"如果|假如|要是|是否|会不会|[?]|退款|扣款|订单|支付|付费|密码|验证码", text))
    site_opened = re.fullmatch(r"(?:网站|官网|网址|主站|备用入口)?(?:现在|已经|可以|能){0,2}"
                               r"(?:打开|进去|访问)了(?:,?谢谢)?[!。]*", text)
    return bool(_RESOLVED.fullmatch(text) or network_resolved(text) or recovered or site_opened)


def observe_paused_turn(session, content):
    """Close the case without resuming the bot or weakening password redaction."""
    if session.get("staffTopic") == "人工网络排查" and re.fullmatch(
        r"(?:(?:你好|您好|请问)[,。!]*)?(?:怎么|如何)(?:用)?(?:手机)?流量导入(?:订阅)?[啊呀呢?。!]*",
        compact(content),
    ):
        session["staffTopic"] = "流量导入追问"
        return
    if not is_resolved(content):
        return
    session.pop("loginNotice", None)
    session.pop("handoffReceipt", None)
    session.pop("lastImageAt", None)
    session.pop("staffPortal", None)
    if session.get("staffTopic") != "人工密码核实":
        session.pop("staffTopic", None)
        session["resolvedRevision"] = session.get("manualRevision", 0)


def duplicate_operator_event(seen, item):
    """Remember bounded event identities, never message text or personal details."""
    stamp, fingerprint = item.get("timestamp"), item.get("fingerprint")
    if stamp is None or fingerprint is None:
        return False
    key = (item.get("session_id"), stamp, fingerprint)
    if key in seen:
        return True
    seen[key] = True
    if len(seen) > 2048:
        del seen[next(iter(seen))]
    return False


def is_device_detail(text):
    normalized = compact(text.replace("\n", ",")).strip("。!,啊呀呢哦")
    pieces = re.split(r"[,。]+", normalized, maxsplit=1)
    return all(_DETAIL.fullmatch(piece) for piece in pieces)


def _network_answer(text, state):
    if (state.step in {"连接故障", "网络信息补充", "连接步骤"} and state.symptom != "节点超时"
            and re.fullmatch(r"(?:(?:全部|所有)节点(?:都)?|节点(?:全部|全都|都))(?:显示)?(?:timeout|超时)", text)):
        return _TIMEOUT_CHECK
    if state.step == "网络对照结果" and re.fullmatch(
        r"(?:已经|都)?[一二两三四五六七八九十\d]{1,3}个?小时了[,。]?(?:还是|仍然)?一直在连接(?:中)?[啊呀。!]*", text
    ):
        return Reply("网络复查", "客户端长时间停在连接中，先不用反复重连。工作人员会结合前面的测试结果核实。"
                     "已发过的截图和设备信息不用重发。", handoff=True)
    if is_device_detail(text):
        if state.step in {"网络信息补充", "排查结果确认", "网络对照结果"}:
            return Reply("资料补充", None, silent=True)
        if state.symptom == "节点超时":
            return _TIMEOUT_CHECK
        if state.symptom == "列表为空":
            return Reply("网络信息补充", "节点列表为空时，请看订阅或配置页面。里面是没有订阅，还是有订阅但更新提示报错？不要发送订阅链接。")
        if state.symptom == "已连接但无法访问":
            return Reply("网络信息补充", "请问是所有网页都打不开，还是只有某个网站或应用受影响？")
        return Reply("网络信息补充", "请看一下客户端的节点列表。是没有节点、全部超时，还是显示已连接却打不开网页？")
    if state.step == "导入未跳转" and re.fullmatch(r"我?(?:已经|早就|已)?(?:安装|装|下载)(?:过|好)?了", text):
        return Reply("安装后导入", "已安装就不用再下载了。请先单独打开客户端，再从系统浏览器点教程中的一键导入。"
                     "仍无跳转时可按教程从剪贴板导入，请勿发送订阅地址或二维码。")
    attempted = _attempts(text)
    if attempted and _ACTION.fullmatch(text):
        if set(attempted).issubset(state.attempts):
            return Reply("资料补充", None, silent=True)
        return Reply("排查结果确认", "这一步不用重复做。现在能正常连接吗？如果还不行，请只补充最新的报错，截图请遮挡订阅地址和二维码。")
    if re.fullmatch(r"(?:现在|我|试了|还是|仍然|依旧|又|也|全部|所有|都|,|节点){0,5}(?:超时|没用|不行|没反应|失败|连不上|没网)了?", text):
        if state.attempts or state.step == "排查结果确认" or re.search(r"还是|仍然|依旧", text):
            return Reply("网络复查", "您已经试过了，先不用重复操作。工作人员会结合前面的情况继续核实。"
                         "如有新的报错，请发打码截图，遮挡账号、订阅地址和二维码。", handoff=True)
        if state.step == "网络对照结果" and re.search(r"都超时|全部超时", text):
            return Reply("网络复查", "已收到测试结果。工作人员会结合前面的情况核对线路，已发过的信息不用重复提供。", handoff=True)
        if state.step == "网络信息补充" and "超时" in text:
            return _TIMEOUT_CHECK
    return None


def _clarify_account(short, previous, answer, *, question=False):
    """A payment, account label or device change can clarify an earlier request."""
    if previous == "验证码" and re.fullmatch(
        r"(?:现在)?(?:全部|所有|两个|几个)(?:账号|账户)?都?(?:有|需要|要)(?:双重认证|两步验证)", short
    ):
        return Reply("商店验证", "如果是共享下载账号都要求双重认证，请先取消验证，不要继续换号或索取验证码。"
                     f"付费后请刷新原站 iOS 教程，查看是否有其他下载方式。{UPDATE_NOTICE}"
                     "若是自己的账号，请用自己的受信任设备验证。")
    if previous == "旧站权益" and re.fullmatch(
        r"(?:现在)?(?:变成|换成)了?(?:灵溪|灵犀|兔子冲浪|云猫|萌猫)[,。]?(?:然后)?(?:显示|提示)?"
        r"(?:本站|这里|新站)?(?:没有我的账号|账号不存在)了?", short
    ):
        return Reply("旧站权益", "新站查不到账号，不能据此判断原套餐已失效。请先核对购买邮件里的站点名称。"
                     "如果需要迁移，请说明原站还能否登录，不要在新站重复付款。")
    if previous == "旧站权益" and re.fullmatch(
        r"(?:如果|假如|要是|万一|会不会)?"
        r"(?:我|在|现在|这个|新站|网站|这里|那边|灵溪|灵犀|兔子冲浪|云猫|萌猫|显示|提示){0,7}"
        r"(?:注册(?:账[号户])?(?:后|时(?:候)?)?(?:又|显示|提示|说){0,4}(?:注册)?(?:人数|名额)?(?:已经?)?满员?"
        r"|(?:注册(?:时|后)?(?:提示|显示)?)?(?:已经?)?停止注册)了?(?:[,。]?怎么办|吗)?", short
    ):
        if (short.startswith(("如果", "假如", "要是", "万一", "会不会")) or short.endswith("吗")
                or question and not re.search(r"显示|提示|说|怎么办", short)):
            return Reply("旧站权益", "您是已经看到新站提示注册已满，还是想确认能否注册？"
                         "请先核对购买邮件里的原站名称，不用重复付款。")
        return Reply("原站核实", "新站提示注册已满，先不用再注册或付款。工作人员会核对旧套餐所属网站和可用入口。"
                     "已经说明过的站点不用重发，请勿发送密码或完整订单。", handoff=True)
    if (previous in {"人工指导导入", "人工网络排查", "更新订阅"} and answer.topic == "登录排查"
            and re.fullmatch(r"(?:提示|显示)?账[号户](?:已|已经|被){0,2}锁定了?", short)):
        return Reply("登录排查", "如果客户端已安装，更新订阅不用重新下载。提示账号锁定的是购买网站、"
                     "客户端还是 App Store？请先停止重复登录，不要发送账号、密码或验证码。")
    if previous in {"苹果账号", "下载账号入口", "购买后查看"} and answer.topic == "商店登录" and re.fullmatch(
        r"(?:我|老是|一直|总是){0,2}(?:登录?不上|无法登录)(?:外区|美区|海外|苹果|共享)的?(?:账号|账户|id)", short
    ):
        return Reply("商店登录", "请先暂停重复登录。App Store 是提示账号被锁定、验证失败，还是一直加载？"
                     "只需说错误提示，不要发送账号、密码或验证码。")
    if answer.topic == "未匹配" and re.fullmatch(r"我?点(?:击)?了?ios(?:以后|之后)?", short):
        return Reply("苹果", "您点击 iOS 后看到的是教程页面、App Store，还是没有跳转？")
    if previous == "苹果" and re.fullmatch(r"(?:点了以后|点了|一按|直接){0,2}(?:跳到|弹出|打开)(?:appstore|商店)了?", short):
        return Reply("苹果下载条件", "请先核对 App Store 里的应用名称与 iOS 教程是否一致。"
                     "现在显示的是获取、价格，还是要求登录？请勿发送密码或验证码。")
    if (answer.topic in {"苹果账号", "登录排查", "下载账号入口"}
            and re.fullmatch(r"(?:这个|那个|这|那|是|账号){2,6}appleid", short)):
        return Reply("登录位置确认", "请只说明这个 Apple 账号显示在 App Store，还是手机系统设置顶部。"
                     "如果是系统设置中的陌生账号，请先停止操作，不要抹掉设备或发送密码。")
    if (previous == "登录排查" and re.fullmatch(r"(?:是|我的?)?(?:appleid|苹果id|苹果)(?:账号|账户)?", short)
            and answer.topic in {"苹果账号", "苹果", "下载账号入口"}):
        return Reply("商店登录", "请确认出错的是您自己的 Apple 账号，还是教程提供的下载账号。"
                     "如果是下载账号，请只在 App Store 使用。出现验证失败时请停止重复登录，只说明错误提示即可。")
    if previous in APPLE_TOPICS and re.fullmatch(r"(?:我说的)?不是(?:app)?store(?:的)?(?:账号|账户)?", short):
        return Reply("登录位置确认", "请确认这个账号是否显示在手机系统设置顶部。若是陌生账号，请先停止操作，"
                     "不要抹掉设备，也不要提供账号、密码或验证码。")
    if (answer.topic in {"登录排查", "网站登录", "网站密码", "未匹配"}
            and re.search(r"(?:网站|网址|官网|网页).{0,6}(?:登录不进|登录不了|登不上|无法登录)", short)
            and re.search(r"(?:全|都|全部|各种办法)都?试(?:过|了).{0,15}(?:给|发|要).{0,4}账号密码", short)
            and not re.search(r"如果|假如|要是|还没|没试|不用发", short)):
        return Reply("登录复查", "客服无法查询或代发登录密码。您已尝试登录，工作人员会核实网站登录问题。"
                     "请只补充网站域名和打码后的报错，不要发送密码或验证码。", handoff=True)
    if (answer.topic in {"已购买", "续费提醒", "未匹配", "价格", "付款未生效"}
            and re.search(r"(?:续费|付款|充值)(?:已经?|都|了){0,3}(?:[一二两三四五六七八九十1-9]个?多?月|好几天)了"
                          r"(?:还|都|一直)?没(?:上去|到账|生效|开通|用上)", short)
            and not re.search(r"如果|假如|要是|打算|没续费|没有续费|没付款|未付款|好了|正常了|能用了|已到账|已解决", short)):
        return Reply("到账核实", "先不要再次付款。请说明订单页面是否显示已支付，以及是套餐没生效，还是生效后仍连不上。"
                     "工作人员会核对订单和使用情况。截图请遮挡支付信息。", handoff=True)
    if (answer.topic in {"价格", "套餐咨询", "未匹配"} and re.search(r"账单|实付|已付款", short)
            and re.search(r"(?:购买记录|订单记录|订单列表)(?:里|里面)?(?:什么都没有|没有记录|为空|没找到)", short)):
        return Reply("订单澄清", "如果已扣款但订单列表为空，先不要重复购买。仅凭金额不能确定套餐周期。"
                     "请核对订单邮件中的网站和登录邮箱。若仍查不到，只需告诉我记得的站名。")
    if answer.topic in {"价格", "套餐咨询", "未匹配"} and re.fullmatch(
        r"(?:我|之前|当时){0,3}(?:买|购买|付款)(?:的时候|时)(?:我|记得|好像|应该){1,4}是[\u4e00-\u9fff]{1,10}加速器"
        r"(?:,?[a-z0-9._+-]+@[\w.-]+)?", short
    ):
        if previous == "订单澄清":
            return Reply("订单澄清", "请先到您记得的站点核对登录邮箱和订单记录。若那里仍没有记录，"
                         "请只补充账单上的商户名称，方便核对站点。无需重发邮箱或完整付款截图。")
        return Reply("订单澄清", "请先核对购买时的订单邮件和账单里的商户名称。您是要确认在哪个网站购买，"
                     "还是已经找到网站但登录不了？请勿发送完整支付凭证。")
    if answer.topic in {"价格", "套餐咨询", "未匹配"} and re.fullmatch(
        r"(?:(?:你好|您好)[,。]?)?我(?:有|想问)购买的?问题(?:要|想)?咨询(?:一下)?", short
    ):
        return Reply("购买入口", "您想了解套餐价格和周期、如何购买，还是已经付款遇到问题？如果已扣款，请先别重复支付。")
    if (answer.topic in {"登录排查", "账号切换", "苹果账号", "未匹配"}
            and re.fullmatch(r"(?:你好|您好|这|那|,){0,3}(?:两个|几个|多个|全部)(?:账号|账户)?都(?:显示|提示)?"
                             r"(?:已经|安全|被){0,3}锁定了?,?(?:还有|有没有)(?:别的|其他)账号吗?", short)):
        return Reply("账号确认", "请先停止反复登录。被锁定的是教程提供的 App Store 下载账号，还是您自己的账号？"
                     "请只说明账号类型，不要发送账号、密码或验证码。")
    if answer.topic == "Windows" and re.search(r"不是同一个问题|不是我的问题|跟我.{0,4}没关系", short):
        return Reply("问题澄清", "刚才的设备说明可能不适用。您卡在登录、下载、导入还是连接这一步？"
                     "请告诉我实际使用的设备和页面提示。")
    if answer.topic in {"连接故障", "用不了"} and re.search(r"邮箱.{0,12}用不了$", short):
        return Reply("账号确认", "是注册页面不接受这个邮箱，还是收不到邮件？请只说明页面上的错误提示，"
                     "不要发送密码或验证码。")
    if answer.topic == "未匹配" and re.fullmatch(r"(?:这个|它|套餐|可以|能){1,3}当(?:正常|普通|手机)流量用吗", short):
        return Reply("流量核对", "您问的是套餐流量能否代替手机上网流量吗？使用客户端仍需要设备先能上网。"
                     "如果用的是移动数据，也会消耗手机流量。")
    return None


def _obstacle_step(short, previous, answer):
    if (previous in {"下载安装", "下载受阻", "客户端选择", "定位下载"} or "安装包" in short) and re.search(
        r"(?:下载|安装包|链接|地址).{0,10}(?:打不开|无法打开|失效|404|notfound)", short
    ) and not re.search(r"订阅|登录|密码|验证码|苹果账号|订单|支付|付款|退款|发票|如果|假如|恢复", short):
        if re.search(r"404|notfound|已失效|已经失效", short):
            return Reply("下载地址核实", "安装包页面提示找不到文件，先不用反复下载。请告诉我设备系统和教程里的客户端名称，"
                         "工作人员会核实下载地址。不要发送带登录信息的链接。", handoff=True)
        return Reply("下载受阻", "请用系统浏览器重新打开购买网站的对应系统教程，从教程里的下载按钮进入。"
                     "如果提示文件不存在，请告诉我客户端名称和错误提示，不要从陌生网站下载安装包。")
    if answer.topic in {"网站入口", "打不开官网"} and re.search(
        r"谷歌|google|youtube|油管|推特|twitter|chatgpt|百度|所有网站|任何网站|其他网站|第三方网站", short
    ):
        return Reply("网页访问排查", "请确认是只有这个网站打不开，还是其他网页也无法访问。"
                     "请告诉我客户端连接状态和浏览器报错，不需要提供带登录参数的网址。")
    if previous == "商店搜索" and short in {"苹果", "苹果手机", "ios", "iphone"}:
        return Reply("商店搜索", "请对照 iOS 教程里的应用全名和开发者，关闭后重新打开 App Store。"
                     "如果仍搜不到，请只说明商店地区和应用名称。")
    if previous == "商店登录" and short in {"这是啥原因", "这是什么原因", "为什么会这样", "怎么回事"}:
        return Reply("商店登录", "仅凭登录失败无法判断原因。请停止重复登录，告诉我提示的是锁定、验证失败还是要求手机验证。"
                     "请勿发送账号、密码或验证码。")
    if previous == "网络中断" and short in {"用不了", "不能用", "用不成", "无法用"}:
        return Reply("网络信息补充", "请看客户端当前状态。是看不到节点、节点全部超时，还是已经连接但网页打不开？"
                     "已经做过的测试不用重复。")
    if answer.topic == "更新订阅" and re.fullmatch(
        r"(?:数据|套餐|会员)?续费(?:了|后|以后)?(?:还|需要|要|还要|还需要)(?:重新)?导入(?:数据|订阅)?吗", short
    ):
        return Reply("更新订阅", "在同一网站续费后，原订阅还在的话先更新订阅，再看能否连接。"
                     "如果订阅地址已变更或找不到原配置，再按原网站教程重新导入。")
    if previous == "更新订阅" and re.fullmatch(r"(?:要|还要|需要)?重新导入(?:数据|订阅|配置)?吗", short):
        return Reply("订阅操作", "更新后能正常使用就不用重新导入。请确认客户端配置列表里还能否看到原订阅，"
                     "以及点更新时有没有报错。不要发送订阅链接。")
    if answer.topic == "连接故障" and re.fullmatch(
        r"(?:这次|现在|也|是|,){0,4}一个都用不了,?你们?发的那个也不行", short
    ):
        return Reply("问题澄清", "您说用不了的是下载账号、订阅还是节点？请只说明卡住的步骤和错误提示，"
                     "不要发送密码、验证码或订阅地址。")
    if (answer.topic in {"导入不", "未匹配", "连接故障"} and re.search(
        r"不更新(?:就)?(?:不能上|用不了|上不了网)$", short
    ) and not re.search(r"订阅|软件|客户端|配置|账号|网站|系统|节点", short)):
        return Reply("问题澄清", "提示更新的是客户端软件，还是客户端里的订阅？请告诉我弹窗标题和设备系统。")
    if answer.topic in {"用不了", "连接故障", "未匹配"} and re.fullmatch(
        r"(?:所有|全部)?节点测速(?:全部|都)?\.{2,}(?:我用(?:手机)?运营商\.{2,})?", short
    ):
        return Reply("网络信息补充", "测速结果没有显示完整。是全部超时、没有数值，还是有延迟但连接不上？")
    if previous == "网页访问排查" and re.fullmatch(
        r"我?(?:下载)?(?:其他的?|别的)(?:文件|东西|软件)?(?:一直|也|都){0,3}下载失败", short
    ):
        return Reply("网页访问排查", "其他下载也失败了。请确认断开客户端时，同一网页和下载能否恢复。"
                     "如果两种状态都失败，直接告诉我浏览器的错误提示即可。")
    return None


DOWNLOAD_LOGIN_CHECK = Reply("登录排查", "请先暂停重试。您是网站登录失败，还是在 App Store 使用下载账号时遇到报错？"
                             "只需告诉我页面和报错文字，请勿发送账号、密码或验证码。")


SHARED_ACCESS = Reply("苹果账号", "付费后可用临时共享账号下载，不会赠送个人 Apple ID。"
                      f"{UPDATE_NOTICE}使用前刷新教程查看，仅在 App Store 登录，用完退出。")


def _account_step(text, previous, answer):
    """Use a specific obstacle to advance the conversation before deduplication."""
    short = text.strip("。!?,啊呀呢哦")
    if previous == "登录排查" and answer.topic == "网站密码" and re.fullmatch(
        r"(?:全部|所有|每个|几个)(?:的?账[号户])?都?(?:显示|提示)(?:需?要|必须)?重置密码", short
    ):
        return Reply("登录状态核对", "请先暂停尝试。提示重置密码的是购买网站，还是 App Store？"
                     "若是教程里的下载账号，请勿自行重置，只告诉我提示出现的位置。不要发密码或验证码。")
    if previous in {"网站密码", "密码链接排查"} and answer.topic in {"支付失败", "登录排查", "网站密码"} and re.fullmatch(
        r"(?:否则|不然|因为|现在|我){0,3}(?:登录?不上|登录?不了|无法登录)[,。]?(?:就|所以|导致)?(?:无法|没法|不能)续费", short
    ):
        return Reply(previous, "先恢复原网站登录，再续费。请在原注册邮箱里查看最新的重置邮件，"
                     "包括垃圾箱。若找不到邮件或链接失效，告诉我是哪一种情况即可。不要发送重置链接或密码。")
    clarification = _clarify_account(short, previous, answer, question=text.endswith("?"))
    if clarification:
        return clarification
    if previous == "商店登录" and re.fullmatch(
        r"(?:还?有|有没有)(?:其[他它]|别的|新的)(?:下载|共享|苹果)?(?:账[户号]|id)?吗?", short
    ):
        return Reply("下载方式核对", "客服不会在聊天中发送账号。付费后请刷新原站的 iOS 教程，"
                     f"{UPDATE_NOTICE}若刷新后仍不能登录，只需告诉我 App Store 的报错，不要发密码或验证码。")
    if re.fullmatch(r"(?:你?们的?|教程里?的?)?(?:美区|外区|海外)(?:苹果|apple)?(?:id|账[号户])"
                    r"(?:怎么都(?:用不了|登录?不上|不能用)了?|(?:登录?不(?:上|了)|无法登录)了?[,。]?怎么办)", short):
        return Reply("商店登录", "请先暂停登录。个人 Apple 账号请联系 Apple 支持。若是下载账号，付费后刷新原站 iOS 教程。"
                     f"{UPDATE_NOTICE}请仅在 App Store 登录。具体提示锁定、验证失败，还是其他错误？不要发送密码或验证码。")
    if previous == "下载方式核对" and re.fullmatch(
        r"(?:我|我这边|换了|换的|换了一个|换了个|这个|那个|另一个|新的|账号|账户|id){0,5}[,。]?"
        r"(?:也|还|还是|仍然|依然)?(?:登录?不(?:了|上|进去)|无法登录|登录失败)了?(?:[,。]?怎么办)?", short
    ):
        # A request for another account doesn't prove a login was tried.
        # Only the delivery history can establish that earlier login guidance was sent.
        return DOWNLOAD_LOGIN_CHECK
    if previous in APPLE_TOPICS and re.fullmatch(
        r"(?:之前|刚才)?(?:教程里|你们?(?:提供|发给我?|给我?)?|之前|刚才)的?(?:这些|这几[个组]|这两[个组]|(?=.{1,8}都))"
        r"(?:下载|苹果|共享)?账[号户]"
        r"(?:好像|似乎|全都|都|是|已经?|又){0,4}被?(?:封|封禁|锁定|禁用|锁)了?", short
    ):
        return Reply("登录复查", "请先暂停登录，不用继续换账号。我会请工作人员核实这些账号的状态。"
                     "只需补充提示出现的页面和报错文字，请勿发送账号、密码或验证码。", handoff=True)
    if previous in APPLE_TOPICS and short == "苹果":
        return Reply("确认或补充", None, silent=True)
    if re.fullmatch(r"(?:我|那|请问)?(?:买完|买了|购买|充值|付款|付费)(?:套餐)?(?:以后|之后|后)?"
                    r"(?:就|也|会|能|可以){0,3}(?:送|赠送|提供)(?:一个)?共享(?:苹果|apple)(?:id|账[号户])吗", short):
        return SHARED_ACCESS
    if previous in APPLE_TOPICS and re.fullmatch(
        r"(?:那|我|是|应该|要|需要|下载时|下载|登录|用){0,5}(?:我?自己的?|个人的?)(?:appleid|苹果id|账号)?"
        r"还是(?:用|登录)?(?:教程里的?|共享的?|你们的)(?:appleid|苹果id|账号)?"
        r"|(?:我|可以|能不能|能|要|需要|这个账号|共享账号){1,5}(?:在|登在|登录到|登录在|登录)?"
        r"(?:系统设置|设置|手机设置|icloud)(?:里|里面)?(?:登录)?吗?", short
    ):
        return STORE_LOCATION
    if answer.topic in {"账号切换", "登录排查", "苹果账号", "未匹配"} and re.fullmatch(
        r"(?:全部|所有|每个)(?:的)?账[号户]都(?:显示|提示)(?:这个|这样)", short
    ):
        return Reply("账号确认", "请告诉我是哪一个页面，以及提示里的错误文字。"
                     "如需截图，请遮挡账号、密码和验证码。")
    if (answer.topic in {"网站入口", "教程位置", "使用教程", "未匹配"} and EXPIRY_DISPUTE
            and re.search(r"教程.{0,8}(?:点不进|打不开|看不了|要求.{0,3}付费)", short)
            and EXPIRY_DISPUTE[0].search(short) and not re.search(r"如果|假如|要是", short)):
        return EXPIRY_DISPUTE[1]
    payment = previous == "支付失败" or re.search(r"支付|付款|收款|微信|支付宝", short)
    merchant = (re.search(r"(?:商户|商家|收款方)(?:的|收款)?(?:账[号户]|状态)?(?:有问题|异常|存在风险|被限制|受限)", short)
                or payment and re.search(r"对方账[户号](?:有问题|异常|受限|存在风险)|提示收款异常", short))
    if (merchant and answer.topic not in {"退款", "验证码", "注销", "订单凭证", "付款未生效"}
            and not re.search(r"如果|假如|要是|会不会|是否|未提示|没有提示|已经解决|可以支付了|支付成功|不是|没有异常", short)):
        return Reply("收款异常核实", "请先停止付款，不要更换收款方或重复支付。"
                     "请告诉我购买网站和支付页面的报错，工作人员会核对。截图请遮挡卡号、姓名和付款码。", handoff=True)
    if previous in {"登录排查", "网站登录", "登录异常"} and answer.topic in {"已购买", "购买后核对"} and re.fullmatch(
        r"(?:我|已经?|刚|刚刚|购买|买|了|的|过|套餐|会员|付款|付费|付过费|费用|用|支付|钱|,|。){2,18}", short
    ):
        return Reply(previous, "已付费就先不用再买。请确认是原购买网站登录失败，还是下载应用时商店登录失败？"
                     "只需告诉我页面名称和错误提示，不要提供账号、密码或验证码。")
    if previous == "网站密码" and re.fullmatch(
        r"(?:我|请问|那|网站|登录后){0,3}(?:在哪(?:里|儿)?(?:可以)?(?:修改|改|重置)密码|(?:修改|改|重置)密码(?:的入口)?在哪(?:里|儿)?)", short
    ):
        return Reply("网站密码", "若无法登录，请在原网站登录页点「忘记密码」。如果已登录，"
                     "请先查看个人中心的账号设置。没有修改入口时只需说页面名称，不要发密码或重置链接。")
    if previous == "网站密码" and answer.topic == "网站密码" and re.search(r"忘记?.{0,8}密码|密码忘", short):
        return Reply("网站密码", "现在卡在哪一步？是没收到邮件、重置链接打不开，还是重置后仍无法登录？"
                     "只需说明提示文字，不要发送密码、验证码或重置链接。")
    if previous in APPLE_TOPICS and short in {"这个不行", "这个用不了"}:
        return Reply("下载方式核对", "请先暂停尝试。是教程里看不到账号、App Store 登录失败，还是更新应用时提示错误？"
                     "只需说卡在哪一步，不要发送账号、密码或验证码。")
    if (previous in {"价格", "套餐咨询", "购买入口"} or "购买套餐" in short) and re.fullmatch(
        r"(?:我|登录后|还是|仍然|也){0,3}(?:没看到|看不到|找不到|没有)(?:购买|订购|买)?套餐的?(?:页面|选项|入口|按钮)", short
    ):
        if previous == "购买入口":
            return Reply("购买入口核实", "请发网站域名和打码后的首页截图，工作人员会核实购买入口。请遮挡账号和订单信息。", handoff=True)
        return Reply("购买入口", "请先登录您注册的网站，在首页或菜单中找「购买套餐」。"
                     "如果只有登录或注册按钮，请先确认已登录。仍找不到时请告诉我网站名称。")
    ios_context = previous in {"苹果", "苹果下载条件"} or re.search(r"苹果|ios|appstore", short)
    if ios_context and not re.search(r"退款|订单|扣款|验证码|密码|开票|发票|登录失败|付不了|支付失败|注销", short) and re.search(
        r"(?:必须|需要|要|先){1,2}在?(?:网站|官网)?(?:充钱|充值|付费|买套餐|购买套餐)(?:之?后|以后|然后)?"
        r"(?:才(?:能|可以)|再)下载", short
    ):
        return Reply("苹果下载条件", "您问的是教程里的下载账号，还是商店里应用的价格？"
                     f"{TUTORIAL_STEPS}{UPDATE_NOTICE}应用本身的价格以 App Store 页面为准。")
    if previous == "苹果下载条件" and re.fullmatch(
        r"(?:我|现在|还|就是){0,3}(?:没(?:有)?渠道下载|不知道怎么下载)(?:ios|苹果)的?(?:app|客户端|软件)", short
    ):
        return Reply("下载方式核对", "请在原网站首页打开「使用教程」，选 iOS，核对教程列出的应用名称和下载入口。"
                     "如果某一步找不到，请告诉我页面标题。仅在 App Store 登录下载账号，不要登录系统设置。")
    if previous == "更新订阅" and re.fullmatch(r"我?(?:刚刚?|已经?|确实)?续费(?:成功|过)?了", short):
        return Reply("确认或补充", None, silent=True)
    if previous == "流量核对" and re.search(
        r"(?:转移|迁移|从.{1,12}转到).{0,38}(?:突然|现在|仍然|还是).{0,8}(?:没有?|不显示)流量", short
    ) and not re.search(r"如果|打算|要是|手机流量|恢复了|怎么办理|还没转|还没迁移|密码|退款|发票|订单|验证码", short):
        return Reply("迁移后流量核实", "先不用重复购买。请说明新站套餐页显示的剩余流量，"
                     "工作人员会核对迁移记录。若已提供相关信息就不用再发。", handoff=True)
    store_named = re.match(r"(?:i?os)?(?:appstore|苹果商店)", short)
    if (previous in APPLE_TOPICS or store_named and answer.topic == "苹果账号") and re.fullmatch(
        r"(?:i?os)?(?:appstore|苹果商店|苹果|apple)(?:id|账[户号])(?:一直|都|显示|提示){0,3}异常了?", short
    ):
        if previous == "商店登录":
            return STORE_REVIEW
        return Reply("商店登录", "请先停止反复登录。App Store 提示的是账号被锁定、密码不对，还是要求验证手机号？"
                     "请只提供打码后的错误提示，不要发送账号、密码或验证码。")
    if previous in {"商店登录", "商店加载"} and re.fullmatch(
        r"(?:我|现在|还是|一直){0,3}(?:在|卡在)?(?:商店|appstore)?登录(?:页|页面|界面)?(?:一直|还在)?(?:加载中?|转圈|没反应)", short
    ):
        if previous == "商店加载":
            return STORE_REVIEW
        return Reply("商店加载", "请先停止重复登录，关闭 App Store 后重新打开。"
                     "若仍在转圈，请仅提供打码后的提示，不要发送账号、密码或验证码。")
    if previous == "商店加载":
        if short in {"现在", "然后", "接下来"}:
            return Reply("商店加载", "重新打开 App Store 后，登录页面还在转圈吗？如果有错误提示，请只告诉我提示文字。")
        if re.fullmatch(r"我?(?:还是|仍然|依然)(?:登(?:录)?不上|无法登录)(?:你们的|教程里的)?(?:appleid|苹果账号|appstore)?", short):
            return STORE_REVIEW
    if answer.topic in {"登录排查", "导入不", "苹果账号", "商店登录", "商店验证提示", "未匹配"} and not re.search(
        r"如果|假如|要是|会不会|还没试|没试过|未尝试|不是|并非|没有失败|自己[的]?网站|官网账号|个人苹果|我自己的苹果", short
    ):
        if re.search(r"(?:几个|[两二三四五2-9]个|多个).{0,8}(?:苹果|apple|商店|appstore).{0,8}都(?:尝)?试(?:了|过)"
                     r".{0,12}(?:转圈|一直转|登不上|失败|验证错误|未知错误)", short):
            return STORE_REVIEW
        if re.search(r"(?:自己|本人)的?账号.{0,6}(?:能|可以)登录.{0,8}(?:你们?发的|你们?给的|共享的|教程里的)"
                     r".{0,8}(?:错误|失败|登不上)", short):
            if previous in APPLE_TOPICS or re.search(r"商店|苹果|appstore|appleid", short):
                return STORE_REVIEW
            return Reply("登录复查", "个人账号能登录就不用重复测试了。请只补充报错的页面名称和打码后的错误提示，"
                         "工作人员会核实。不要发送账号、密码或验证码。", handoff=True)
    return None


def _clarify_active_plan(text, state):
    """A remaining term can qualify a fault without contradicting a billing notice."""
    short = text.strip("。!?啊呀呢哦,~…")
    if state.step in {None, "问候", "在线咨询"}:
        symptom = r"(?:为什么|怎么|为啥)?(?:突然|现在|就)?(?:不行|不能用|用不了|无法使用|连不上)了?"
        term = r"(?:我|我的|套餐|会员){0,3}还没(?:有)?(?:过期|到期)"
        gap = r"[啊呀呢哦,。!?]{0,5}"
        if re.fullmatch(symptom + gap + term + "|" + term + gap + symptom, short):
            return Reply("过期对象确认", "先不用重复付款。请核对原网站的套餐有效期和剩余流量。"
                         "是网站提示已过期、客户端更新订阅报错，还是节点连不上？只需告诉我卡在哪一步。")
    # A known platform gives us a concrete diagnostic question. Don't override
    # an actual renewal reminder or reopen previously attempted troubleshooting.
    if (state.step == "连接故障" and state.device and not state.attempts and not state.symptom
            and re.fullmatch(r"(?:但是|可是)?(?:我看|我)?(?:不是)?还(?:有|剩)[一二两三四五六七八九十百\d]{1,4}天吗?", short)):
        return Reply("网络信息补充", "请先核对剩余天数对应的是套餐到期日还是流量重置日，先不用再付款。"
                     f"若套餐和剩余流量都正常，{state.device} 客户端是没有节点、测速超时，还是显示已连接却打不开网页？")
    return None


def _staff_request(previous, text):
    """Keep explicit requests, but don't ask for unrelated order or account data."""
    if not re.fullmatch(r"(?:请|麻烦|帮我)?(?:转接?)?人工(?:客服|服务)?(?:在吗|呢)?[。!?]*"
                        r"|(?:请|麻烦)?你们尽快回复我[。!?]*", text):
        return None
    if previous in {"网站密码", "密码链接排查"}:
        message = "我会请工作人员跟进密码找回问题。请勿发送密码、验证码或重置链接。"
    elif previous in {"商店登录", "下载账号入口", "下载方式核对"}:
        message = "我会请工作人员跟进刚才的下载账号问题。已提供的提示不用重发，请勿发送密码或验证码。"
    elif previous in {"更新订阅", "导入失败", "导入状态核对", "订阅操作"}:
        message = "我会请工作人员跟进订阅导入和更新问题。已发过的资料不用重发，请勿发送订阅链接或二维码。"
    elif previous == "服务范围":
        message = "我会请工作人员确认能否提供您咨询的定制服务和相应费用。确认前先不用购买。"
    elif previous in {"线路范围", "网页访问排查", "速度与选线", "网络对照结果"}:
        message = "我会请工作人员跟进刚才的网络问题。已提供的测试结果和截图不用重发。"
    else:
        return None
    return Reply("人工", message, handoff=True)


def decide_turn(content, session, rules, now):
    """Read the current state without reserving a reply or changing its TTL."""
    state = _active(session, now)
    image_at = session.get("lastImageAt")
    image = image_at is not None and 0 <= now - image_at < IMAGE_CONTEXT_SECONDS
    answer = route(content, rules, state.step, image)
    text = compact(content)
    if quoted_reply(content):
        return Reply("待核实", None, silent=True)
    if re.fullmatch(r"(?:请问|你们|公司|这边){0,4}(?:有没有|有|提供|支持|能否)(?:单独搭建?|专用|独立)"
                    r"(?:的?节点|线路)(?:服务)?吗?[。!?]*", text):
        return Reply("服务范围", "单独搭建节点属于定制需求。现有套餐说明无法确认能否提供，"
                     "可回复「人工」咨询支持范围和费用，确认前先不用购买。")
    if answer.topic == "人工":
        request = _staff_request(state.step, text)
        if request:
            return request
    if answer.topic == "未匹配" and re.fullmatch(
        r"(?:还是|依然|仍然)(?:这个样子|这样|一样)(?:啊|呀)?[,。?]*(?:怎么回事儿?|怎么办|什么原因)(?:呢|啊)?[。?!]*", text
    ):
        if image:
            return Reply("截图核实", "我会请工作人员对照刚才的截图查看。请只补充出错的步骤，不用再发图。", handoff=True)
        return Reply("问题澄清", "您说的情况还出现在同一步吗？请告诉我是导入失败、一直重连，还是某个应用打不开。"
                     "如果已经发过截图，不用重发，也不要发送账号或订阅链接。")
    if (answer.topic == "催办" and re.fullmatch(r"回复[。!?]*", text) and not image
            and not session.get("lastAutoReply") and not session.get("manualRevision")):
        return Reply("问题澄清", "您好，请直接留言说明需要处理的问题。如果需要工作人员接手，请回复「人工」。")
    if answer.handoff:
        clarify = before_handoff(answer, text, state, image)
        if clarify:
            return clarify
    result = clarification_result(state.step, text, answer)
    if result:
        return result
    if (state.step == "验证码" and answer.topic in {"账号确认", "未匹配"}
            and re.fullmatch(r"就?是?这[个一]账[号户][。!]*", text)):
        # The preceding verification prompt already asked where the code was requested.
        return Reply("资料补充", None, silent=True)
    if answer.topic in {"导入复查", "排查后核实", "网络复查", "权益核实"} and is_resolved(content):
        return Reply("确认或致谢", None, silent=True)
    if (answer.topic == "网络中断" and state.step == "人工跟进"
            and re.search(r"(?:还是|依然|仍然).{0,5}(?:很差|很慢|很卡)|一直在连接", text)):
        return Reply("网络对照结果", "现在是客户端一直停在「连接中」，还是连上后网速慢？"
                     "请说一下换节点后的结果，已经试过的步骤不用重做。")
    if (answer.topic == "未匹配" and state.step is None and not session.get("lastAutoReply")
            and "manualUntil" in session and now - session["manualUntil"] >= STAFF_REQUEST_SECONDS
            and session.get("resolvedRevision") != session.get("manualRevision", 0)
            and re.fullmatch(r"(?:也|还是|依然|仍然)(?:不行|没用)[啊呀。!…]*", text)):
        return Reply("问题澄清", "请问现在卡在哪一步？是网站打不开、账号登录失败，还是客户端导入或连接失败？"
                     "只需告诉我当前提示，不要发送密码、验证码或订阅链接。")
    if answer.topic == "人工" and state.step in {"登录排查", "登录状态核对", "商店报错确认", "多账号确认"} and re.fullmatch(
        r"(?:唉|你好|请|麻烦|转接?|,){0,4}人工(?:客服)?(?:在否|下班了吗|在吗)?[。!?]*", text
    ):
        return Reply("人工", "我会请工作人员核实刚才的登录问题。已提供过的报错不用重发，请勿发送密码或验证码。", handoff=True)
    if answer.topic == "人工" and state.step == "人工跟进" and not re.search(r"电话|热线|微信|是人工|骂人|辱骂", text):
        return Reply("人工", "收到，我会提醒工作人员查看之前的问题。已经提供的资料不用重发。", handoff=True)
    if answer.topic == "人工" and state.step == "人工网络排查" and re.fullmatch(r"(?:转接?)?人工(?:客服)?[。!]*", text):
        return Reply("人工", "我会提醒工作人员继续跟进之前的网络排查。已发过的测试结果和截图不用重发。", handoff=True)
    if answer.topic == "人工" and state.step in {"启动排查", "安装后打不开", "电脑启动"} and re.fullmatch(
        r"(?:转接?)?人工(?:客服)?[。!]*", text
    ):
        return Reply("人工", "我会请工作人员继续查看客户端启动问题，已经提供的设备信息和截图不用重发。", handoff=True)
    if answer.topic == "截图核实" and image and state.step in {"导入失败", "热点导入", "导入状态核对"}:
        return Reply("截图核实", "已收到截图，我会请工作人员对照导入步骤查看报错。"
                     "不用重复发图，请勿发送订阅地址或二维码。", handoff=True)
    if answer.topic == "商店复查":
        if is_resolved(content):
            return Reply("确认或致谢", None, silent=True)
        if re.search(r"如果|假如|要是|万一|还没试|没有试|不是登录失败|并非登录失败", text) and not re.search(
            r"锁定|禁用|重置密码|被锁", text
        ):
            return Reply("商店登录", "如果教程里的下载账号无法登录，请先停止重复尝试。"
                         f"{TUTORIAL_STEPS}{UPDATE_NOTICE}只在 App Store 使用，不要登录系统设置。")
        if state.step == "商店登录" and re.fullmatch(
            r"(?:还是|一直)?(?:登录?不了|登录?不上|无法登录),?还有(?:其他|别的|新的)账[号户]吗[?。!]*", text
        ):
            return Reply("商店复查", "请先停止反复登录。我会请工作人员核实下载账号状态。"
                         "请只补充打码后的 App Store 报错，不要发账号、密码或验证码。", handoff=True)
    if answer.topic == "到期争议" and not image:
        clarification = _clarify_active_plan(text, state)
        if clarification:
            return clarification
    if (answer.topic == "到期争议" and state.step == "导入状态核对"
            and re.fullmatch(r"(?:我|我的)?(?:会员|套餐)(?:还)?没(?:有)?到期[呀啊吧。!]*", text)):
        return Reply("导入状态核对", "先不用续费。请回到客户端的订阅或配置列表，看原订阅是否还在。"
                     "如果还在，先点更新，无需另外扫码。")
    if answer.topic == "到期争议" and state.step in {"连接故障", "网络中断", "卡", "速度与选线"}:
        return Reply("到期争议", "请先不要重复付款。仅凭连接异常无法判断套餐是否到期，工作人员会同时核实套餐和线路。"
                     "如果还未说明，请告诉我所用的网络运营商和客户端报错，截图请遮挡账号和订阅地址。", handoff=True)
    if answer.topic == "商店复查" and re.fullmatch(
        r"(?:好的?|还有|另外|另|,|还没用完){0,5}(?:一|另一个)?(?:个)?(?:设备|手机|电脑)(?:也)?"
        r"(?:登录不上|登不上|无法登录|登录不了)了?[!?。]*", text
    ):
        return Reply("登录排查", "另一台设备无法登录的是购买网站、客户端还是 App Store？"
                     "请只告诉我设备系统和错误提示，不要发送密码或验证码。")
    if answer.topic in {"在线咨询", "问候"} and re.fullmatch(r"(?:hello|hi|在吗)[?!。]*", text):
        # A delayed nudge after troubleshooting does not mean the remedy failed.
        last, sent = session.get("lastAutoReply", (None, 0))
        if (state.step == "流量导入追问"
                and 0 <= now - session.get("manualUntil", 0) < STAFF_FOLLOW_UP_SECONDS):
            return Reply("热点导入", "刚才问的流量导入，手机上请先开启移动数据、断开 Wi-Fi，再回原网站按教程导入。"
                         "电脑可连接手机热点。会消耗手机流量，不要发送订阅链接。")
        if not state.step and last == "网络信息补充" and 0 <= now - sent < STAFF_FOLLOW_UP_SECONDS:
            return Reply("网络信息补充", "在的，刚才的网络问题解决了吗？如果仍有问题，"
                         "只需告诉我卡在导入、连接还是访问网页这一步，不要发订阅链接。")
    if answer.topic in {"问候", "在线咨询"} and state.step:
        if re.fullmatch(r"[?。!,.…]+", text):
            return Reply("待核实", None, silent=True)
        return Reply(answer.topic, "在的。您可以继续说刚才的问题，也可以直接告诉我新的问题。")
    if (answer.topic == "未匹配" and state.step in APPLE_TOPICS | {"登录排查", "密码查询"}
            and re.fullmatch(r"(?:我[说指问]的是|是)(?:网站|官网|网页)(?:的|登录|账号|密码){0,4}[。!]*", text)):
        return WEBSITE_LOGIN_REPLY
    if answer.silent or answer.handoff:
        return answer
    if is_resolved(content):
        return Reply("确认或致谢", None, silent=True)
    answer = (_account_step(text, state.step, answer)
              or _obstacle_step(text.strip("。!?,啊呀呢哦"), state.step, answer)
              or install_followup(text, state.step, answer, state.device)
              or network_followup(text, state.step, answer) or answer)
    if answer.handoff or answer.silent:
        return answer
    if state.step in NETWORK_TOPICS and "?" not in text:
        follow = _network_answer(compact(content.replace("\n", ",")).strip("。!,啊呀呢哦"), state)
        if follow:
            return follow
    if state.new_site and not _old_site(text):
        if answer.topic == "未匹配":
            return after_transfer(text, "迁移后导入") or answer
        if answer.topic in _SETUP and answer.content:
            # "导入步骤" may follow "教程位置" and vice versa. The site survives both.
            guidance = re.sub(r"原购买网站|原网站|同一网站", "新站", answer.content)
            return replace(answer, content=guidance, check_renewal=False)
    return answer


def _old_site(text):
    return re.search(r"原购买网站|原网站|旧站|老站", text)


def _with_facts(prior, text):
    devices = [(m.start(), label) for label, pattern in _DEVICES.items() for m in re.finditer(pattern, text)
               if not text[max(0, m.start() - 2):m.start()].endswith(("不是", "不用", "非"))]
    device = max(devices)[1] if devices else prior.device
    carriers = _CARRIER.findall(text)
    carrier = carriers[-1] if carriers else prior.carrier
    changed = prior.device and device != prior.device
    attempts = tuple(dict.fromkeys((() if changed else prior.attempts) + _attempts(text)))
    symptom = next((name for name, pattern in _SYMPTOMS.items() if re.search(pattern, text)),
                   "" if changed else prior.symptom)
    return replace(prior, device=device, carrier=carrier, attempts=attempts, symptom=symptom)


def remember_turn(session, content, decision, now, repeat=False):
    """Record a completed turn. Brief acknowledgements never extend a topic's TTL."""
    step = decision.topic
    if step not in {"问候", "在线咨询", "地区补充", "确认或补充", "确认或致谢", "打开异常"} or is_resolved(content):
        session.pop("staffPortal", None)
    if step in {"敏感资料", "正文不可用"} or step in _SOCIAL or decision.handoff:
        return
    text = compact(content)
    if decision.silent and (is_resolved(content) or
                            step == "确认或致谢" and any(is_resolved(line) for line in content.splitlines())):
        # A later issue starts fresh even if the previous answer is on cooldown.
        for key in ("dialogue", "lastAutoReply", "recentReplies", "lastMissAt", "lastImageAt", "loginNotice", "handoffReceipt"):
            session.pop(key, None)
        if session.get("manualUntil", 0) <= now:
            session.pop("staffTopic", None)
            session.pop("manualUntil", None)
        return
    previous = _active(session, now)
    at = previous.at if repeat and previous.step == step else now
    if decision.silent:
        if step == "确认或补充" and payment_context_at(content, now, None) is not None:
            session["lastPaymentAt"] = now
        if step != "资料补充" or previous.step not in _SETUP:
            return
        # A contact and a device can arrive together. Discard the entire
        # contact field before extracting facts (even "mac" can be an alias).
        detail = re.sub(r"^\s*\S+@\S+\s+", "", content) if previous.step in NETWORK_TOPICS else content
        if not is_device_detail(detail):
            return
        text = compact(detail)
        step = previous.step
    if step not in _SETUP:
        entry = (decision.site, decision.sent) if isinstance(decision, EntryReply) else None
        session["dialogue"] = _Memory(at, step if step in _KNOWN else None, entry=entry)
        return
    prior = previous if previous.step in _SETUP else _Memory(now)
    new_site = step == "迁移后导入" or (prior.new_site and not _old_site(text))
    session["dialogue"] = replace(_with_facts(prior, text), at=at, step=step, new_site=new_site)


def context_summary(session, now, *, handoff_text=None):
    """Produce an allowlisted summary, with no names, identifiers or free text."""
    state = _active(session, now)
    if handoff_text:
        state = _with_facts(state, compact(handoff_text))
    parts = []
    if state.step in _KNOWN:
        parts.append("当前步骤 " + state.step)
    if state.new_site:
        parts.append("按新站教程操作")
    if state.device in _DEVICES:
        parts.append("设备 " + state.device)
    if state.carrier in _CARRIERS:
        parts.append("运营商 " + state.carrier)
    if state.symptom in _SYMPTOMS:
        parts.append("现象 " + state.symptom)
    attempts = [name for name in _TRIED if name in state.attempts]
    if attempts:
        parts.append("已尝试 " + "、".join(attempts))
    paid = session.get("lastPaymentAt")
    if paid is not None and 0 <= now - paid < CONTEXT_SECONDS:
        parts.append("客户称已付费或套餐仍有效，尚未核实")
    return "，".join(parts)
