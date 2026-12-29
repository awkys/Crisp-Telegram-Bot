"""Clarify download, launch and connection problems without guessing a client."""

import re

from support import FAQ, Reply


_LAUNCH = {"启动排查", "安装后打不开", "电脑启动", "安装环境"}
_DOWNLOAD = {"下载后操作", "下载安装", "客户端选择", "下载速度", "定位下载"}
_OPEN = r"(?:打不开|点不开|启动不了|没反应|闪退|无法启动|无法运行)"
_APP = r"(?:软件|app|客户端|应用)"
_DONE = re.compile(
    rf"(?:我|现在|已经|刚|刚刚|这个|{_APP}){{0,5}}(?:下载完了?|下好了|下载好了|安装好了|装好了)"
)
_STUCK = Reply("启动复查", "先不用重复下载安装。工作人员会结合前面的情况核对版本兼容性。"
               "如果有新的报错，请发打码截图，已提供的信息不用重复发送。", handoff=True)
_LOCATE = Reply("定位下载", "如果用浏览器下载，请打开浏览器的下载记录，查看文件保存位置和下载是否完成。"
                "如果已经安装，可按教程里的应用名称在设备上搜索。仍找不到时，请告诉我设备系统和下载方式。")
_SLOW = Reply("速度澄清", "请问是客户端安装包下载慢，还是连上节点后下载其他文件慢？")
_IMPORT_REVIEW = Reply("导入复查", "先不用重复导入。请只补充客户端名称和卡住步骤的打码截图，"
                       "工作人员会结合上文核实。请遮挡账号、订阅地址和二维码。", handoff=True)
_NO_PROMPT = re.compile(
    r"(?:弹不出|不弹出?|没(?:有)?弹出?|不出现|没出现)(?:添加|允许|设置)?(?:vpn)?"
    r"(?:(?:配置|权限|授权)(?:窗口|提示|弹窗|对话框)?|窗口|弹窗|对话框|$)"
)
_SAVE_FAILED = re.compile(r"(?:不能|无法)保存|保存(?:不[了成]|失败|没成功)")
_CLIENT = r"(?:小火箭|shadowrocket|clash|客户端|软件)"
_VERSION = Reply("版本核对", "先不用卸载或重新购买。请对照原网站对应系统的教程，核对应用名称和版本。"
                 "如果名称一致，请告诉我现在能否打开应用，以及点连接后有什么提示。")
_VERSION_DETAIL = Reply("版本核对", "如果名称和版本与教程一致，可以先用现有客户端测试，无需重复下载。"
                        "如果不一致，请告诉我设备系统和当前应用版本，我再帮您核对。")


