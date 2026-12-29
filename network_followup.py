"""Clarify network symptoms and escalate failed tests without repeating a checklist."""

import re

from support import NETWORK_TOPICS, SPEED_REPLY, Reply


_NETWORK = NETWORK_TOPICS | {"应用访问", "应用对比", "网络变化", "线路范围", "线路列表", "网页访问排查", "热点导入"}
_SCOPE = Reply("线路范围", "请问是所有节点都异常，还是只有部分线路断线或很慢？"
               "请只补充还没说过的异常时段和节点名称，方便核对。请勿发送订阅链接。")
_REVIEW = Reply("网络复查", "先不用重复测试。工作人员会结合前面的情况核实线路。"
                "如有新的报错，请发打码截图，遮挡账号、订阅地址和二维码。", handoff=True)
_FAILED_TEST = re.compile(
    r"(?:连(?:接)?上了?|切换到|换到|用上|换了)(?:手机|个人)?热点"
    r"|(?:^|[,。!]|我|已经|改)用(?:手机|个人)?热点"
    r"|(?:切换|换|试)(?:了|过|成|到)?(?:另一个|其他|其它|别的|[a-z\u4e00-\u9fff]{1,6}的?)?(?:节点|线路)"
)
_STILL_FAILS = re.compile(
    r"(?:后|以后|了|,){0,3}(?:也|还是|依然|仍然|仍|都)(?:是)?"
    r"(?:这样|一样|不行|没用|没网|用不了|连接?不上|超时|打不开)[了的啊呀呢哦。!,]*(?:怎么办[?。!]*)?$"
)
_REGION_FAILURE = re.compile(
    r"(?:美区|港区|日区|欧区|美国|香港|日本|新加坡|台湾)(?:的|节点|线路){0,3}"
    r"(?:全都|全|全部|都|一直)(?:用不了|超时|不行|连接?不上|断线|没网)"
)
# A tutorial or an import question alone does not establish a connection fault.
_TROUBLESHOOTING = {
    "连接故障", "网络中断", "用不了", "速度与选线", "卡", "网络信息补充", "网络变化",
    "网络切换", "网络对照结果", "单一网络排查", "排查结果确认", "人工网络排查",
    "线路范围", "部分线路异常", "已连接无法访问", "设备对比", "网页访问排查",
}
_NO_IMPROVEMENT = re.compile(
    r"(?:现在|目前|我这边|节点|网络|网速|线路|客户端|,){0,3}"
    r"(?:还是|依旧|仍然|仍旧|依然|一样)(?:网络|网速|节点|线路)?(?:无法使用|无法连接|没法用|没法使用|"
    r"(?:很|好|太|非常|特别)?(?:卡顿?|慢|差)(?:[得的]?(?:不行|要命|厉害))?)(?:了|现在)?"
    r"|(?:不管|无论)?怎么(?:弄|试|操作|换节点)(?:都|也)(?:没有?用|不行|没效果)"
    r"(?:.{0,16}(?:不稳定|经常这样|总是这样|还是很卡|一直掉线)了?)?"
    r"|(?:网络?|网速|线路)?都(?:很|太|非常|特别)(?:差|慢|卡)(?:网络?)?"
)
_BOTH_MODES = re.compile(
    r"(?:无论|不管)?是?(?:全局(?:模式)?(?:和|还是|跟|、|与|或)规则|规则(?:模式)?(?:和|还是|跟|、|与|或)全局)"
    r"(?:模式)?[,。]?(?:网络?|网速|速度)?(?:全都|都|一样)(?:试过了?[,。]?(?:也|还是|仍然|都))?"
    r"(?:很|太|非常|特别)?"
    r"(?:差|慢|卡顿?|不稳定|超时|连接?不上|用不了|不行)(?:网络?|了)?"
)
_BOTH_DEVICES = re.compile(
    r"(?:现在|我这边|我的?|不管是|无论是)?(?:电脑(?:和|还是|跟|、|,)?手机|手机(?:和|还是|跟|、|,)?电脑)"
    r"(?:现在|也|全|两边)?都(?:连接?不上|无法连接|用不了|无法使用|超时)了?"
)
_OTHER_LINES = r"(?:那|如果|我){0,3}(?:用|选|选择|换成?)(?:其[他它]|别的)(?:的|地区|节点|线路){0,3}(?:可以吗|行吗)?"
_LINE_CAUSE = r"(?:是|是不是|会不会是)?(?:节点|线路)(?:不行|有问题|的问题)(?:吧|吗|嘛|么)"


