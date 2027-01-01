"""Clarify network symptoms and escalate failed tests without repeating a checklist."""

import re

from support import NETWORK_TOPICS, SPEED_REPLY, Reply, network_resolved


_NETWORK = NETWORK_TOPICS | {"应用访问", "应用对比", "网络变化", "线路范围", "线路列表", "网页访问排查", "热点导入"}
_SCOPE = Reply("线路范围", "请问是所有节点都异常，还是只有部分线路断线或很慢？"
               "请只补充还没说过的异常时段和节点名称，方便核对。请勿发送订阅链接。")
_REVIEW = Reply("网络复查", "先不用重复测试。工作人员会结合前面的情况核实线路。"
                "如有新的报错，请发打码截图，遮挡账号、订阅地址和二维码。", handoff=True)
_IMPORT_REVIEW = Reply("导入复查", "先不用再换网络或重复导入。工作人员会核实订阅导入时的报错。"
                       "如果有新的提示，请只补充客户端名称和错误文字，不要发送订阅链接或二维码。", handoff=True)
UPDATE_CHECK = Reply("导入状态核对", "请看客户端更新订阅时的具体错误，是提示超时、订阅无效，还是点击后没反应？"
                      "只需补充客户端名称和错误文字，请勿发送订阅地址或二维码。")
_UPDATE_TIMEOUT = Reply("热点导入", "订阅更新超时或失败时，请先确认普通网页能打开，再切换到手机流量或热点更新一次。"
                        "已试过的话，只需说明两种网络下的结果，不要发送订阅地址或二维码。")
_NODE_TIMEOUT = Reply("网络对照结果", "Timeout 表示连接超时。同一节点在 Wi-Fi 和手机热点下都超时，"
                      "还是只有一个网络超时？如果已经对比过，直接说结果即可。")
_TIMEOUT_STAGE = Reply("超时位置", "Timeout 表示请求超时。请问是打开应用或网页时看到的，"
                       "还是在客户端更新订阅或测速时看到的？")