def _import_obstacle(short, previous):
    if re.search(r"如果|要是|假如|还没试|没试过|是否|会不会|已经解决|可以用了|已恢复|已保存|保存成功", short):
        return None
    if re.search(r"一键导入.{0,12}邮件.{0,18}(?:退不出|回不去|看不了其他邮件)", short):
        return Reply("导入未跳转", "先暂停导入。请尝试关闭邮件应用内打开的网页或返回邮件列表。"
                     "如果仍退不出来，请告诉我设备系统、邮件应用名称和页面标题，不要发送邮件内容或订阅地址。"
                     "恢复后再用系统浏览器打开原网站教程。")
    if (re.search(r"(?:一步步|试过了?|试了|操作了).{0,8}(?:按照?|照着).{0,5}教程"
                  r"|(?:按照?|照着).{0,5}教程.{0,8}(?:试过了?|试了|操作了)", short)
            and re.search(r"(?:根本|还是|依然|仍然|一直)(?:没有?|不)弹(?:出|窗)", short)
            and not re.search(r"登录|网页广告|通知|注册|官网", short)):
        return Reply("教程复查", "先不用重复操作。工作人员会核实为什么没有弹窗。"
                     "请只补充设备系统、应用名称和没出现弹窗的步骤，已提供的信息不必重发。", handoff=True)
    if re.fullmatch(r"(?:我|已经|刚刚?){0,2}续费(?:成功)?了[,。]?(?:为什么|怎么)?"
                    r"(?:重新)?复制(?:了)?新?的?(?:链接|订阅地址)(?:还|也|还是)?(?:没有?用|用不了|不行)", short):
        return Reply("导入保存", "复制后还要在客户端的订阅或配置页从剪贴板导入。"
                     "请确认是导入时提示错误，还是已导入但节点连不上。不要把链接发到聊天里。")
    if (re.search(r"导入|添加配置|vpn权限|vpn配置", short) or previous == "配置授权") and _NO_PROMPT.search(short):
        if re.search(r"都试|试了个遍|手动.{0,8}二维码|还是|仍然", short):
            return _IMPORT_REVIEW
        return Reply("配置授权", "请先打开客户端，确认配置是否已出现在列表里。"
                     "如果列表里有配置，请告诉我点连接时的提示。如果列表为空，请说明设备系统和导入方式。"
                     "不要发送订阅链接或二维码。")
    if (re.search(r"导入|订阅|配置", short) or previous in {"导入失败", "导入保存"}) and _SAVE_FAILED.search(short):
        if previous == "导入保存" and re.search(r"试过|试了|还是|依旧|仍然", short):
            return _IMPORT_REVIEW
        return Reply("导入保存", "请看客户端的配置列表。是点导入后没有新增配置，还是点保存时提示错误？"
                     "请告诉我客户端名称和错误提示，不要发送订阅链接或二维码。")
    if previous in {"导入保存", "配置授权"} and re.fullmatch(
        r"(?:试了|还是|仍然|依然|也|都|,){0,4}(?:用不了|不行|没用|没有反应|没反应|失败)", short
    ):
        return _IMPORT_REVIEW
    if re.search(r"(?:导入|添加)(?:配置|订阅)?成功", short) and re.search(
        r"(?:网络|节点|vpn)?连接?不上.{0,12}重启(?:了|过)?(?:也|还是)(?:没用|不行|连不上)", short
    ):
        return Reply("连接复查", "已经导入并重启过了，不用重复操作。请补充客户端当前的连接状态和打码后的报错，"
                     "工作人员会核对。请遮挡账号、订阅地址和二维码。", handoff=True)
    return None