def _test_result(text, previous):
    """Distinguish a reported comparison from a question about how to run one."""
    result = re.sub(r"[,。]?怎么办[?]?$", "", text.strip("。!,啊呀呢哦"))
    if not re.search(r"如果|要是|假如|还没|没(?:有)?试|恢复|正常了|能用了|好了|已解决|不再卡|不卡|[?]", result):
        if re.fullmatch(
            r"(?:我|已经|这些|节点|线路){0,3}(?:都|全|全部)试(?:过了?|了)[,。]?"
            r"(?:所有|全部)?(?:节点|线路)(?:还是|依然|仍然)?都(?:很|好|太)?(?:卡顿?|慢)"
            r"(?:[,。]?(?:最近|这个月|这周|这几天|之前|以前|原来).{0,36})?", result
        ):
            return _REVIEW
        if (previous == "人工待客户端截图" and re.search(r"(?:什么|所有网页|所有网站)都打不开", result)
                and re.search(r"(?:剩余)?流量(?:也|还|很|是|仍然){0,3}(?:充足|够用|足够)", result)):
            return Reply("网络复查", "您提到流量充足但网页仍打不开，先不用重复续费。"
                         "工作人员会结合之前的排查继续核实。如已发过客户端截图，无需重发。", handoff=True)
    if _BOTH_MODES.fullmatch(result):
        return Reply("网络复查", "两种模式下都异常，先不用来回切换了。工作人员会结合上文核实线路。"
                     "如还没提供，请补充异常时段、运营商和节点名称。不要发送订阅链接。", handoff=True)
    if previous not in _TROUBLESHOOTING:
        return None
    if re.fullmatch(r"(?:换|用)(?:哪个|什么|啥)(?:节点|线路|的)?(?:也|都)(?:很|好|太)?(?:卡顿?|慢)", result):
        return _REVIEW
    if _NO_IMPROVEMENT.fullmatch(result) and not re.search(
        r"如果|要是|没试|还没|没有试|好了|恢复|能用了|可以了|正常了|已解决|[?]", result
    ):
        return _REVIEW
    if _BOTH_DEVICES.fullmatch(result):
        return Reply("排查结果确认", "电脑和手机都无法连接。两台设备用的是同一个 Wi-Fi，"
                     "还是手机用移动数据也无法连接？如果已经比较过，直接告诉我结果即可。")
    if previous in {"排查结果确认", "网络对照结果"} and re.fullmatch(
        r"(?:手机)?(?:用|换成|切到)?(?:移动数据|手机流量|流量|[45]g)(?:试过|试了)?"
        r"(?:也|还是|一样)(?:不行|连接?不上|无法连接|超时|用不了)了?", result
    ):
        return _REVIEW
    if previous == "排查结果确认" and re.fullmatch(
        r"(?:我|我们|两台设备)?(?:都|是|在|用的?|连的?){0,4}同一个(?:网络|wi-?fi|无线网)", result
    ):
        return Reply("网络对照结果", "两台设备使用同一网络。方便的话，请用手机移动数据测试同一个节点。"
                     "如果无法换网，请告诉我断开客户端后普通网页能否打开。已试过的步骤不用重复。")
    if re.fullmatch(r"(?:我|已经|刚才){0,2}(?:(?:全局|规则)(?:模式)?(?:也|已经|都)?试(?:过了?|了)"
                    r"|也?试(?:过了?|了)(?:全局|规则)(?:模式)?了?)", result):
        return Reply("排查结果确认", "不用再次切换模式。刚才试过后，是仍然卡顿、连接失败，还是已经恢复正常？")
    return None