NETWORK_CLARIFICATIONS = (UPDATE_CHECK, _UPDATE_TIMEOUT, _NODE_TIMEOUT, _TIMEOUT_STAGE)
_REINSTALLED = re.compile(
    r"(?:卸载后?)?(?:重装|重新安装)了?(?:最新(?:的)?版本?|客户端|软件|app|clash|小火箭|shadowrocket)?(?:以?后)?[,。]?"
    r"(?:还是|仍然|依然|也|依旧)(?:不行|没用|不能用|用不了|卡死|连接?不上|报错|导入失败)"
)
_HOTSPOT_IMPORT = re.compile(
    r"(?:我|现在|已(?:经)?|刚刚?){0,3}(?:换|切换|切|连|连接|改用|用)(?:了|成|到|上)?(?:手机|个人)?热点"
    r"(?:后|以后|了)?[,。]?(?:重新|再次)?(?:导入|更新)(?:订阅|配置)"
    r"(?:也|还是|仍然|仍|依旧|依然)(?:报错|出错|失败|超时|不行|没用|提示错误)了?"
)
_IMPORT_STEPS = {"导入失败", "导入状态核对", "热点导入", "导入保存", "更新订阅", "订阅操作"}
_UPDATE_FAILED = (
    r"(?:(?:更新)?订阅(?:也|都|还是|一直)?(?:更新不了|无法更新|不能更新|更新失败)"
    r"|(?:也|都|还是|一直)?(?:更新不了|无法更新|不能更新)订阅|更新订阅失败)"
)
_TWO_DEVICES = r"(?:手机(?:和|跟|、|,)?电脑|电脑(?:和|跟|、|,)?手机|两台设备|两个设备)"
_TIMEOUT = re.compile(r"(?:显示|提示|报错)?(节点|测速|连接|订阅更新|更新订阅)?(?:显示|提示|报错)?(?:timeout|超时)了?")
_WIFI = r"(?:wi[-‐]?fi|无线网)"
_MOBILE = r"(?:移动数据|(?:手机)?(?:流量|热点)|[45]g)"
_NETWORK_PAIR = rf"(?:{_WIFI}(?:和|跟|、|,|/)?{_MOBILE}|{_MOBILE}(?:和|跟|、|,|/)?{_WIFI})"
_SECOND_TEST = (
    rf"(?:(?:我|换了|试了|试过){{0,2}}(?:两边|两种网络|两个网络|{_NETWORK_PAIR})(?:都|全都)|"
    rf"(?:切换到?|换了?|换成|切到|用)?{_MOBILE}(?:了|试过|试了)?[,。]?(?:也|还是|仍然|一样))"
)
_SLOW_APPS = re.compile(
    r"(?:(?:卡[得的]很|很卡|很慢)[,。]?)?(?:(?:油管|youtube|推特|twitter|x|抖音|tiktok|微信|网页|视频)"
    r"也(?:很|好)?(?:卡|慢)[,。]?){2,4}"
    r"|(?:(?:普通)?网页|其[他它]应用|所有应用|所有软件)?(?:也|都)(?:很|好)?(?:卡|慢)"
)
_REGION_TEST = re.compile(
    r"(?:我|这|这个|现在|已经|刚才){0,3}(?:换|切换|用|试)(?:了|成|到|过)?"
    r"(?:德国|英国|法国|日本|美国|香港|新加坡|台湾|日区|美区|港区|欧区)的?(?:节点|线路|全局|规则)(?:模式)?"
)
_FAILED_TEST = re.compile(
    r"(?:连(?:接)?上了?|切换到|换到|用上|换了)(?:手机|个人)?热点"
    r"|(?:^|[,。!]|我|已经|改)用(?:手机|个人)?热点"
    r"|(?:切换|换|试)(?:了|过|成|到)?(?:另一个|其他|其它|别的|[a-z\u4e00-\u9fff]{1,6}的?)?(?:节点|线路)"
)
_STILL_FAILS = re.compile(
    r"(?:后|以后|了|,){0,3}(?:也|还是|依然|仍然|仍|都)(?:是)?"
    r"(?:这样|一样|不行|没用|没网|用不了|连接?不上|超时|timeout|打不开)[了的啊呀呢哦。!,]*(?:怎么办[?。!]*)?$"
)
_REGION_FAILURE = re.compile(
    r"(?:美区|港区|日区|欧区|美国|香港|日本|新加坡|台湾)(?:的|节点|线路){0,3}"
    r"(?:全都|全|全部|都|一直)(?:用不了|超时|不行|连接?不上|断线|没网)"
)
# A tutorial or an import question alone does not establish a connection fault.
_TROUBLESHOOTING = {
    "连接故障", "网络中断", "用不了", "速度与选线", "卡", "网络信息补充", "网络变化",
    "网络切换", "网络对照结果", "单一网络排查", "排查结果确认", "人工网络排查",
    "线路范围", "部分线路异常", "已连接无法访问", "设备对比", "网页访问排查", "连接加载", "超时位置",
}
_NO_IMPROVEMENT = re.compile(
    r"(?:现在|目前|我这边|节点|网络|网速|线路|客户端|,){0,3}"
    r"(?:还是|依旧|仍然|仍旧|依然|一样)(?:网络|网速|节点|线路)?(?:无法使用|无法连接|连接?不上|没法用|没法使用|"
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
_DOMESTIC_APPS = re.compile(
    r"(?:我|这样|现在|每次){0,3}(?:(?:连接上?|连上)了?(?:节点|代理|vpn|客户端)?|(?:开启|打开)了?(?:代理|vpn|客户端|全局模式))"
    r"(?:之?后|以后)[,。]?(?:我的?)?(?:国内|中国)的?(?:软件|应用|app)"
    r"(?:都|就|经常|一直|总是|老是|反复){0,2}(?:断网|掉线|断线|没网|无法联网|连接?不上)了?(?:怎么办|怎么回事)?"
)
_OTHER_LINES = r"(?:那|如果|我){0,3}(?:用|选|选择|换成?)(?:其[他它]|别的)(?:的|地区|节点|线路){0,3}(?:可以吗|行吗)?"
_LINE_CAUSE = r"(?:是|是不是|会不会是)?(?:节点|线路)(?:不行|有问题|的问题)(?:吧|吗|嘛|么)"
_GLOBAL_REPORT = (
    r"节点(?:用|开)?全局(?:模式)?(?:访问)?(?:全部|都|全都)显示(?:异常|超时|错误|失败|error|timeout|failed)"
    r"[,。]?(?:能|可以|能否)优化(?:一下|下)?节点吗?[?。!]*"
)
_ON_PHONE = r"(?:我|是|在){0,3}手机(?:上|端)(?:使用|用|连接)的时候"
_PAGE_CHECK = Reply("网页访问排查", "请先断开客户端，用浏览器打开普通网页。若能打开，再连接客户端，"
                    "检查是否显示已连接，并按设备教程核对连接模式。请告诉我断开和连接时的测试结果，以及浏览器报错。")
_SLOW_PAGE = re.compile(
    r"(?:现在|还是|依然|仍然|依旧|网速|网络){0,3}(?:很|太|好|特别|非常)?(?:卡顿?|慢)了?[,。]?"
    r"(?:\d{1,4}(?:ms?|毫秒))?(?:但(?:是)?|却|也|就)?(?:打不开网页|网页打不开)了?"
)
_CELLULAR_FAILURE = re.compile(
    r"(?:wi[-‐]?fi|无线网).{0,18}(?<!不)(?:正常|顺畅|流畅|丝滑|没问题|能用|很快)"
    r".{0,14}(?:蜂窝(?:网络|数据|流量)|移动数据|手机流量|[45]g).{0,16}"
    r"(?:进不去|用不了|连接?不上|无法连接|打不开|超时|很慢|很卡|就是卡)"
)
_ZERO_RATE = r"上(?:行和?)?下行?(?:速度|网速)(?:都|一直)?(?:是|为)?0(?:kb/s|b/s)?了?"
_DUAL_SIM = re.compile(
    r"(?:[\u4e00-\u9fff]{2,4},?)?(?:中国)?(?:移动|联通|电信|广电)(?:和|跟|,|、)?"
    r"(?:中国)?(?:移动|联通|电信|广电)(?:两|2)张(?:电话|手机|sim)?卡"
)


def _update_or_timeout(result, previous):
    """A timeout during a subscription update needs a different next step from a failed node test."""
    timeout = _TIMEOUT.fullmatch(result)
    if timeout and not timeout[1] and previous in {"用不了", "应用访问", "应用对比", "超时位置"}:
        return _TIMEOUT_STAGE
    if previous == "超时位置":
        stage = re.fullmatch(r"(?:是|在|客户端){0,3}(更新订阅|订阅更新|(?:节点)?测速|(?:打开)?(?:网页|应用|app))"
                             r"(?:时|的时候|提示|超时|timeout|的){0,4}", result)
        if stage:
            if "订阅" in stage[1]:
                return _UPDATE_TIMEOUT
            if "测速" in stage[1]:
                return _NODE_TIMEOUT
            return Reply("网页访问排查", "请用同一台设备打开其他常用网页。只有这个应用或页面超时，"
                         "还是其他网页也打不开？已经测试过的话，直接说结果即可。")
    known_issue = previous in _IMPORT_STEPS or previous in _TROUBLESHOOTING
    if known_issue and re.fullmatch(_SECOND_TEST + r"(?:显示|提示|是)?(?:timeout|超时)了?", result):
        return _IMPORT_REVIEW if previous in _IMPORT_STEPS else _REVIEW
    if previous in _IMPORT_STEPS and re.fullmatch(
        _SECOND_TEST + r"(?:(?:订阅)?(?:更新失败|无法更新|更新不了|不能更新|导入失败)|(?:提示|显示)?订阅无效)了?", result
    ):
        return _IMPORT_REVIEW
    if previous in {"网络对照结果", "热点导入", "排查结果确认"} and re.fullmatch(
        r"(?:(?:两边|两种网络|两个网络|这两个)?(?:都|全都|全部都?)是?"
        rf"|(?:手机)?(?:用|换成|切到|切换到?)?{_MOBILE}(?:试过|试了)?(?:也|还是|一样))"
        r"(?:超时|timeout|失败|不行|连接?不上|无法连接|用不了|无法更新|更新不了)了?", result
    ):
        return _IMPORT_REVIEW if previous == "热点导入" else _REVIEW
    if previous == "导入状态核对":
        if re.fullmatch(r"(?:重新导入|按教程导入)(?:了|后)?[,。]?(?:还是|仍然|依旧)(?:显示|提示)?订阅(?:无效|失效)", result):
            return _IMPORT_REVIEW
        if re.fullmatch(r"(?:显示|提示|报错)?(?:更新失败|更新不了|无法更新)", result):
            return _UPDATE_TIMEOUT
        if re.fullmatch(r"(?:显示|提示|报错)?订阅(?:地址|链接)?(?:无效|失效)", result):
            return Reply("导入状态核对", "请核对购买网站的套餐是否有效。若有效，请从该站教程重新导入最新订阅，"
                         "不要继续用旧地址。若已重新导入仍提示无效，请直接说明，不要发送订阅链接或二维码。")
        if re.fullmatch(r"(?:点击?|按)(?:了|下)?(?:更新|更新订阅|刷新)?(?:也|后)?没(?:有)?反应", result):
            return Reply("导入状态核对", "请打开客户端的订阅列表，看看「最后更新」的时间是否变化。"
                         "如果时间没变，请告诉我客户端名称和版本，不要发送订阅地址。")
    if previous == "网络信息补充" and re.fullmatch(
        r"(?:一直|总是|就|卡在|显示|提示){0,3}(?:正在连接中?|连接中|连接失败|无法连接到服务器|转圈|没(?:有)?(?:报错|提示))", result
    ):
        return Reply("连接加载", "请看节点旁的延迟测试结果。如果有数字，换一个有延迟数值的节点试一次。"
                     "若已试过多个节点仍连接失败，直接告诉我结果即可，不用重复测试。")
    if previous in _IMPORT_STEPS and re.fullmatch(
        r"(?:windows|win(?:10|11)|mac(?:os)?|电脑|手机|安卓|ios|iphone)(?:上|端)?也(?:不行|失败|用不了)", result
    ):
        return Reply("设备对比", "这台设备也是在更新订阅时失败，还是订阅已更新、节点连不上？"
                     "如果多台设备的报错相同，只需说明一次。请勿发送订阅地址或二维码。")
    # “订阅都更新不了” alone does not say how many devices were tried.
    if (known_issue or result.endswith("更新不了")) and re.fullmatch(_UPDATE_FAILED, result):
        return UPDATE_CHECK
    if not known_issue:
        return None
    if re.fullmatch(_TWO_DEVICES + r"(?:上|端)?(?:的|都)?" + _UPDATE_FAILED, result) or (
        previous in _IMPORT_STEPS and re.fullmatch(_TWO_DEVICES + r"都(?:无法更新|更新不了|更新失败)", result)
    ):
        return Reply("导入复查", "多台设备都无法更新订阅，先不用重装。工作人员会核实订阅状态。"
                     "请只补充尚未提供的客户端名称和报错文字，请勿发送订阅地址或二维码。", handoff=True)
    if not timeout:
        return None
    if previous == "单一网络排查":
        return Reply("网络信息补充", "当前只有一种网络，先不用换网。请告诉我是更新订阅时超时，"
                     "还是订阅已更新、节点测速超时？不要发送订阅链接。")
    if timeout[1] in {"更新订阅", "订阅更新"} or (not timeout[1] and previous in _IMPORT_STEPS):
        return _UPDATE_TIMEOUT
    return _NODE_TIMEOUT


def _test_result(text, previous):
    """Distinguish a reported comparison from a question about how to run one."""
    result = re.sub(r"[,。]?怎么办[?]?$", "", text.strip("。!,啊呀呢哦"))
    check = _update_or_timeout(result, previous)
    if check:
        return check
    staff_result = re.fullmatch(
        r"(?:但是?|可是|不过)[,。]?(?:节点|线路)?(?:还是|仍然|依然)?(?:全都|都)(?:连接?不上|无法连接|超时)了?"
        r"([,。](?:现在|刚刚|后来)(?:能用了|正常了|好了|恢复了)(?:,?谢谢)?)?", result
    )
    if staff_result and previous in {"人工网络排查", "人工指导系统代理", "人工已指导", "人工跟进"}:
        if staff_result.group(1):
            return Reply("确认或致谢", None, silent=True)
        if previous in {"人工网络排查", "人工指导系统代理"}:
            return _REVIEW
        # A generic staff instruction doesn't tell us which test was performed.
        return Reply("网络信息补充", "您说都连不上，是节点测速全部超时，还是有延迟数值但连接失败？"
                     "请只补充最新的报错，已经做过的操作不用重复。")
    if not re.search(r"如果|要是|假如|还没|没(?:有)?试|恢复|正常了|能用了|好了|已解决|不再卡|不卡|[?]", result):
        if _HOTSPOT_IMPORT.fullmatch(result) or (
            previous in {"导入失败", "导入状态核对", "热点导入", "导入保存"}
            and re.fullmatch(r"(?:导入|更新订阅)?(?:还是|依旧|仍然|依然|仍)(?:报错|出错|提示错误)了?", result)
        ):
            return _IMPORT_REVIEW
        # The region, attempted action and failed result are sufficient even
        # when a long gap has expired the original application comparison.
        region = _REGION_TEST.match(result)
        if region and _STILL_FAILS.fullmatch(result[region.end():]):
            return _REVIEW
        if (previous in _TROUBLESHOOTING | {"应用对比", "应用访问", "线路列表"}
                and not re.search(r"网站|网页|软件|应用|游戏|登录|邮箱|套餐|下载|没(?:有)?换|未换|是否|会不会", result)
                and re.search(r"(?:^|[,。])(?:我|已经|也){0,2}换(?:了|过)"
                              r"(?:(?:其他|其它|别的)(?:的|节点|线路)?(?:都|也|还是)一样"
                              r"|(?:也|还是)不太行[,啊呀]*(?:全|都)试过(?:来)?了)$", result)):
            return _REVIEW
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
    if previous == "网络对照结果" and re.fullmatch(_SECOND_TEST + r"(?:很|特别|好)?(?:卡|慢)了?", result):
        return _REVIEW
    if previous in {"网络对照结果", "网页访问排查"} and re.fullmatch(
        r"(?:我|已经|都){0,3}(?:对比|比较|测试)(?:过了?|了)[,。]?(?:都|还是|一样)(?:不行|没用|打不开|超时)", result
    ):
        return _REVIEW
    if previous == "网络对照结果" and re.fullmatch(
        r"(?:(?:中国)?(?:移动|联通|电信|广电)(?:网络|宽带)?[,。]?)?(?:无论|不管)"
        r"(?:换|用)(?:哪个|什么|啥)(?:节点|线路)(?:也|都)(?:很|好|太)?(?:卡顿?|慢)", result
    ):
        return _REVIEW
    if re.fullmatch(r"(?:(?:换|用)(?:哪个|什么|啥)(?:节点|线路|的)?(?:也|都)"
                    r"|(?:换|用)那个(?:节点|线路)都|(?:全部|所有)(?:节点|线路)都|怎么换(?:节点|线路)都)"
                    r"(?:很|好|太)?(?:卡顿?|慢)", result):
        return _REVIEW
    if re.fullmatch(
        r"(?:我|已经|刚刚?){0,2}(?:照做了|按(?:照)?[你您]说的(?:做|操作|试)了|试(?:过了?|了)|换(?:了|过))"
        r"(?:(?:多个|几个|其他|别的|好几个)?(?:节点|线路)了?)?[,。]?"
        r"(?:速度|网速)?(?:也|都|还是|依然|仍然|依旧)?(?:连接?不上|无法连接|超时|timeout|(?:很|好|太)(?:卡顿?|慢))了?", result
    ):
        return _REVIEW
    if _NO_IMPROVEMENT.fullmatch(result) and not re.search(
        r"如果|要是|没试|还没|没有试|好了|恢复|能用了|可以了|正常了|已解决|[?]", result
    ):
        return _REVIEW
    if _BOTH_DEVICES.fullmatch(result):
        return Reply("排查结果确认", "电脑和手机都无法连接。两台设备用的是同一个 Wi-Fi，"
                     "还是手机用移动数据也无法连接？如果已经比较过，直接告诉我结果即可。")
    if previous == "排查结果确认" and re.fullmatch(
        r"(?:我|我们|两台设备)?(?:都|是|在|用的?|连的?){0,4}同一个(?:网络|wi-?fi|无线网)", result
    ):
        return Reply("网络对照结果", "两台设备使用同一网络。方便的话，请用手机移动数据测试同一个节点。"
                     "如果无法换网，请告诉我断开客户端后普通网页能否打开。已试过的步骤不用重复。")
    if re.fullmatch(r"(?:我|已经|刚才){0,2}(?:(?:全局|规则)(?:模式)?(?:也|已经|都)?试(?:过了?|了)"
                    r"|也?试(?:过了?|了)(?:全局|规则)(?:模式)?了?)", result):
        return Reply("排查结果确认", "不用再次切换模式。刚才试过后，是仍然卡顿、连接失败，还是已经恢复正常？")
    return None


def _app_mode_check(text, previous):
    """A change of mode can be reported in the same burst or in a later turn."""
    symptom = re.sub(r"^(?:(?:您好|你好|请问|为什么)[,。]*){1,2}", "", text.strip("。!,啊呀呢哦"))
    domestic = _DOMESTIC_APPS.match(symptom)
    if not domestic and previous != "应用对比":
        return None
    follow = symptom[domestic.end():].lstrip(",。") if domestic else symptom
    if domestic and not follow.strip("?"):
        return Reply("应用对比", "请先检查客户端的代理模式。如果选了「全局」，请切到「规则」模式，"
                     "再打开受影响的国内应用。如果已是规则模式，请告诉我断开客户端后该应用能否正常联网。")
    if domestic and network_resolved(follow):
        return Reply("确认或致谢", None, silent=True)
    if re.fullmatch(r"我?(?:已经|已)?(?:改成|换成|切到|切换到|用)了?规则(?:模式)?(?:了|后)?[,。]?"
                    r"(?:还是|依然|仍然|也)(?:断网|掉线|断线|没网|无法联网|连接?不上)", follow):
        return _REVIEW
    return None


def speed_clarification(short, previous):
    """Emphasis about speed alone does not report a failed comparison."""
    if previous not in {"速度与选线", "卡", "线路范围"}:
        return None
    lost_time = r"(?:我|都|已经){0,3}浪费了?(?:一|1)个月了?"
    if re.fullmatch(rf"(?:{lost_time}[,。]?)?(?:我|我要|我想|我需要|请|给我|要求|申请){{1,3}}"
                    r"(?:投诉|补偿(?:我|一(?:个)?月)?)", short):
        return Reply("客户不满", "抱歉影响了您的使用。我会请工作人员查看前面的网络情况，"
                     "跟进您的诉求。已提供的信息不用重发。", handoff=True)
    if re.fullmatch(lost_time, short):
        return Reply("线路范围", "抱歉，网速问题耽误您这么久。是某些应用加载慢，还是普通网页也慢？"
                     "如果不同节点都试过了，直接告诉我结果即可，不用重复测试。")
    if re.fullmatch(r"(?:这|这个|网速|速度|真的|就是){0,3}一点(?:都|也)不快", short):
        return Reply("线路范围", "请看客户端的节点列表，点「测速」或「测试延迟」。"
                     "数字后面是 ms 的，优先选数值较小的节点连接。若已对比过，请告诉我是个别节点慢，还是所有节点都慢。")
    if re.fullmatch(r"(?:这个|那个)?(?:节点|线路)(?:选择|切换)?(?:我|也|都){0,3}不会(?:选|选择|切换)?", short):
        return Reply("线路范围", "请打开客户端，点当前节点的名称，在列表中点另一条有延迟数字的线路，再重新连接。"
                     "找不到列表的话，只需告诉我客户端名称。")
    return None


def _network_details(short, previous):
    """Ask for the missing connection state, using comparisons already supplied."""
    symptom = re.sub(r"^(?:(?:您好|你好|请问|为什么)[,。]*){1,2}", "", short)
    speed = speed_clarification(symptom, previous)
    if speed:
        return speed
    if previous in {"已连接无法访问", "线路范围", "网页访问排查", "连接故障", "网络信息补充"} and re.fullmatch(
        r"(?:现在|我这边|手机上|电脑上){0,2}(?:所有|全部)的?(?:软件|应用|app)"
        r"(?:都|全|全都)?(?:打不开|无法访问|无法联网|不能联网|上不了网)了?", symptom
    ):
        return Reply("网页访问排查", "多个应用都受影响时，先确认是点图标就闪退，还是能打开应用但加载不出内容。"
                     "如果是加载失败，断开客户端后能恢复吗？已经试过的话，直接说结果即可。")
    if previous == "网页访问排查":
        if re.fullmatch(r"(?:是|一打开就|点开就)?闪退", symptom):
            return Reply("启动排查", "请告诉我闪退的是客户端还是其他应用，设备系统及应用版本是什么。"
                         "先不用删除软件或配置。")
        if re.fullmatch(r"(?:可以|能)打开(?:应用|软件)?[,。]?(?:但|但是|就是)?(?:没(?:有)?内容|加载不出(?:来|内容)?)", symptom):
            return _PAGE_CHECK
        if re.fullmatch(r"(?:断开|关掉|关闭)(?:了|客户端|vpn|后|以后){0,3}(?:就|能|可以)?(?:正常|恢复|打开)了?", symptom):
            return Reply("网络对照结果", "断开后访问正常。请看连接客户端时使用的节点是否有延迟数值。"
                         "如果已换过多个节点仍无法访问，直接说结果即可。")
        if re.fullmatch(r"(?:断开|关掉|关闭)(?:了|客户端|vpn|后|以后){0,3}(?:也|还是|仍然)(?:打不开|不行|没网)", symptom):
            return Reply("网络对照结果", "断开后也无法访问，先保持断开，切换 Wi-Fi 或手机流量，"
                         "查看普通网页能否打开。若两种网络都已试过，请直接说明结果。")
    if previous in {"速度与选线", "线路范围"} and _SLOW_APPS.fullmatch(symptom):
        return Reply("网络对照结果", "请对比同一节点在 Wi-Fi 和手机流量下的加载情况。"
                     "如果已经做过对比，告诉我两边是否都慢即可。")
    if _DUAL_SIM.fullmatch(symptom):
        # Two SIM cards are neither a speed complaint nor proof that both failed.
        return Reply("资料补充", None, silent=True)
    if _SLOW_PAGE.fullmatch(symptom):
        if previous == "网页访问排查" and re.search(r"还是|依旧|仍然|依然", symptom):
            return _REVIEW
        return _PAGE_CHECK
    if (_CELLULAR_FAILURE.search(symptom)
            and (previous in _TROUBLESHOOTING or re.search(r"梯子|vpn|客户端|节点|线路", symptom))
            and not re.search(r"网站|官网|域名|教程|下载|导入|如果|假如|没有试|恢复|好了|能用了", symptom)):
        return Reply("网络对照结果", "您提到 Wi-Fi 下正常，使用蜂窝数据时有异常。请确认系统允许客户端使用移动数据，"
                     "并告诉我手机运营商和客户端在蜂窝网络下的具体提示。已经对比过的节点不用重复测试。")
    if re.fullmatch(r"(?:为啥|怎么|为什么)?(?:节点|线路)?延迟都?在?\d{2,4}(?:ms|毫秒)?以上[,。]?"
                    r"(?:有的|部分)(?:节点|线路)?还?超时[,。]?正常吗", symptom):
        return Reply("延迟读数", "延迟较高会影响响应速度，超时表示这次测速未收到响应。"
                     "请先选延迟较低且稳定的节点，打开普通网页，看实际访问是否也慢。")
    if previous in _TROUBLESHOOTING | {"延迟读数"} and re.fullmatch(
        r"(?:节点|线路)?延迟(?:还是|仍然|依旧|依然)(?:很|比较|特别)?高"
        r"(?:[,。]?(?:有的|甚至|还有|都){0,3}\d{2,4}(?:ms|毫秒|多)?的?){0,2}", symptom
    ):
        return Reply("线路范围", "请告诉我延迟偏高的节点名称、发生时段和网络运营商。"
                     "如果已经对比过 Wi-Fi 和手机流量，只需说明两边是否都慢，已发的资料不用重复。")
    # A customer may prepend the requested diagnostic details. Only read the
    # symptom, never copy those details or assume zero means the plan expired.
    if re.search(r"(?:^|问题:?)(?:为啥|为什么|怎么)?(?:所有|全部)的?(?:线路|节点)[,。]?" + _ZERO_RATE + r"$", symptom):
        return Reply("网络对照结果", "所有线路的实时速度都显示为 0，先不用再换节点。请告诉我断开客户端后普通网页能否打开，"
                     "以及连接时客户端显示的状态。已提供的设备信息不用重复发送。")
    if re.fullmatch(r"(?:为啥|为什么|怎么)?" + _ZERO_RATE, symptom):
        return Reply("连接确认", "没有数据传输时，实时上下行速度也可能显示为 0。"
                     "请在打开普通网页时观察数值是否变化，并告诉我网页能否打开。")
    if re.fullmatch(
        r"(?:这个|客户端|我这边)?每次(?:重连|重新连接)(?:后|的时候)?(?:都要|都得|都需要)(?:再)?(?:连一下|等一下|等一会儿?)"
        r"[,。]?(?:(?:这个)?是?怎么回事呢?[?。!,]*)?(?:很奇怪[,。]?)?(?:然后|过)?一会儿?就(?:好了|恢复了|正常了)", symptom
    ):
        return Reply("网络变化", "每次重连后要等一会儿才能恢复。请留意这时是客户端断开了，"
                     "还是客户端仍显示已连接，只有某个应用在重连？请补充大概多久恢复和当时使用的网络。")
    if ((previous in _TROUBLESHOOTING | {"客户端截图"} and re.fullmatch(_ON_PHONE, symptom))
            or re.fullmatch(_GLOBAL_REPORT + _ON_PHONE, symptom)):
        return Reply("客户端截图", "请打开手机上的客户端，告诉我应用名称和节点旁的具体提示。"
                     "也可以发一张显示连接状态和节点列表的截图，请遮挡账号、订阅地址和二维码。")
    if re.fullmatch(_GLOBAL_REPORT, symptom):
        return Reply("连接故障", "全局模式下所有节点都报错，先不用逐个换节点。"
                     "您用的是电脑还是手机？切到规则模式后，同一个节点能正常访问吗？")
    if re.fullmatch(
        r"(?:根据|按照?|跟着)(?:网页|页面|网站)上?的?(?:提示|指引|说明)(?:操作了?|试过了?)?[,。]?"
        r"(?:根本|就|还是|依然|仍然|也|完全){0,3}(?:(?:没(?:有)?办法|没法|不能|无法)(?:正常)?使用|用不了)了?", symptom
    ):
        return Reply("问题澄清", "您按网页提示做到哪一步了？是下载安装、导入订阅，还是选好节点后无法连接？"
                     "请告诉我设备和报错文字，也可以发当前页面截图，遮挡账号、订阅地址和二维码。")
    if re.fullmatch(r"(?:有个|遇到|咨询)?网络问题", symptom):
        return Reply("网络信息补充", "请问是导入订阅时报错、节点连接不上，还是连接后不稳定？"
                     "请告诉我设备系统和客户端显示的提示，不要发送订阅地址。")
    if re.fullmatch(r"(?:今天|最近|我的?|现在){0,3}(?:vpn|网络?|客户端|节点|线路)"
                    r"(?:好差|很差|不稳定)?[,。]?(?:一直|老是|总是)?(?:时断时续|断断续续|反复掉线)的?", symptom):
        return Reply("网络中断", "断开时客户端会变成未连接，还是仍显示已连接但网页打不开？"
                     "请告诉我大概多久出现一次，以及当时用的是 Wi-Fi 还是移动数据。")
    if previous in _NETWORK and re.fullmatch(
        r"(?:基本上|就是|就|跟|现在|用|每隔|大概|好像){0,5}"
        r"(?:定时|[一两二三四五六七八九十几\d]{1,3}分(?:钟)?)(?:就)?(?:断线?|掉线|断开)(?:一会儿?|一次)?(?:一样|这样)?",
        symptom,
    ):
        return Reply("网络变化", "断线有规律的话，请确认是所有节点都会断，还是只有某条线路。"
                     "如果已经对比过，请直接告诉我结果和断线时客户端显示的状态。")
    if re.fullmatch(r"(?:我的?)?(?:mac(?:os|book)?|苹果电脑)(?:客户端|软件)?(?:上|里|端)?"
                    r"(?:一直|总是)?(?:显示|提示)本地api(?:未|没|没有)准备好[,。]?(?:怎么解决|怎么办|怎么处理)?", symptom):
        return Reply("电脑启动", "请先完全退出 Mac 上的客户端，再重新打开，看看是否仍提示「本地 API 未准备好」。"
                     "如果已经尝试过，请只补充客户端名称、版本和 macOS 版本，勿发送密钥或订阅地址。")
    if re.fullmatch(r"(?:我的?)?(?:mac(?:os|book)?|苹果电脑)(?:上|里|端)?(?:的)?(?:节点|线路)"
                    r"(?:全部|全|都)(?:显示|是)?(?:[a-z-]{2,18}|超时|空白|失败|[.。-]+)[。!,]?"
                    r"(?:啥时候|什么时候|怎么)(?:才|能|才能)?(?:显示|看到|有)(?:延迟)?数字", symptom):
        return Reply("延迟读数", "节点旁的毫秒数来自测速结果。请在 Mac 客户端里点一次延迟测试。"
                     "如果所有节点仍没有数字，只需告诉我客户端名称和测速提示，不用反复刷新。")
    if re.fullmatch(r"(?:在|我用的?|我的?|我在)?(?:mac(?:os|book)?|苹果电脑)(?:上|里|端)?"
                    r"(?:在?哪[里儿]|怎么|如何)(?:查?看)?(?:显示)?(?:是否|有没有|有没|是不是|已){1,3}连接(?:成功|上)?了?", symptom):
        return Reply("连接确认", "请打开 Mac 上的客户端，在主窗口或屏幕顶部菜单栏的应用图标里查看连接状态。"
                     "如果找不到状态提示，请告诉我客户端名称。")
    if re.fullmatch(r"(?:我的?)?(?:windows|win(?:10|11)|mac(?:os)?|电脑)(?:上|端)?的?"
                    r"(?:订阅|节点)(?:更新|测速)?(?:老是|一直|经常|总是)?超时[,。]?(?:但(?:是)?|而)?"
                    r"(?:我的?)?(?:苹果手机|安卓手机|手机|iphone)(?:上|端)?(?:还|却)?(?:能用|可以用|正常)", symptom):
        return Reply("设备对比", "手机能用，电脑却超时。两台设备连的是同一个 Wi-Fi 吗？"
                     "请确认电脑是更新订阅时超时，还是更新成功后节点测速超时。")
    desktop = r"(?:现在|我|用的|这边){0,3}电脑(?:上|端)?的?(?:可以|能)(?:用|开)?全局(?:模式)?"
    if re.fullmatch(desktop + r"[,。]?(?:但(?:是)?|而)?(?:手机|平板){1,2}(?:都)?"
                    r"(?:不行|用不了|不可以)[,。]?(?:只能|只可以)(?:用|开)?规则(?:模式)?", symptom):
        return Reply("设备对比", "电脑能用全局，手机或平板暂时可以继续用规则模式。请确认它们是否在同一网络、"
                     "使用同一节点，并告诉我移动设备上的客户端名称和全局模式下的错误提示。")
    if previous in _NETWORK and re.fullmatch(desktop, symptom):
        return Reply("设备对比", "电脑端全局模式能用。手机或平板在同一网络、同一节点下，"
                     "是只有全局模式异常，还是规则模式也无法使用？")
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
    # A later report can arrive after the dialogue TTL. Require explicit
    # evidence of a failed client test in the message itself in that case.
    if not re.search(r"如果|假如|要是|打算|准备|还没|没有|并未|没重装|未重装|不想|是否|能否|会不会|怎么办才|"
                     r"好了|解决了|(?<!不)能用了(?!一阵|一会)|恢复正常|能连上了|吗$", short):
        if (_REINSTALLED.search(short) and ("?" not in text or short.endswith(("怎么办", "怎么处理")))
                and re.search(r"节点|线路|客户端|clash|shadowrocket|小火箭|v2ray|订阅|代理配置|vpn", short)):
            return Reply("排查后核实", "重装后仍未恢复，先不用再卸载或更换配置。我会请工作人员继续排查。"
                         "如有新的报错，只需补充提示文字或打码后的客户端截图，请遮挡订阅地址和二维码。", handoff=True)
        if re.fullmatch(r"(?:我这边|最近|现在|网络|节点|线路){0,3}(?:三天两头|连续好几天|几乎每天)"
                        r"(?:都|是|一直|处于|完全|全部|全都){0,4}(?:不能用|连不上|无法使用|全挂了)(?:的状态)?"
                        r"(?:,真的是)?", short):
            return Reply("问题复发", "您反馈的问题已多次出现，我会请工作人员核实。请只补充最近一次出错的时间和当时的提示，"
                         "已经提供过的不用重发。", handoff=True)
        if re.search(r"(?:全挂了|全都不能用|全都连不上).{0,22}(?:能用|正常|恢复).{0,18}"
                     r"又(?:全都|都|全部)(?:不能用|连不上|挂了)", short):
            return Reply("网络变化", "您提到中间能用一阵，随后所有节点又失效了。请说一下恢复和再次断开的时间，"
                         "以及当时是否切换了网络。若正在故障中，可以补充打码后的节点测速截图。")
    if previous in {"网络信息补充", "网络对照结果", "延迟读数"} and re.fullmatch(
        r"(?:已经?|显示)?(?:连接?上|连接成功)了?(?:但|但是|却|后|还是|也|,){0,3}"
        r"(?:网页打不开|打不开网页|不能上网|没有网络|没网)", short
    ):
        return _PAGE_CHECK
    if previous == "延迟读数" and re.fullmatch(
        r"(?:但|但是|却|节点|还是|有数字|有延迟|,){0,4}(?:全是超时|都是?超时|全部超时|连不上|连接不上|无法连接)了?", short
    ):
        return Reply("网络对照结果", "请确认同一节点在 Wi-Fi 和手机热点下是否都无法连接。"
                     "如果已经对比过，直接说两边的结果即可，不用重复测试。")
    if (re.search(r"导入(?:订阅|节点|配置)", short)
            and re.search(r"(?:提示|显示|报错|老说).{0,6}(?:没有|无)互联网连接", short)
            and not re.search(r"如果|要是|假如|好了|解决了|已恢复|没有提示", short)):
        if re.search(r"(?:换|用|切换到)(?:了)?(?:手机|个人)?热点.{0,10}(?:仍|还|也)", short):
            return _IMPORT_REVIEW
        return Reply("热点导入", "导入时提示没有互联网连接，请先用浏览器确认普通网页能打开，"
                     "再用手机流量或热点试一次导入。如果已经换过网络仍报错，请只告诉我客户端名称和错误文字，"
                     "不要发送订阅地址或二维码。")
    if re.fullmatch(
        r"(?:(?:可以用了|能用了|好了)[,。]?)?(?:那|应该|需要|是|要|我|请问){0,4}选(?:后面|显示的)?(?:数字|数值|延迟)(?:高|低|大|小)(?:的)?"
        r"(?:还是(?:选)?(?:数字|数值|延迟)?(?:高|低|大|小)的?)?(?:节点|线路)(?:吗|嘛|么)?"
        r"|(?:节点|线路)(?:后面|显示)?的?(?:数字|延迟|数值)(?:是)?(?:越大越好|越小越好|选大的还是小的|选小的还是大的)(?:吗|嘛|么)?",
        short,
    ):
        return Reply("延迟读数", "如果数字后面是 ms，表示延迟，优先试数值较小且稳定的节点。"
                     "节点名称里的编号不代表速度。已经能正常使用就不用换。")
    result = (_test_result(text, previous) or _app_mode_check(text, previous)
              or _network_details(short, previous) or _line_question(short, previous))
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
    if previous in {"网络对照结果", "网页访问排查"}:
        if short in {"怎么解决", "怎么弄", "怎么办", "那怎么办", "然后呢"}:
            return Reply("线路范围", "如果 Wi-Fi 或手机热点有一种能正常访问，请先用它。若仍有异常，请只补充测试结果和客户端报错。"
                         "已做过的测试不用重复。")
        if re.fullmatch(r"(?:客户端|软件|vpn)?显示已连接(?:上|成功)?了?", short):
            return Reply("网络信息补充", "客户端显示已连接时，普通网页能正常打开吗？如果不能，"
                         "请只补充断开后能否打开、浏览器是否报错。")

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
                  r"|(?:打不开|无法访问|进不去)任何(?:外网)?(?:网页|网站|网址)|网页用哪个(?:节点|线路)?都打不开", text)
            and re.search(r"浏览器|上网|联网|连接|客户端|mac(?:os)?|windows|电脑|vpn|梯子", text)
            and not re.search(r"官网|原网站|注册网站|购买网站|教程|域名|下载链接", text)):
        return _PAGE_CHECK
    return None