def install_followup(text, previous, answer):
    """Return an override only for a specific action or an anchored short follow-up."""
    if answer.silent or answer.handoff:
        return None
    short = re.sub(r"^(?:您好|你好|请问)[,。!]*", "", text).strip("。!?,啊呀呢哦")
    original = re.fullmatch(rf"(?:原来|之前|旧版)(?:那个|的)?{_CLIENT}(?:不能用|用不了|还能用)了?吗?", short)
    if original and ("?" in text or short.endswith("吗")):
        return _VERSION
    if previous in {"连接故障", "已连接无法访问", "客户端选择", "网络中断", "版本核对"} and re.fullmatch(
        rf"(?:那|我|现在)?(?:需要|要不要|是不是要)(?:重新)?下载(?:一个)?新(?:版)?的(?:客户端|软件)?吗?"
        rf"(?:[?。!,]*{_CLIENT}(?:不能用|用不了)了?吗?)?", short
    ):
        if previous == "版本核对":
            return _VERSION_DETAIL
        return _VERSION
    if previous == "版本核对" and re.fullmatch(
        rf"(?:(?:版本一致|核对过了|重装了|试过了|更新了)[,。]?)?(?:原来|之前)?(?:那个|的)?"
        rf"{_CLIENT}(?:还是|仍然|依旧)?(?:不能用|用不了|打不开|连接?不上)了?吗?", short
    ):
        if ("?" in text or short.endswith("吗")) and not re.search(r"试过|核对过|版本一致|重装了|更新了", short):
            return _VERSION_DETAIL
        return Reply("客户端核实", "只凭应用名称还无法判断是否需要换版本。"
                     "请提供系统版本和打码后的报错，工作人员会帮您核实。请遮挡账号和订阅信息。", handoff=True)
    if (answer.topic in {"使用教程", "导入失败", "苹果", "未匹配", "下载后操作", "下载安装", "客户端选择"}
            and re.search(r"小火箭|shadowrocket|clash|客户端|下载的软件", short)
            and re.search(r"(?:样子|界面|软件|名称|图标).{0,10}(?:不一样|不一致|对不上)", short)):
        if previous == "客户端选择" and re.search(r"(?:无法|没法|不能)导入|导入不了", short):
            return Reply("客户端核实", "先暂停导入。请只补充应用名称、版本和打码后的界面截图，"
                         "工作人员会核对客户端。请遮挡账号、订阅地址和二维码。", handoff=True)
        return Reply("客户端选择", "请先核对教程和已安装应用的名称、开发者及版本。界面不一致时，"
                     "先不要在未确认的应用里输入账号或导入订阅。请告诉我应用名称和设备系统。")
    if re.fullmatch(r"我?把?(?:数据|配置|订阅)导入(?:了|后|进去)?(?:也|但是|却|还)?"
                    r"(?:不能使用|用不了|无法使用)(?:是为什么|怎么回事|怎么办)?", short):
        if previous == "导入状态核对":
            return _IMPORT_REVIEW
        return Reply("导入状态核对", "导入后客户端里有节点吗？如果有，请告诉我是测速超时还是已连接却打不开网页。"
                     "如果没有，请只提供打码后的导入提示，不要发送订阅链接或二维码。")
    if not re.search(r"密码|验证码|账号|登录|退款|支付|付款|订单|扣款|注销|发票|优惠码", short):
        obstacle = _import_obstacle(short, previous)
        if obstacle:
            return obstacle
        if re.fullmatch(rf"(?:教程打不开,?)?(?:我|已经|刚|这个|{_APP}){{0,4}}(?:下载(?:完了?|好|安装)?|安装)"
                        rf"(?:完成|好了|了|完)?(?:之?后|以后)?[,。]?(?:双击|点击图标)(?:也|就)?{_OPEN}(?:程序)?"
                        rf"|(?:教程打不开,?)?我?(?:下载)?安装(?:好|完|了)?(?:之?后|以后)[,。]?(?:运行不了|无法运行|启动不了)(?:软件|程序|客户端)", short):
            if previous in _LAUNCH and "也" in short:
                return _STUCK
            return Reply("启动排查", "请确认是安装包双击没反应，还是安装后无法启动程序。"
                         "请告诉我设备系统和版本，有报错时请发打码截图。先不要关闭系统安全防护。")
    if previous in _LAUNCH:
        if _DONE.fullmatch(short):
            # The visitor is restating progress, not asking to import a subscription.
            return Reply("资料补充", None, silent=True)
        if re.fullmatch(rf"(?:但是|可是|还是|仍然|依旧|依然|又|也)(?:{_APP})?{_OPEN}了?", short):
            return _STUCK
        if re.fullmatch(r"(?:这|这个|这是)?(?:什么原因|怎么回事|怎么解决|怎么办|为什么)", short):
            return Reply("安装后打不开", "仅凭打不开还无法确定原因。请看一下是安装包无法打开，"
                         "还是安装后点图标闪退。如果有系统提示，请发打码截图，先不要关闭安全防护。")

    if _DONE.fullmatch(short) and previous != "导入未跳转":
        entry = FAQ.get("下载后操作")
        return entry[1] if entry else None

    if (re.fullmatch(rf"(?:我|这个|{_APP}){{0,3}}(?:下载下来|下载完了?|下载好后|下载后|安装后|装好了)"
                     rf"(?:就|但是|却|在(?:手机|电脑)上)?找不到(?:{_APP}|文件|图标)?了?", short)
            or previous in _DOWNLOAD and re.fullmatch(r"(?:我|还是|但是)?找不到(?:文件|图标)?了?", short)):
        if previous == "定位下载" and "还是" in short:
            return Reply("下载复查", "请发打码后的下载记录或应用列表截图，工作人员会帮您核对安装状态。"
                         "请遮挡个人信息和下载链接。", handoff=True)
        return _LOCATE
    if previous in _DOWNLOAD and re.fullmatch(rf"(?:这个|那个)?{_APP}叫什么(?:名字|名)?", short):
        return Reply("客户端选择", "不同系统的客户端名称可能不同。请看原网站对应系统教程里下载按钮旁的名称，"
                     "或告诉我设备系统和教程标题，方便核对。")
    if re.fullmatch(r"(?:他|它|这个)?(?:为什么|怎么)?下载(?:这么|那么|特别|很|太|好)慢", short):
        return _SLOW
    if previous == "速度澄清":
        if short in {"啥", "什么意思", "没看懂"}:
            return _SLOW
        if re.fullmatch(rf"(?:我说(?:的是)?)?(?:这个)?(?:{_APP}|安装包)下载(?:的|的时候|慢)", short):
            return Reply("下载速度", "如果是安装包下载慢，请先核对教程里的版本和来源，再用系统浏览器换个网络下载。"
                         "若仍很慢，请告诉我设备系统和下载停在哪一步。")

    if re.fullmatch(r"(?:我)?(?:下载的)?[a-z]*clash(?:无法运行|打不开|启动不了)[,。]?"
                    r"(?:请问|能否|是否|可以|能不能|提供|有|发我|给我){0,5}clashverge(?:的)?下载(?:链接|地址)吗?", short):
        return Reply("客户端选择", "请到原网站首页的「使用教程」里，查看您的系统是否列出了 Clash Verge 和下载入口。"
                     "如未列出，请告诉我电脑系统和版本，方便核实可用客户端。")
    if re.fullmatch(r"(?:(?:我)?(?:刚|已经)?买了(?:套餐)?[,。]?)?"
                    r"(?:(?:我的?)?手机(?:可以用|能用|正常)[,。]?)?(?:但是?|可是)?"
                    rf"(?:我的?)?(?:电脑|电脑端|电脑版)(?:上|的)?(?:{_APP})?{_OPEN}了?", short):
        return Reply("电脑启动", "请问电脑用的是 Windows 还是 macOS，具体哪个版本？"
                     "是点客户端图标没有反应、闪退，还是能启动但网页打不开？有报错请发打码截图。")
    if previous in {"已购买", "购买后核对"} and re.fullmatch(r"(?:我的?)?手机(?:可以用|能用|正常)", short):
        return Reply("确认或补充", None, silent=True)
    if previous in _DOWNLOAD and re.fullmatch(rf"(?:但是|可是|还是|就是)?(?:{_APP})?{_OPEN}了?", short):
        return Reply("启动排查", "已下载就不用重复下载。请确认是安装包点不开，还是安装后点图标无法启动。"
                     "请告诉我设备系统版本和具体提示，截图请遮挡个人信息，先不要关闭安全防护。")
    if (previous in {"连接故障", "连接确认", "连接加载", "用不了"}
            and re.fullmatch(r"(?:客户端|点击连接后|点连接后)?(?:一直|还是|仍然)?(?:显示)?(?:加载中|转圈|正在连接)", short)):
        if previous == "连接加载" and re.search(r"还是|仍然", short):
            return Reply("连接复查", "请保留当前界面的打码截图，工作人员会核实卡住的步骤。请遮挡账号、订阅地址和二维码。", handoff=True)
        return Reply("连接加载", "是打开客户端就卡在加载中，还是点击连接后一直转圈？"
                     "如果能进客户端，请看一下节点列表是否显示延迟数值。")
    return None