def _line_question(short, previous):
    """A question about choosing a node need not indicate a connection failure."""
    if previous == "速度与选线" and re.fullmatch(_OTHER_LINES, short):
        return Reply("线路列表", "如果列表中有其他地区的节点，也可以试用。速度取决于当前网络和时段。"
                     "如果是为了访问某个应用，还需看该应用支持哪些地区。")
    if not re.search(r"节点|线路", short):
        return None
    if re.fullmatch(r"(?:所有|全部)的?(?:节点|线路)(?:都|全部)?显示(?:为|的|是)?[.。:]*", short):
        return Reply("网络信息补充", "节点后面具体显示什么？是超时、延迟数字、空白，还是其他提示？"
                     "只需告诉我提示文字，不要发送订阅链接。")
    if re.fullmatch(
        r"(?:现在|为什么|怎么|我|每次){0,3}(?:选择?|切换|换)(?:节点|线路)"
        r"(?:怎么|为什么|还|都|就|需要|要|提示|让我){0,5}扫(?:码|二维码)(?:吗|了)?", short
    ):
        return Reply("导入状态核对", "请问是在添加订阅时提示扫码，还是已经看到节点列表，选择节点时才提示扫码？"
                     "请只说明客户端名称和提示文字，不要发送二维码或订阅链接。")
    if (re.search(r"导出[\u4e00-\u9fff]{0,6}(?:节点|线路)|(?:节点|线路).{0,8}导出", short)
            and re.search(r"哪里|在哪|怎么|如何|可以|能否|支持|能不能", short)
            and not re.search(r"导入|超时|连接?不上|失败|打不开|不行|用不了", short)):
        return Reply("线路列表", "是否支持导出指定地区的节点，需要核对您使用的网站和客户端。"
                     "请告诉我购买网站名称、客户端名称和当前页面名称，不要发订阅链接或配置文件。")
    # Both questions may arrive together. Match the same bounded follow-up
    # after the full question when the debounce removed the message boundary.
    if re.fullmatch(
        r"(?:请问|那|用|选|选择|换成?|是不是){0,3}(?:日本|美国|香港|新加坡|台湾|韩国|欧洲|日区|美区|港区)"
        r"的?(?:节点|线路)(?:会|更|比较|是不是|能){0,3}(?:快|好|稳定)(?:一些|一点|点)?(?:是吧|吗|吧|对吗)?"
        r"(?:[?,。!]?我以为只有.{1,6}(?:节点|线路)(?:可以|能用|可用))?"
        rf"(?:[呢?,。!]*{_OTHER_LINES})?", short
    ):
        return Reply("速度与选线", "如果客户端的节点列表中有其他地区，也可以选来试试。"
                     "哪个地区更快取决于您的网络和使用时段，可以选两条线路打开同一页面对比。")
    if re.fullmatch(_LINE_CAUSE, short):
        return Reply("线路范围", "暂时不能确定是节点问题。是只有这条线路异常，还是换了其他节点也一样？"
                     "请告诉我具体是连接失败，还是连上后速度慢。")
    if re.fullmatch(
        rf"(?:{_LINE_CAUSE}[?,。!]*)?"
        r"(?:是|是不是|因为){0,2}(?:节点|线路)(?:太|比较)?便宜(?:所以|导致|才|就|,){0,3}"
        r"(?:网速|速度)?(?:很|太|比较|这么)?慢(?:吗|嘛|么|吧)", short
    ):
        return Reply("速度与选线", "仅凭价格无法判断网速慢的原因。请告诉我哪些节点、什么时段较慢，"
                     "以及同一网络下其他节点是否也慢，先不用更换套餐。")
    return None


