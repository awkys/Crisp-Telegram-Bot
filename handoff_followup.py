"""Narrow self-service alternatives and follow-ups for potential handoffs.

The caller has already checked for sensitive details, explicit staff requests
and urgent matters. No requests to external services or message history here.
"""

import re

from apple_accounts import TUTORIAL_STEPS, UPDATE_NOTICE
from navigation import distinct_sites
from network_followup import speed_clarification
from support import PERSONAL_APPLE_HELP, STORE_LOGIN_REPLY, WEBSITE_LOGIN_REPLY, Reply


_STORE_CHECK = Reply("商店复查", "不用再试其他账号。我会请工作人员核实下载账号的登录情况。"
                     "已有的报错不用重发，请勿发送账号、密码或验证码。", handoff=True)
_LOGIN_CHECK = Reply("登录复查", "不用再反复登录。我会请工作人员结合前面的情况核实。"
                     "如果有新的报错，只需补充提示文字，请勿发送密码或验证码。", handoff=True)
SITE_NUDGE = Reply("确认网站", "我在。请看注册邮件里的站点名称，只回复名称即可，不用发登录链接。"
                  "如果记不清，可以回复「不记得」，我会请工作人员核实。")
SITE_ACCOUNTS = Reply("旧站权益", "不同站点的登录账号可能不互通。请核对购买邮件里的站名，再去原站登录。"
                      "如果打开后跳到了另一站，只需说出两个站名，先别重复付款。")
_STORE_ERROR = re.compile(
    r"(?:我|都|还是|仍然|依然|一直|已|已经|试了|试过了?|刷新了|重试了|显示|提示|,){0,6}"
    r"(?:(?:这|那)?(?:[两二2几多]个|所有|全部)|这个|那个)?(?:共享|下载|苹果|商店|appstore)?"
    r"(?:账[号户]|id)?(?:都|全|也|已|被|提示|显示|还是|登录时|登录时就|下载时){0,5}"
    r"(?:不行|没用|失败|验证失败|登录?不上|登录?不了|无法登录|登录失败|锁定|锁了|禁用|"
    r"密码(?:错误|不对|不正确)|下载失败|报错|用不了|不能用)了?"
)
_LOGIN_RESTATEMENT = re.compile(
    r"(?:我|这个|是|我的)?(?:(?:海外|外区|美区)的?(?:账[户号]|id)(?:显示|提示)?"
    r"|(?:海外|外区|美区)?(?:苹果|apple|appstore|共享|下载)(?:账[户号]|id)(?:显示|提示))"
    r"(?:无法登录|不能登录|登录?不(?:上|了|进去))了?"
)
_VERIFY_QUESTION = re.compile(
    r"(?:请问|显示|提示|出现|登录时|appstore){0,4}验证失败[,。]?(?:是?什么(?:情况|意思|原因)|怎么回事|咋回事)"
)
_STORE_RETRY = re.compile(
    r"(?:我|已|已经|在商店|在appstore){0,3}"
    r"(?:刷新(?:了|过|后)?(?:教程)?|换了?(?:一个)?(?:新|其他)?账号|用(?:了|过)?最新(?:的)?账[户号])"
    r"(?:,|还是|仍然?|依然|也|后|提示|显示){0,5}(?:不行|验证失败|登录失败|登录?不(?:上|了)|无法登录)了?"
)
_ALL_DOWNLOADS_FAILED = re.compile(
    r"(?:你们?(?:发|给)的|教程里的)(?:这些|这几个)?(?:下载|共享)?(?:账[号户]|id)?(?:全都|都)(?:不行|用不了|没用)$"
    r"|(?:还是|仍然|依然)(?:不行|不可以|没用|登录?不上)[,。]?(?:全部|全都|都)(?:试|用)过了?$"
)


_TERM_CORRECTION = re.compile(
    r"(?:我|我的|套餐|会员|还|并){0,4}(?:没(?:有)?|并未|未|哪(?:里|儿)?|那里|不可能|怎么可能)(?:过期|到期)了?[啊呀呢,。]*"
    r"(?:(?:我)?(?:买的\d{1,3}天的?|刚买的|还有[一二两三四五六七八九十百几\d]{1,4}天)(?:能不能解决)?)?"
    r"|我?(?:今年|明年)?\d{1,2}月份?才到期"
)


