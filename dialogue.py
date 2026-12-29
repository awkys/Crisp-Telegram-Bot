"""Bounded, per-conversation context. No message bodies or arbitrary rule labels."""

import re
from dataclasses import dataclass, replace
from typing import Optional

from apple_accounts import TUTORIAL_STEPS, UPDATE_NOTICE
from install_followup import install_followup
from network_followup import network_followup
from support import (
    APPLE_TOPICS, CONTEXT_SECONDS, EXPIRY_DISPUTE, IMAGE_CONTEXT_SECONDS, NETWORK_TOPICS,
    PAYMENT_TOPICS, STORE_REVIEW, WEBSITE_LOGIN_REPLY, Reply, after_transfer, compact, context_topic,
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


# Only these locally defined labels can enter the summary sent to staff/the model.
_SETUP = NETWORK_TOPICS | {
    "使用教程", "恢复客户端", "开通与导入", "人工指导导入", "导入操作确认", "安装后导入",
    "订阅操作", "导入状态核对", "安装环境", "下载页面", "下载后操作", "下载安装",
    "启动排查", "网络变化", "设备对比", "地区补充", "人工已迁移",
    "下载受阻", "客户端选择", "速度澄清", "下载速度", "线路列表", "连接步骤",
    "应用访问", "问题澄清", "首次使用", "如何使用", "定位下载", "电脑启动", "安装后打不开",
    "导入保存", "配置授权", "版本核对",
}
_KNOWN = _SETUP | APPLE_TOPICS | PAYMENT_TOPICS | {
    "登录提醒", "验证码", "网站密码", "登录排查", "网站登录", "商店退出", "商店验证",
    "网站账号核对", "原站登录", "登录异常", "账号确认", "商店验证提示", "个人苹果账号",
    "套餐迁移", "迁移前确认", "续费提醒", "流量核对", "套餐咨询", "套餐对比", "注册",
    "人工待迁移", "人工账号排查", "人工浏览器排查", "人工已指导", "人工跟进", "先前排查",
    "人工优惠说明", "人工密码核实", "微信内打开", "网页要求登录", "苹果", "商店下载费用",
    "网站找回", "网站入口", "订单凭证", "流量与周期", "旧站权益", "密码查询", "退款",
    "套餐规格", "套餐速率", "月付周期", "价格", "注册网址", "注册邮箱", "登录安全核实",
    "开通前咨询", "商店语言", "商店搜索", "流量结转", "设备限制", "登录位置确认", "密码链接排查",
    "购买入口",
}
_DEVICES = {
    "iOS": r"苹果手机|苹果平板|iphone|ipad|ios",
    "安卓": r"安卓(?:手机)?|android",
    "Windows": r"windows|win(?:7|10|11)",
    "macOS": r"苹果电脑|mac(?:os|book)?",
}
_CARRIERS = ("移动", "联通", "电信", "广电")
_CARRIER = re.compile(r"(?<!不是)(?<!非)(?:中国)?(" + "|".join(_CARRIERS) + r")(?!端|到)")
_DETAIL = re.compile(
    r"(?:我|是|用的?|这边|手机|系统|中国|运营商){0,6}(?:"
    + "|".join((*_DEVICES.values(), *_CARRIERS)) + r")(?:系统|网络|宽带|的)?"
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
_RESOLVED = re.compile(r"(?:(?:你好|您好|谢谢|好的)[,。!]*){0,2}(?:问题|我|vpn)?"
                       r"(?:已(?:经)?解决|(?:已(?:经)?|现在|都)?(?:解决了|能用了|可以用?了|恢复正常了?|好了|行了))"
                       r"(?:,?谢谢[您你]?)?[。!~]*")
_SOCIAL = {"问候", "在线咨询", "AI", "未匹配"}
_SYMPTOMS = {
    "节点超时": r"(?:节点|全部|所有|全都|都|测速|延迟)(?:全[部都]?|均|显示|都)?超时",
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
    previous = context_topic(now, topic if topic in _KNOWN else None, stamp,
                             session.get("manualUntil"), session.get("staffTopic"))
    return _Memory(now, previous, previous == "人工已迁移")


def _attempts(text):
    statements = [s for s in re.split(r"(?<=[。?!,])", text)
                  if not re.search(r"[?]|还没|没(?:有)?试|没有|并未|能否|要不要|如果|怎么", s)]
    return tuple(name for name, pattern in _TRIED.items() if any(re.search(pattern, s) for s in statements))


def is_resolved(content):
    text = compact(content)
    recovered = (re.search(r"[,。](?:但|但是|不过)?(?:现在|后来|后面|最后|刚才|刚刚)(?:已经?|又|就)?"
                           r"(?:好了|恢复正常了?|能用了|可以用了|解决了)(?:,?谢谢)?[。!]*$", text)
                 and re.search(r"导入|节点|连接|重启|登录|试过|试了", text)
                 and not re.search(r"如果|假如|要是|是否|会不会|[?]|退款|扣款|订单|支付|付费|密码|验证码", text))
    return bool(_RESOLVED.fullmatch(text) or network_resolved(text) or recovered)


def is_device_detail(text):
    normalized = compact(text.replace("\n", ",")).strip("。!,啊呀呢哦")
    pieces = re.split(r"[,。]+", normalized, maxsplit=1)
    return all(_DETAIL.fullmatch(piece) for piece in pieces)


def _network_answer(text, state):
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


def _clarify_account(short, previous, answer):
    """A payment, account label or device change can clarify an earlier request."""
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
    if answer.topic in {"价格", "套餐咨询", "未匹配"} and re.fullmatch(
        r"(?:我|之前|当时){0,3}(?:买|购买|付款)(?:的时候|时)(?:我|记得|好像|应该){1,4}是[\u4e00-\u9fff]{1,10}加速器", short
    ):
        return Reply("订单澄清", "请先核对购买时的订单邮件和账单里的商户名称。您是要确认在哪个网站购买，"
                     "还是已经找到网站但登录不了？请勿发送完整支付凭证。")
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


def _account_step(text, previous, answer):
    """Use a specific obstacle to advance the conversation before deduplication."""
    short = text.strip("。!?,啊呀呢哦")
    clarification = _clarify_account(short, previous, answer)
    if clarification:
        return clarification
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
    if previous in APPLE_TOPICS and re.fullmatch(
        r"(?:ios)?(?:appstore|苹果商店|苹果|apple)(?:id|账[户号])(?:一直|都|显示|提示){0,3}异常了?", short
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


def decide_turn(content, session, rules, now):
    """Read the current state without reserving a reply or changing its TTL."""
    state = _active(session, now)
    image_at = session.get("lastImageAt")
    image = image_at is not None and 0 <= now - image_at < IMAGE_CONTEXT_SECONDS
    answer = route(content, rules, state.step, image)
    text = compact(content)
    if quoted_reply(content):
        return Reply("待核实", None, silent=True)
    if answer.topic == "商店复查":
        if is_resolved(content):
            return Reply("确认或致谢", None, silent=True)
        if re.search(r"如果|假如|要是|万一|还没试|没有试|不是登录失败|并非登录失败", text) and not re.search(
            r"锁定|禁用|重置密码|被锁", text
        ):
            return Reply("商店登录", "如果教程里的下载账号无法登录，请先停止重复尝试。"
                         f"{TUTORIAL_STEPS}{UPDATE_NOTICE}只在 App Store 使用，不要登录系统设置。")
    if (answer.topic == "到期争议" and state.step == "导入状态核对"
            and re.fullmatch(r"(?:我|我的)?(?:会员|套餐)(?:还)?没(?:有)?到期[呀啊吧。!]*", text)):
        return Reply("导入状态核对", "先不用续费。请回到客户端的订阅或配置列表，看原订阅是否还在。"
                     "如果还在，先点更新，无需另外扫码。")
    if answer.topic == "商店复查" and re.fullmatch(
        r"(?:好的?|还有|另外|另|,|还没用完){0,5}(?:一|另一个)?(?:个)?(?:设备|手机|电脑)(?:也)?"
        r"(?:登录不上|登不上|无法登录|登录不了)了?[!?。]*", text
    ):
        return Reply("登录排查", "另一台设备无法登录的是购买网站、客户端还是 App Store？"
                     "请只告诉我设备系统和错误提示，不要发送密码或验证码。")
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
              or install_followup(text, state.step, answer)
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
    if step in {"敏感资料", "正文不可用"} or step in _SOCIAL or decision.handoff:
        return
    text = compact(content)
    if decision.silent and (is_resolved(content) or
                            step == "确认或致谢" and any(is_resolved(line) for line in content.splitlines())):
        # A later issue starts fresh even if the previous answer is on cooldown.
        for key in ("dialogue", "lastAutoReply", "recentReplies", "lastMissAt", "lastImageAt"):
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
        if step != "资料补充" or previous.step not in _SETUP or not is_device_detail(content):
            return
        step = previous.step
    if step not in _SETUP:
        session["dialogue"] = _Memory(at, step if step in _KNOWN else None)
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