def network_followup(text, previous, answer):
    """Return a narrower reply for compacted text, leaving unrelated decisions intact."""
    if answer.silent or answer.handoff or re.search(
        r"人工|退款|退费|支付|付款|扣款|订单|发票|验证码|密码|账号|appleid|appstore", text
    ):
        return None
    network = previous in _NETWORK
    short = text.strip("。!?,啊呀呢哦")
    if re.fullmatch(
        r"(?:那|应该|需要|是|要|我|请问){0,4}选(?:后面|显示的)?(?:数字|数值|延迟)(?:高|低|大|小)(?:的)?"
        r"(?:还是(?:选)?(?:数字|数值|延迟)?(?:高|低|大|小)的?)?(?:节点|线路)(?:吗|嘛|么)?"
        r"|(?:节点|线路)(?:后面|显示)?的?(?:数字|延迟|数值)(?:是)?(?:越大越好|越小越好|选大的还是小的|选小的还是大的)(?:吗|嘛|么)?",
        short,
    ):
        return Reply("延迟读数", "如果数字后面是 ms，表示延迟，优先试数值较小且稳定的节点。"
                     "节点名称里的编号不代表速度。已经能正常使用就不用换。")
    result = _test_result(text, previous) or _line_question(short, previous)
    if result:
        return result
    if previous == "速度与选线" and re.fullmatch(
        r"(?:反正|就是|现在|页面|网页|界面|都){0,4}加载(?:不出来|很慢|好慢|太慢)(?:了|。.{0,10}[好很太]慢)?", short
    ):
        return Reply("网页访问排查", "是只有某个页面加载慢，还是所有网页都慢？"
                     "如果已经换过节点还一样，请只补充受影响的应用和网络类型。")
    if previous in {"速度与选线", "卡"} and re.fullmatch(r"(?:怎么|为什么)?(?:这么|那么|特别|非常)(?:卡|慢)", short):
        return _SCOPE
    if re.fullmatch(r"(?:现在|今天|最近)?(?:网络?|网速)好卡了?,?(?:中国)?(?:电信|联通|移动|广电)(?:的|宽带|网络)?", short):
        return SPEED_REPLY
    if answer.topic in {"未匹配", "卡"} and re.fullmatch(r"(?:现在|今天|最近)?(?:网络?|网速)好卡了?", short):
        return SPEED_REPLY
    if previous == "人工指导系统代理" and re.fullmatch(
        r"(?:这个|那|是|要|我|请问){0,3}(?:在哪[里儿]?点|点哪里|在哪[里儿]?|怎么开|在哪[里儿]?开)", short
    ):
        return Reply("代理设置", "请看电脑客户端里的「系统代理」开关，通常在该选项旁边。"
                     "如果找不到，请只发客户端名称和打码后的界面截图，遮挡账号、订阅地址和二维码。")
    if previous == "网络对照结果" and short in {"怎么解决", "怎么弄", "怎么办", "那怎么办", "然后呢"}:
        return Reply("线路范围", "换到热点后能正常打开网页吗？如果热点正常，请先用热点，"
                     "并说明原来的网络类型。如果两边都不行，请告诉我客户端显示的报错，不用重复测试。")

    # A complaint about the experience is not an enquiry about a trial plan.
    if re.fullmatch(r"(?:严重|太|很|非常|特别|已经|真的){0,4}影响(?:了|我的|正常){0,3}使用体验", short):
        return _SCOPE if network else Reply("问题澄清", "您遇到的具体问题是什么？请告诉我卡在哪一步，以及看到的提示。")

    if network and previous != "单一网络排查" and re.fullmatch(
        r"(?:(?:你好|您好|请问)[,。]*){0,2}(?:要|我|那)?(?:怎么|如何|怎样)(?:用|换|切换到)?(?:手机)?流量(?:重新)?导入(?:订阅|配置)?",
        short,
    ):
        return Reply("热点导入", "手机上请先确认已开启移动数据，断开 Wi-Fi 后按教程导入订阅。"
                     "电脑上可连接手机的个人热点，再按电脑教程导入。会消耗手机流量，请勿发送订阅链接或二维码。")

    # Require affirmative evidence of a test and a negative result. A proposed
    # test, availability question or success should not initiate a handoff.
    if not re.search(r"如果|要是|假如|没试|没有?换|还没|没连上|要不要|能不能|是不是|是否|会不会|不想|未尝试", text):
        test = _FAILED_TEST.search(text)
        if test and _STILL_FAILS.fullmatch(text[test.end():]):
            if network or "热点" in test.group() or re.search(r"超时|用不了|连不上", text):
                return _REVIEW
        if network and _REGION_FAILURE.search(short) and not re.search(r"[?]|吗|好了|恢复|能用了", text):
            return _REVIEW

    if network and re.fullmatch(r"(?:这|那|又)?(?:是什么原因|什么原因|什么情况|为什么|怎么回事)", short):
        return Reply("线路范围", "目前还无法确定原因。若只有部分节点异常，需要核对线路。"
                     "若所有节点都异常，请告诉我断开客户端后普通网页能否打开，方便区分客户端和当前网络的问题。")
    if re.fullmatch(r"(?:要么|经常|总是|一直)?(?:断线|掉线)(?:要么|又|或者|还)(?:特别|非常|很|太)?慢(?:得|的)?(?:要死|厉害|很)?", short):
        return _SCOPE
    if re.search(r"(?:chatgpt|gpt|claude|gemini).{0,14}(?:正在|一直|反复|总是)重新连接", text):
        return Reply("应用访问", "请先确认其他网页能否正常打开。如果只有这个应用反复重连，请告诉我是在浏览器还是客户端出现的，"
                     "以及是否有报错。请勿发送登录信息。")

    if (re.search(r"(?:节点|线路).{0,8}(?:没有?网速|速度为?0|没有?速度)", text)
            and re.search(r"重新导入(?:了|过|完成|成功)", text)
            and not re.search(r"还没|没有?重新|没有?导入|导入失败|导入不了|无法导入|如果|还未|未重新|要是", text)):
        return Reply("导入后连接", "已重新导入，不用再导入一次。请确认客户端是否显示已连接，节点是测速超时，"
                     "还是连接后网页打不开？如有报错，请发打码截图，遮挡订阅地址和二维码。")
    if (re.search(r"(?:好多|很多|多个|所有|全部|各种)(?:个|的)?(?:网页|网站).{0,4}(?:打不开|无法访问|进不去)"
                  r"|(?:打不开|无法访问|进不去)任何(?:网页|网站)|网页用哪个(?:节点|线路)?都打不开", text)
            and re.search(r"浏览器|上网|联网|连接|客户端|mac(?:os)?|windows|电脑", text)
            and not re.search(r"官网|原网站|注册网站|购买网站|教程|域名|下载链接", text)):
        return Reply("网页访问排查", "请先断开客户端，用浏览器打开普通网页。若能打开，再连接客户端，"
                     "检查是否显示已连接，并按设备教程核对连接模式。请告诉我断开和连接时的测试结果，以及浏览器报错。")
    return None