def _term_correction(short, state):
    """A reported remaining term can clarify a fault. Never dismiss a billing discrepancy."""
    previous = state.step
    if previous in {None, "问候", "在线咨询"} and re.fullmatch(r"(?:怎么|哪里|哪儿)(?:过期|到期)了", short):
        return Reply("过期对象确认", "请问是购买网站显示套餐到期，还是客户端订阅、登录链接或下载账号提示失效？"
                     "请先不要重复付款，只需告诉我页面名称和提示文字。")
    if previous == "导入失败" and re.fullmatch(r"(?:我|我的)?(?:会员|套餐)(?:不是)?还有\d{1,3}天到期吗", short):
        return Reply("导入状态核对", "套餐有效期和导入报错需要分开看，先不用续费。请看客户端是没有添加订阅，"
                     "还是已有订阅但更新时报错？只需提供错误文字，请勿发送订阅地址。")
    remaining_data = re.fullmatch(r"我?还(?:有|剩)\d{1,4}个?gb?,?哪里用完了", short)
    if not remaining_data and not _TERM_CORRECTION.fullmatch(short):
        return None
    if previous in {"商店登录", "苹果账号", "下载账号入口"}:
        if remaining_data:
            return None
        return Reply("商店报错确认", "套餐还在有效期内就不用续费。App Store 下载账号单独验证，"
                     "请只说商店显示的是账号锁定、密码错误，还是要求验证手机号。不要发密码或验证码。")
    if previous == "验证码" and not remaining_data:
        return Reply("验证码来源", "套餐有效期与验证码的时效分开计算。若是教程中的下载账号要求验证陌生号码，"
                     f"请取消验证，付费后刷新原网站的 iOS 教程。{UPDATE_NOTICE}若是网站验证，请以最新邮件为准。不要发送验证码。")
    if previous in {"登录排查", "登录异常"} and not remaining_data:
        step = ("如果重新打开后页面还在转圈，请告诉我卡在哪个页面。" if previous == "登录异常"
                else "如果提示账号锁定，请先停止尝试。只需补充提示文字，不要发密码或验证码。")
        return Reply("登录状态核对", "先不用续费，套餐有效期和登录状态是分开的。" + step)
    if previous in {"连接故障", "网络中断", "卡", "速度与选线"} and not state.attempts:
        if previous in {"速度与选线", "卡"}:
            return Reply("网络信息补充", "先不用续费。请只补充当前运营商和正在用的节点名，已说过的不用重发。"
                         "如果手机和电脑都慢，请说明它们是否连着同一个 Wi-Fi。")
        if remaining_data:
            return Reply("网络信息补充", "您看到还有剩余流量，先不用购买。请告诉我当前用的节点名称，"
                         "以及其他节点是否也不能用。截图请遮挡账号和订阅地址。")
        return Reply("网络信息补充", "先不用重复付款。若原网站套餐和流量都正常，请看客户端是没有节点、节点超时，"
                     "还是已连接但打不开网页？若已扣款而套餐未生效，请直接说明订单状态。")
    return None


def before_handoff(answer, text, state, image):
    """Ask one bounded question only when the current reply lacks a key fact."""
    short = text.strip("。!?啊呀呢哦,~…")
    previous = state.step
    if (answer.topic == "排查后核实" and previous == "人工跟进"
            and re.search(r"(?:都|全都|全部)试过了?$", short)
            and len(set(re.findall(r"电信|联通|移动|广电|无线网|有线|热点|wi-?fi", short))) >= 2):
        return Reply("排查后核实", "您已经试过多种网络，先不用再换网络。我会请工作人员结合这些测试结果核实连接问题。"
                     "已提供的资料不用重发。", handoff=True)
    if (previous == "账号切换" and answer.topic == "催办"
            and re.fullmatch(r"(?:麻烦|请)?你们(?:帮我)?(?:解决|处理)一下", short)):
        return Reply("催办", "我会请工作人员跟进刚才的账号问题。若还没提过，请只补充是网站还是 App Store 出错，"
                     "以及页面提示的文字。不用发账号、密码或验证码。", handoff=True)
    if (answer.topic == "多次尝试失败" and not previous and not image
            and re.fullmatch(r"(?:还是|仍然)不行[,。]?是(?:福建|广东|浙江|江苏|上海|北京|山东|河南|四川|"
                             r"湖南|湖北|河北|陕西|山西|广西|江西|重庆|辽宁|安徽|云南|贵州|天津|甘肃|吉林|"
                             r"黑龙江|内蒙古|新疆|宁夏|海南|青海|西藏|联通|移动|电信)的", short)):
        return Reply("问题澄清", "收到。请问是网站打不开、订阅导入失败，还是客户端连不上？"
                     "只需告诉我卡住的步骤和报错文字，不用发送订阅链接。")
    if (answer.topic == "登录安全复查" and previous in {"人工账号排查", "多账号确认"}
            and (image or "@" in text) and re.search(r"删除信任设备|删除受信任?设备|一直换着弹窗", short)):
        return Reply("登录安全复查", "我会请工作人员结合刚才的资料核实。客服不能代您移除受信任设备。"
                     "请取消非本人发起的登录请求，勿抹掉设备或发送密码、验证码。", handoff=True)
    if answer.topic in {"请求跟进", "速度核实"} and not state.attempts:
        return speed_clarification(short, previous)
    if answer.topic == "到期争议":
        return _term_correction(short, state)
    if (answer.topic == "权益核实" and previous in {"流量与周期", "流量核对"}
            and re.fullmatch(r"(?:现在|我)?只能看到(?:1[0-2]|[1-9])月", short)):
        return Reply("明细范围", "请在原网站的流量明细里查看是否能切换月份或日期范围，再对照套餐生效日和下次重置日。"
                     "页面只显示当月，不一定代表历史用量已清零。如果没有日期选项，请告诉我需要核对的月份。")
    if answer.topic == "仍未解决":
        if previous == "登录排查" and not image and re.fullmatch(r"(?:还是|仍然|依然)(?:不行|不可以)", short):
            return Reply("登录状态核对", "请先暂停重试。网站登录请核对原站和注册邮箱，个人 Apple 账号请联系 Apple 支持。"
                         "如果是教程里的下载账号，请回复「下载账号」。不要发送账号、密码或验证码。")
        if previous == "人工已重置" and re.fullmatch(r"(?:还是|仍然|依然)不行", short):
            return Reply("重置后复查", "您说重置后仍然无法使用，我会请工作人员接着核对重置结果。"
                         "如有新提示，只需补充错误文字，不用重新描述整个问题。", handoff=True)
        if previous == "人工账号排查" and short in {"两个都试了", "每个都试了"} and not image:
            return Reply("多账号确认", "两次尝试的结果一样吗？如果仍有报错，请只说明页面和提示文字，不用再试或提供密码。")
    if (previous in {"商店登录", "商店报错确认", "登录状态核对"}
            and answer.topic in {"商店复查", "多次尝试失败", "排查后核实"}
            and re.fullmatch(r"(?:如果|假如|要是|万一)(?:刷新|换账号|重试)(?:了|过|后)?(?:教程)?"
                             r"(?:还是|仍然|也)(?:不行|验证失败|登录?不了|登录?不上)(?:怎么办|怎么处理)?", short)):
        return Reply(previous, "不用反复尝试。如果操作后仍然失败，直接说「已尝试仍然失败」，"
                     "工作人员会核实。请勿发送密码或验证码。")
    if answer.topic == "商店复查" and previous == "商店登录" and not image:
        if _VERIFY_QUESTION.fullmatch(short):
            return Reply("商店报错确认", "「验证失败」表示这次登录没通过，仅凭提示无法确定原因。请先暂停重试。"
                         "个人账号请联系 Apple 支持。若是教程里的下载账号，付费后刷新原站 iOS 教程。"
                         "如果已用最新账号仍报错，请告诉我是登录时还是下载时报错，不要发密码或验证码。")
        if _LOGIN_RESTATEMENT.fullmatch(short):
            return Reply("商店报错确认", "先不用再试。App Store 具体显示账号锁定、验证失败，还是要求验证手机号？"
                         "如需验证陌生号码请取消。只需补充提示文字，不要发送账号、密码或验证码。")
        if re.fullmatch(r"(?:我|是|是我)?共享(?:账[户号]|id)用不了", short):
            return Reply("商店报错确认", "明白，您说的是下载账号。请问是 App Store 登录时就报错，还是登录后下载时才出错？"
                         "请只说明提示文字，不要发送密码或验证码。")
    if answer.topic == "商店复查" and previous == "商店登录" and re.fullmatch(
        r"(?:我|是我)?登录?不了你们的(?:商店|appstore)id", short
    ):
        return _STORE_CHECK
    if (answer.topic == "登录位置核实" and previous == "人工账号排查" and not image
            and re.fullmatch(r"(?:为什么)?(?:我|我的)?手机一直显示这个", short)):
        return Reply("登录位置确认", "请只说手机上显示的提示文字，出现位置是 App Store 还是系统设置顶部？"
                     "如果是陌生登录请求请先取消，不要发送密码、验证码或抹掉设备。")
    if (answer.topic == "截图核实" and previous == "商店登录入口"
            and re.fullmatch(r"(?:那|这|我)?(?:怎么办|怎么操作|怎么弄)", short)):
        return Reply("商店报错确认", f"如果是刚才说的 App Store 登录页，{TUTORIAL_STEPS}{UPDATE_NOTICE}"
                     "请仅在 App Store 登录。若提示有变化，请只说报错文字，不要发送密码或验证码。")
    if answer.topic == "多次尝试失败" and previous == "请求重发" and short == "里面的还是没用":
        return Reply("问题澄清", "请问是打开页面就失败、登录时提示错误，还是导入到客户端时失败？"
                     "请只说明卡住的步骤，不用粘贴原链接或账号。")
    if answer.topic == "催办" and not image and re.fullmatch(
        r"(?:请问|可以|能|能否|麻烦){0,3}(?:现在|在线)回复(?:我|一下)?吗?", short
    ):
        if previous in {"苹果账号", "下载账号入口"}:
            return Reply("下载方式核对", "我在。请问您是找不到原网站的 iOS 教程，还是付费后刷新了教程却看不到账号，"
                         "或是 App Store 登录遇到了报错？请勿发送密码。")
        if previous == "确认网站":
            return SITE_NUDGE
    return None


def _verification_result(previous, short):
    """A page label locates an error. It does not prove a system sign-in."""
    if previous == "商店验证提示" and re.fullmatch(r"(?:发生了?|提示|显示|出现了?){0,2}未知(?:的)?验证错误", short):
        return Reply("商店验证提示", "收到，提示是「未知验证错误」。请先暂停重试。若是在 App Store 使用教程里的下载账号，"
                     f"付费后回原网站刷新 iOS 教程。{UPDATE_NOTICE}若出现在系统设置里，请勿继续登录，告诉我提示位置即可。")
    location = re.fullmatch(r"(?:是|就|在|登录的是|提示在){0,3}(系统设置|手机设置|设置|icloud|"
                            r"appstore|苹果商店|应用商店|商店|网站|官网|网页|用户中心)(?:里|里面|上|顶部)?", short)
    if location:
        if location[1] in {"网站", "官网", "网页", "用户中心"}:
            return WEBSITE_LOGIN_REPLY
        if location[1] in {"系统设置", "手机设置", "设置", "icloud"}:
            return Reply("系统验证确认", "请勿在系统设置中登录共享账号。设置顶部显示的是您自己的账号，"
                         "还是陌生账号？不要抹掉设备，也不要发账号、密码或验证码。")
        return Reply("商店验证", "请先暂停在 App Store 重试。如果商店要验证陌生号码，请取消。"
                     "这是您自己的 Apple 账号还是教程里的下载账号？请只说明类型，不要发送账号、密码或验证码。")
    if previous in {"商店验证", "系统验证确认"}:
        if re.fullmatch(r"(?:显示的|登录的|顶部|是){0,3}(?:我自己的?|我的|自己的?|个人的?)(?:苹果|apple)?(?:账号|账户|id)?", short):
            return Reply("个人苹果账号", "请保留您自己的账号，不要换成共享账号。如果个人 Apple 账号验证仍失败，"
                         "请通过 Apple 官方支持核实。不要发送密码或验证码。")
        if previous == "系统验证确认" and re.fullmatch(
            r"(?:我|一直|还是|仍然|现在){0,3}(?:退出不了|无法退出|退不出来?|退出失败)了?", short
        ):
            return Reply("登录位置核实", "先不要反复操作或抹掉设备。我会请工作人员核实设置里的退出错误。"
                         "只需提供打码后的提示，不要发账号、密码或验证码。", handoff=True)
        if re.fullmatch(r"(?:显示的?|登录的|顶部|这个|是|我|登录了){0,3}"
                        r"(?:别人的|陌生的?|共享的?|你们的|教程里的|下载的?|不是我?自己的?|不是我的?)"
                        r"(?:苹果|apple)?(?:账号|账户|id)?(?:怎么办)?", short):
            if previous == "系统验证确认":
                return Reply("登录位置核实", "请先停止操作，不要抹掉设备，也不要发送账号、密码或验证码。"
                             "我会请工作人员核实设置中显示的陌生账号。", handoff=True)
            return Reply("商店报错确认", "请仅在 App Store 使用下载账号，不要登录系统设置。"
                         f"付费后可刷新原网站 iOS 教程。{UPDATE_NOTICE}若仍报错，请只说错误文字，不要发送验证码。")
    if re.fullmatch(
        r"(?:我|已经?|在appstore|在商店|,){0,4}"
        r"(?:换了(?:另一个|其他|[两二三几多2-9]个)?(?:下载|共享|苹果)?(?:账[户号]|号|id)"
        r"|(?:这|那)?[两二三几多2-9]个(?:下载|共享|苹果)?(?:账[户号]|号|id)(?:都试过了?|都试了|都)|刷新了教程)"
        r"[,。]?(?:都|还|还是|仍然|一直|提示|显示|发生){0,4}"
        r"(?:未知(?:验证)?错误|验证错误|验证失败|这个错误|同样的错误)了?", short
    ):
        return _STORE_CHECK if previous == "商店验证" or "appstore" in short else _LOGIN_CHECK
    return None


def _login_result(previous, short):
    if previous in {"商店验证提示", "商店验证", "系统验证确认"}:
        return _verification_result(previous, short)
    if previous in {"商店登录", "商店报错确认", "登录状态核对"} and (
        _STORE_RETRY.fullmatch(short) or re.fullmatch(r"已(?:经)?尝试(?:过)?仍然?失败", short)
    ):
        return _LOGIN_CHECK if previous == "登录状态核对" else _STORE_CHECK
    if previous in {"商店登录", "下载方式核对", "商店报错确认"} and _ALL_DOWNLOADS_FAILED.fullmatch(short):
        return _STORE_CHECK
    if previous in {"登录状态核对", "商店报错确认"}:
        if re.fullmatch(r"(?:在|是|就在)?(?:系统设置|手机设置|设置|icloud)(?:里|顶部|里面)?", short):
            return _verification_result(previous, short)
        if re.fullmatch(r"(?:是|我用的|我登录的){0,2}(?:我?自己的?|个人的?)(?:苹果|apple)?(?:账[户号]|id)?", short):
            return Reply("个人苹果账号", PERSONAL_APPLE_HELP)
        if re.fullmatch(r"(?:是|在)?(?:官网|网站|网页|原网站)(?:上|登录)?", short):
            return WEBSITE_LOGIN_REPLY
        if re.fullmatch(r"(?:是|在)?(?:教程里|共享|下载|appstore|苹果商店|商店)(?:用的?|的)?(?:账[户号]|id)?", short):
            if previous == "登录状态核对":
                return STORE_LOGIN_REPLY
            return Reply("商店报错确认", "下载账号仅在 App Store 使用，切勿登录系统设置。"
                         f"付费后请刷新原站 iOS 教程。{UPDATE_NOTICE}如已刷新仍无法登录，请直接说明，不要发密码或验证码。")
    if previous == "账号切换" and re.fullmatch(r"(?:我|还是)?(?:登录?不上|登录?不了|无法登录)", short):
        return Reply("商店登录", "如果是下载账号，请先暂停尝试，只说一下 App Store 的错误提示。"
                     "如果是网站登录失败，请告诉我网站名称。不要发送密码或验证码。")
    if previous == "登录位置确认" and re.fullmatch(r"(?:这个|那|我)?(?:怎么处理|怎么办|怎么解决)", short):
        return Reply("登录位置核实", "非本人发起的验证请先取消。仅在 App Store 登录过下载账号，可点商店头像确认是否已退出。"
                     "若系统设置顶部显示陌生账号，请勿抹掉设备。我会请工作人员核实这个提示。", handoff=True)
    if previous == "多账号确认" and _STORE_ERROR.fullmatch(short.rstrip("🤣😢!。")):
        return _LOGIN_CHECK
    if previous == "验证码来源":
        if re.fullmatch(r"(?:是|登录)?(?:官网|网站|网页)?(?:的?邮箱)?(?:验证)?", short) and re.search(r"网|邮箱", short):
            return Reply("验证码", "请核对网站填写的邮箱，再从同一页面重新获取一次验证码，查看收件箱和垃圾箱。"
                         "不要发送验证码。如果仍收不到，请告知网站名称。")
        if short in {"还是没有", "还是收不到", "没有收到", "没收到"}:
            return Reply("验证跟进", "我会请工作人员核实验证问题。只需说明验证页面和请求时间，请不要提供验证码。", handoff=True)
    if previous == "登录状态核对" and _STORE_ERROR.fullmatch(short):
        return _LOGIN_CHECK
    if previous == "登录状态核对" and re.fullmatch(r"(?:还是|仍然)?一直转圈(?:圈)?", short):
        return _LOGIN_CHECK
    if previous == "下载方式核对" and re.fullmatch(r"(?:还是|仍然)?(?:看不到|找不到|没有)(?:下载|苹果)?账号", short):
        return Reply("账号入口核实", "我会请工作人员核实教程里的账号入口。请只补充原站名称和教程页面的提示，"
                     "无需重复付款或发送账号密码。", handoff=True)
    if previous in {"商店登录", "商店报错确认"} and re.fullmatch(
        r"(?:美区|appstore|海外|外区)id(?:还是|仍然)?(?:用不了|不能用)", short
    ):
        return _STORE_CHECK
    if previous != "商店报错确认":
        return None
    # After asking *when* verification failed, a specific step is the answer.
    if (_LOGIN_RESTATEMENT.fullmatch(short)
            or re.fullmatch(r"(?:是|在)?(?:下载|登录)(?:的时候|时|的过程中)", short)
            or (re.search(r"(?:下载|登录)(?:的过程中|时|的时候|登录|账[号户]){1,4}(?:显示|提示)?验证失败$", short)
                and not re.search(r"如果|假如|万一|还没|并非|不是|自己|个人|网站|邮箱|系统设置", short))):
        return _STORE_CHECK
    if _STORE_ERROR.fullmatch(short) or re.fullmatch(
        r"(?:还有|有没有|能不能给我|给我|换)(?:一个|其他|别的|新){0,3}的?(?:下载|共享|苹果)?账[户号]吗?"
        r"|现在有(?:新|可用的)?账号了吗", short
    ):
        return _STORE_CHECK
    if re.fullmatch(r"(?:我说的)?是?共享(?:账[号户](?:id)?|id)(?:用不了|不能用),?不是(?:节点|网络|线路)(?:的问题)?", short):
        return Reply("商店复查", "明白，出错的是共享下载账号。我会请工作人员核实账号状态。"
                     "先不要再试其他账号，已有的描述不用重发，也不要发送密码或验证码。", handoff=True)
    if re.fullmatch(r"(?:我说的)?是?(?:安装|下载)(?:小火箭|shadowrocket)(?:用)?的账[户号]"
                    r"|(?:我|套餐|会员)?还(?:有|剩)\d{1,3}天", short):
        return Reply("资料补充", None, silent=True)
    if re.fullmatch(r"我?(?:已经?)?试过了", short):
        return Reply("多账号确认", "不用再试。请只告诉我是否仍然报错，以及是哪一类提示，不要发密码或验证码。")
    return None


def clarification_result(previous, text, answer):
    """Handle the result of a clarification, including retry failures and a new billing concern."""
    short = text.strip("。!?啊呀呢哦,~…")
    # A single burst can contain both the store error and the attempted remedies.
    if (answer.topic in {"商店登录", "商店复查"} and _ALL_DOWNLOADS_FAILED.search(short)
            and not re.search(r"如果|假如|万一|还没|并非|不是|自己|个人|网站|节点|网络|订阅", short)):
        return _STORE_CHECK
    if answer.silent or (answer.handoff and answer.topic not in {"排查后核实", "仍未解决"}):
        return None
    if re.fullmatch(r"(?:还是|仍然)?不行[,。]?(?:我觉得|应该|可能)?不是账[户号]的?(?:原因|问题)", short):
        return Reply("登录排查", "先不用换账号。是网页可以登录、手机上失败，还是两边都登录不了？"
                     "只需说出失败的页面和提示文字，不要发送密码或验证码。")
    if previous == "登录排查" and re.fullmatch(
        r"(?:我|在|我在)?(?:官网|网站|网页)(?:上|登录)?(?:就|是|能|可以|正常){1,4}登录?[,。]?"
        r"(?:但|但是|在|手机|上|就|却){1,6}登录?不(?:了|上|进去)", short
    ):
        return Reply("登录状态核对", "网页能登录，先不用重置密码。手机上失败的是浏览器、客户端，还是 App Store？"
                     "请只说明应用名称和报错，勿发送账号或验证码。")
    login = _login_result(previous, short)
    if login:
        return login
    if (previous == "确认网站" and answer.topic in {"在线咨询", "问候"}
            and re.fullmatch(r"(?:客服[,。]?){2,6}", short)):
        return SITE_NUDGE
    if previous == "注销" and not answer.handoff:
        if re.fullmatch(r"(?:就是|是|指)?我?这[个一]账[号户]", short):
            return Reply("注销", "您是想了解注销规则，还是要申请注销当前网站账号？"
                         "如需办理，请回复「申请注销」。工作人员会先核实账号和未用权益。")
    if answer.topic == "旧站权益" and re.fullmatch(
        r"(?:请问|这个|你们?|这边|这个网站|这两个网站|和|跟|兔子冲浪|兔子|云猫|萌猫|灵溪|小火箭|,){1,8}"
        r"(?:是|算)(?:一家|同一家|同一个网站)(?:公司)?的?吗", short
    ):
        return Reply("旧站权益", "这里为多个网站提供客服支持。仅凭同一个客服入口无法确认是否由同一家公司运营。"
                     "请以原购买站点显示的账号和套餐为准。")
    if previous == "旧站权益":
        if re.fullmatch(r"(?:那|为什么|怎么|这两个网站的|两个站的){0,3}账[号户]"
                        r"(?:怎么|为什么)?(?:不一样|不通用|不同|不互通)的?吗?", short):
            return SITE_ACCOUNTS
        if distinct_sites(short):
            return Reply("旧站权益", "这两个站点的账号需分别核实。您在原站还能登录、看到原套餐吗？"
                         "如果发生跳转或原站查不到套餐，请直接说明情况，不用发送账号或付款截图。")
        if re.fullmatch(r"(?:我|原来|之前|原站|旧站|老站|现在|已经?|的|登录后|还是){0,5}(?:看不到|找不到|查不到|没有)"
                        r"(?:原来的?|之前的?)?(?:套餐|订单|会员)了?"
                        r"|(?:原站|旧站|老站|原来|之前|原)的?(?:套餐|订单|会员|年卡)(?:也|还是)?"
                        r"(?:看不到|找不到|查不到|没了|不见了|消失了)了?"
                        r"|(?:原站|旧站|老站)(?:的?账[户号])?(?:也|还是)?(?:登录?不(?:上|了)|无法登录)了?", short):
            return Reply("原站核实", "先不要重新购买。我会请工作人员核对原站和套餐归属，"
                         "已提供的站名不用重发，请勿发送密码或完整付款凭证。", handoff=True)
        if re.fullmatch(r"(?:那|我|原来|之前|购买|的){0,5}(?:套餐|会员)怎么办", short):
            return Reply("旧站权益", "请先在原购买网站查看套餐是否仍有效。新站没有显示原套餐时，"
                         "先别重复购买。如果原站也查不到，请回复「原站查不到套餐」。")
    if previous in {"流量与周期", "月付周期", "流量核对"}:
        if re.fullmatch(
            r"(?:还是说?|那|会不会|是不是|流量|到){0,4}(?:下个?月|每个?月)(?:一|1)[日号](?:就|会|自动){0,3}(?:清空|清零|重置)(?:吗|么)?", short
        ):
            return Reply("流量与周期", "若套餐标明每 30 天重置，就从生效日算满 30 天，跨月不会提前清零。"
                         "请以套餐页的「下次流量重置日」为准。")
        if re.fullmatch(r"(?:那|我|流量){0,3}(?:什么时候|哪天)(?:清零|重置|清空)"
                        r"|我?(?:没看到|看不到|找不到)(?:下次)?(?:流量)?重置(?:日期?|时间)"
                        r"|(?:我|已经?|过了|都){0,3}(?:30|三十)天了?[,。]?(?:流量|也|还|还是){0,3}没(?:有)?重置", short):
            return Reply("流量与周期", "请在购买网站查看当前套餐的生效日期和流量重置规则。若没有写明重置日，"
                         "请告诉我套餐名称和页面上的周期说明，不用发订单或账号。")
        reset = r"(?:下次)?(?:流量)?重置(?:日期?|时间)"
        if re.fullmatch(r"(?:我|页面显示|今天|现在|已经?){0,4}(?:(?:过|到)了?" + reset
                        + r"|" + reset + r"(?:已经?)?(?:过|到)了)[,。]?(?:但|可是|流量|额度|还是|也|仍然){0,5}"
                        r"(?:没(?:有)?(?:恢复|重置|刷新|更新)|为?[0零](?:gb?)?)(?:,?怎么办)?", short):
            return Reply("用量核实", "已经过了页面标明的重置日，先不要重复购买或提前开启下个周期。"
                         "请只补充购买站点和重置日期，工作人员会核实流量记录。", handoff=True)
    if previous == "支付失败" and re.fullmatch(r"我?(?:已经?)?试过?(?:好几|几|多)次了", short):
        return Reply("支付状态确认", "先暂停支付，核对支付记录和原订单状态。若已扣款或状态不明，先别再付，请告诉我显示的状态。"
                     "仅在确认未扣款且原订单仍待支付时，才可在原订单页查看是否有其他支付方式。不要发付款码。")
    if previous == "支付状态确认":
        if re.fullmatch(r"(?:我|钱|已经?|显示|银行卡?|微信|支付宝|刚刚?|重复|好像|,){0,5}"
                        r"(?:扣(?:款|钱|费|了)(?:了?[两二2]次)?|(?:支付|付了?款|付)(?:成功|过)?|状态不明|"
                        r"(?:不确定|不清楚|不知道)(?:有没有扣款|扣没扣款)?|看不到扣款)了?"
                        r"(?:[,。]?(?:但|可是|订单|网站|页面|还是|仍然?|却|显示|还){0,6}"
                        r"(?:待支付|待付款|未支付|未付款|没到账|没生效|未生效))?", short):
            return Reply("到账核实", "请勿再次支付。我会请工作人员核对订单状态，只需补充购买网站、订单号和付款时间，"
                         "不要发送完整支付凭证。", handoff=True)
        if re.fullmatch(r"(?:我|确认|还|银行|显示){0,4}(?:没(?:有)?|未)扣[款钱]?", short):
            return Reply("未扣款", "请再看原订单是否仍为待支付。若订单已关闭或状态不一致，先不要支付。"
                         "只有确认未扣款且订单仍待支付时，才使用原网站订单页提供的支付方式。")
        if answer.handoff or answer.topic in {"付款未生效", "支付失败"} or re.fullmatch(
            r"(?:(?:没扣款|未扣款),?但?)?(?:付款码|二维码|支付码)(?:还是|又|也)?(?:失效|过期|无效|扫不出)了?"
            r"|没(?:有)?(?:付|付了?款|支付)成功", short
        ):
            return Reply("支付核实", "先不用再试其他支付方式。请只提供下单网站和订单状态，工作人员会核对支付失败的原因。"
                         "请遮挡付款码和账户信息。", handoff=True)
    if previous == "明细范围" and re.search(r"(?:天|周期)(?:是)?从哪(?:一)?天算|(?:重置|周期).{0,5}(?:哪天|怎么算)", short):
        return Reply("流量与周期", "请先看套餐的生效日期和下次重置日。若页面写明按生效日每 30 天重置，"
                     "就从生效日按周期计算，不能仅按自然月推算。实际日期以该套餐页面为准。")
    if previous == "明细范围" and re.fullmatch(
        r"(?:我|请|想|要|麻烦|帮我|查|查一下|看|核对|查看|需要){0,6}(?:上个?月|(?:1[0-2]|0?[1-9])月)(?:的|份|用量|流量|明细){0,4}"
        r"|(?:没有|没法|无法|不能|找不到)(?:切换|选择|切换到)?(?:月份|日期|上个月)(?:的?选项)?", short
    ):
        return Reply("权益核实", "我会请工作人员核对您需要的历史用量。请只补充还没说过的购买网站和月份，"
                     "不用再发账号或付款凭证。", handoff=True)
    if previous in {"明细范围", "过期对象确认"} and re.fullmatch(
        r"(?:我|套餐|网站|会员|订单|原网站|页面|上|显示|还是){0,5}(?:没有日期选项|查不到|已?过期了?|已?到期了?|没生效|时间不对)", short
    ):
        return Reply("权益核实", "我会请工作人员核对网站记录。请只补充购买网站及需要核实的日期，已提供过的资料不用重发。", handoff=True)
    if previous == "过期对象确认":
        if re.fullmatch(r"(?:我说的|是|那个|这个){0,3}(?:登录|下载|重置)?链接(?:过期了?)?", short):
            return Reply("链接确认", "请回到原网站从对应页面重新获取链接。重置密码时只用最新邮件中的链接，"
                         "不要把链接或验证码发到聊天里。")
        if re.fullmatch(r"(?:电脑|手机|客户端)(?:端|上)?(?:错误|报错)(?:什么情况|怎么办)?", short):
            return Reply("客户端澄清", "请问报错出现在打开客户端、更新订阅还是连接时？请只说明提示文字，不要发订阅地址。")
    if previous in {"网络信息补充", "商店报错确认", "过期对象确认", "导入状态核对", "账号确认", "登录状态核对", "验证码来源"} and re.fullmatch(
        r"(?:我的?|已经?|扣款了?|付款了?|支付成功|网站|页面|显示|但|,){0,6}"
        r"(?:订单|会员|套餐)还?(?:未|没(?:有)?)(?:生效|开通|到账|更新)", short
    ):
        return Reply("到账核实", "先不要重复付款。工作人员会核实原订单和套餐状态。请只补充购买网站与订单号，"
                     "无需发送完整支付凭证。", handoff=True)
    if previous == "网络信息补充" and re.fullmatch(r"(?:你们?|这个)?能解决吗", short):
        return Reply("延迟读数", "可以继续排查。请在客户端里点一次延迟测试，看看节点旁显示的是数字还是超时。"
                     "如果已经测过，直接说结果即可。")
    if previous in {"延迟读数", "网络对照结果", "网络信息补充"} and re.fullmatch(r"节点(?:全部|全|都){1,2}是延迟", short):
        return Reply("延迟读数", "有毫秒数表示测速有响应，先选数值较低的节点连接。如果没有数字、全部超时，"
                     "或有数字却连不上，请只说连接提示，也可发打码后的节点列表截图。")
    return None
