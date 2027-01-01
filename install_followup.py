"""Clarify download, launch and connection problems without guessing a client."""

import re

from apple_accounts import STORE_SAFETY, TUTORIAL_STEPS, UPDATE_NOTICE
from support import FAQ, Reply


_LAUNCH = {"启动排查", "安装后打不开", "电脑启动", "安装环境"}
_DOWNLOAD = {"下载后操作", "下载安装", "客户端选择", "下载速度", "定位下载"}
_OPEN = r"(?:打不开|点不开|启动不了|没反应|闪退|无法启动|无法运行)"
_APP = r"(?:软件|app|客户端|应用)"
_SOCIAL_APP = r"(?:instagram|ins|tiktok|抖音)"
_SOCIAL_APPS = rf"{_SOCIAL_APP}(?:(?:和|与|及|、|,|/){_SOCIAL_APP})?(?:app|应用)?"
_APP_UPDATE = re.compile(
    r"(?:我想|想|我要|需要|可以|能不能|怎么|如何)?"
    r"(?P<shared>用(?:教程里?的?)?共享(?:下载|苹果|apple)?(?:账号|id))?"
    rf"(?:(?:更新|升级)(?:一下|下)?{_SOCIAL_APPS}|{_SOCIAL_APPS}(?:怎么|如何|需要|要|想)?(?:更新|升级))"
    r"(?:吗|么)?"
)
_UPDATE_GUIDE = ("请在设备的官方应用商店搜索对应应用，打开应用详情页，点「更新」。"
                 "若提示验证原下载账号，请先取消，不要反复登录，也不要卸载应用。")
_BRAND = r"(?:兔子(?:冲浪)?|bunsurf|(?:云猫|萌猫|灵溪)(?:加速器?)?|小火箭)"
_DEVICE = r"(?:windows|win(?:10|11)|android|安卓|mac(?:os)?|ios|iphone)"
# compact() may join the first device directly to the email domain. Match the
# whole report, so a question or an error after the device list still routes.
_DEVICE_REPORT = re.compile(
    rf"(?:(?:网站名称:?)?{_BRAND}[,;。]?)?(?:(?:注册)?邮箱:?)?"
    r"[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,253}\.[a-z]{2,24}[,;。]?"
    rf"(?:(?:设备系统|设备|系统):?)?{_DEVICE}(?:(?:和|及|与|、|,|/){_DEVICE}){{0,2}}"
    r"(?:[,;。]?(?:客户端)?名称:?[\w-]{1,16}[,;。]?截图(?:就是|是|在)上面的?了?)?"
)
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
_IOS_VERSION = Reply("版本核对", "先不用卸载小火箭。请对照当前站点 iOS 教程，核对指定的客户端名称和版本。"
                     "现有版本兼容就可以继续使用。如果旧版不兼容，请按教程安装新版。")
_VERSION_DETAIL = Reply("版本核对", "版本一致就无需重复下载。请打开现有客户端，检查能否按教程最后一步导入订阅。"
                        "如果应用打不开或提示版本不支持，请告诉我设备系统和版本提示。")
_ANDROID_X = Reply("应用下载", "安卓请直接在官方应用商店搜索 X（原 Twitter），核对应用名称和开发者后再安装。"
                   "这里不提供第三方安装包链接。若搜不到，请告诉我商店名称和页面提示。")
_NEKO_IMPORT = re.compile(
    r"(?:我用的?是?|我的?)?(?:安卓)?nekobox(?:的|里|中|上)?"
    r"(?:(?:没有?|没看到|没找到|找不到|看不到)首页的?|首页(?:上|里)?(?:没有?|没看到|没找到|找不到|看不到))"
    r"(?:一键)?导入(?:这个|的)?(?:选项|按钮|入口)?[诶哎啊呀呢?,。!]*"
    r"(?:(?:请问)?(?:是)?在哪(?:个位置|里|儿)?(?:找|可以找到)?[?,。!]*)?"
)
_CONNECT_QUESTION = re.compile(
    r"(?:然后|那我?|接下来)?(?:有步骤吗[?,。!]*)?(?:是|要|可以|是不是)?直接(?:点击?)?连接(?:就行了?|就可以了?)?吗?"
)
_MODE_OPTIONS = re.compile(
    r"(?:(?:小火箭|shadowrocket)的?)?(?:全局路由(?:里|里面|有|是)?[:,]?)?"
    r"配置(?:模式)?[,、/|]?代理(?:模式)?[,、/|]?直连(?:模式)?[,、/|]?场景(?:模式)?[,。?]?"
    r"(?:这四个|这里|我|该|要|应该|请问){0,4}(?:选(?:择)?哪一?[个种]|怎么选(?:择)?)(?:模式|选项)?[?,。!]*"
)
_IOS_DETAIL = re.compile(
    r"(?:我用的|我的|手机|系统|版本|是|:){0,4}(?:ios|iphone|苹果手机)(?:系统|版本|是|:){0,3}"
    r"(?:[0-9]{1,2}(?:\.[0-9]{1,2}){0,2})?[,。]?"
)
_IMPORT_NODES = re.compile(
    r"(?:已经?|我)?(?:保存(?:好了?|了|以后|后)?[,。]?)?(?:那我?|然后|接下来|现在|要){0,3}"
    r"(?:(?:怎么|如何|在哪[里儿]?)?(?:一键)?(?:导入|添加)(?:节点|订阅)|(?:节点|订阅)(?:怎么|如何|在哪[里儿]?)(?:导入|添加))"
)


def _client_setup(short, previous):
    """Consume only an explicit menu question or a continuation of that exact step."""
    missing = _NEKO_IMPORT.match(short)
    if missing or previous == "客户端入口核对":
        tail = short[missing.end():] if missing else short
        if (_CONNECT_QUESTION.fullmatch(tail)
                or re.fullmatch(r"(?:那我?|然后|接下来)?(?:有步骤吗|怎么操作|怎么连接)", tail)):
            return Reply("客户端入口核对", "先确认已安装的客户端与原网站教程里的是同一款。账号登录版请先登录，等节点列表出现，"
                         "选一个节点再点「连接」。若教程指定的是 NekoBox 且列表为空，请先按该教程导入订阅。"
                         "不要发送账号、密码、订阅链接或二维码。")
        if missing and not tail:
            return Reply("客户端入口核对", "请先看原网站「使用教程」里指定的客户端是不是 NekoBox。"
                         "如果是账号登录版，请从教程里的下载入口安装对应客户端，按教程登录后选节点连接。"
                         "如果教程也写着 NekoBox，却找不到「首页导入」，请只告诉我教程标题和应用版本，"
                         "不要发送密码、订阅链接或二维码。")

    # A system/version can arrive before or after the question in a burst.
    device = _IOS_DETAIL.match(short)
    tail = short[device.end():] if device else short
    mode = _MODE_OPTIONS.match(tail)
    if not mode and previous not in {"配置模式选择", "iOS配置模式"}:
        return None
    if previous == "iOS配置模式" and re.fullmatch(r"(?:版本是?)?[0-9]{1,2}(?:\.[0-9]{1,2}){1,2}", short):
        return Reply("确认或补充", None, silent=True)
    if mode:
        tail = tail[mode.end():]
        if not device:
            device = _IOS_DETAIL.match(tail)
            if device:
                tail = tail[device.end():]
    ios = bool(device) or previous == "iOS配置模式"
    if _IMPORT_NODES.fullmatch(tail):
        system = " iOS " if ios else "对应系统"
        return Reply("导入步骤", f"选「配置」并保存后，回到原网站「使用教程」，打开{system}教程，"
                     "在最后一步点「一键导入」，确认打开客户端。更新节点列表后选一个节点连接。"
                     "请勿发送订阅链接或二维码。")
    if not tail and (mode or device):
        if ios:
            return Reply("iOS配置模式", "在 iOS 客户端的这四个选项中，选「配置」再点「保存」。"
                         "返回首页查看节点列表。如果列表为空，按原网站 iOS 教程最后一步导入订阅即可。")
        return Reply("配置模式选择", "在「配置、代理、直连、场景」这四项里，请选「配置」模式，"
                     "再点「保存」。返回首页查看是否已有节点。")
    return None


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


def _device_report(text):
    """Separate a contact and system list from a question sent alongside it."""
    report = _DEVICE_REPORT.match(text)
    if not report or re.search(r"怎么|不能|失败|打不开|报错|无法|不了|人工|退款|密码|验证码", report.group()):
        return None
    tail = text[report.end():].strip("。!,")
    if not tail:
        return Reply("资料补充", None, silent=True)
    issue = re.sub(r"^(?:问题|请问):?", "", tail).strip("?")
    if re.fullmatch(rf"(?:怎么|如何|在哪[里儿]?)(?:下载|安装|下载安装){_APP}?", issue):
        return Reply("客户端选择", "请登录购买网站，打开「使用教程」，按每台设备的系统分别下载安装对应的客户端。"
                     "如果卡在某一步，请告诉我是哪个系统以及页面提示。")
    if re.fullmatch(rf"{_DEVICE}(?:上的?|的)?{_APP}?(?:无法启动|启动不了|无法运行)(?:怎么办|怎么回事)?", issue):
        return Reply("启动排查", "请确认是安装包点不开、安装后客户端无法启动，还是设备本身无法启动。"
                     "如果是客户端，请只补充系统版本和打码后的错误提示，先不要关闭系统防护。")
    return None


def install_followup(text, previous, answer, device=""):
    """Return an override only for a specific action or an anchored short follow-up."""
    if answer.silent or answer.handoff:
        return None
    if "@" in text:
        report = _device_report(text)
        if report:
            return report
    short = re.sub(r"^(?:您好|你好|请问)[,。!]*", "", text).strip("。!?,啊呀呢哦")
    if answer.topic == "应用下载" and re.search(r"推特|twitter|(?<![a-z])x(?![a-z])", short) and (
        re.search(r"安卓|android", short) or previous == "应用下载" and device == "安卓"
        and not re.search(r"苹果|ios|iphone|ipad|mac|windows|电脑", short)
    ):
        return _ANDROID_X
    if previous == "应用下载" and device == "安卓" and re.fullmatch(
        r"(?:我|安卓|手机|官方|应用|商店|里面|里){0,6}(?:搜不到|搜索不到|没搜到|找不到|没有)(?:推特|twitter|x)?", short
    ):
        return Reply("应用下载", "请先核对商店里其他应用能否正常搜索。若只有 X 搜不到，"
                     "可能与商店的上架范围有关。请告诉我使用的商店名称，不要安装陌生来源的 APK。")
    # Match the whole request so an access failure after an update stays actionable.
    update = _APP_UPDATE.fullmatch(short)
    if update:
        if update["shared"]:
            return Reply("苹果账号", f"{_UPDATE_GUIDE}换用其他账号可能仍无法更新。"
                         f"若需要查看共享下载账号，{TUTORIAL_STEPS}{UPDATE_NOTICE}{STORE_SAFETY}")
        return Reply("应用更新", _UPDATE_GUIDE)
    if previous in {"首次使用", "使用教程"}:
        if re.fullmatch(r"(?:这些|这几个|这个)(?:按钮)?(?:是|要)?下载(?:还是(?:导入(?:订阅)?)?|的?吗)", short):
            return Reply("首次使用", "请看按钮上的文字。「下载客户端」或「安装」是装软件，只选自己设备对应的版本。"
                         "「一键导入」或「导入订阅」是把配置添加到客户端。已安装且套餐生效后，按教程导入即可，不用重复下载。")
        if re.fullmatch(r"我?(?:已经?|刚刚?)?(?:下载|安装|装)(?:好|完)?了(?:客户端|软件)?(?:然后)?", short):
            return Reply("安装后导入", "下载完成后，请先确认客户端已安装且能打开。套餐生效后，回到原网站对应设备的教程，"
                         "按最后一步导入订阅。已安装的客户端不用重复下载。")
        if re.fullmatch(r"(?:这个|那个)?按钮(?:点不动|点了没反应|打不开)", short):
            return Reply("首次使用", "点不动的是「下载客户端」还是「一键导入」？请告诉我按钮上的文字和设备系统。")
    if previous == "首次使用" and re.fullmatch(r"(?:是|那个)?下载客户端(?:按钮)?", short):
        return Reply("下载安装", "请先用系统浏览器打开对应设备教程，点下载后查看浏览器的下载列表。"
                     "若没有文件，请告诉我系统和浏览器提示。不要关闭安全防护。")
    if previous in {"首次使用", "使用教程", "安装后导入", "下载后操作", "导入步骤"}:
        if re.fullmatch(r"(?:我|教程里|页面上|还是){0,3}(?:找不到|没看到|看不到|没有)一键导入(?:订阅)?(?:按钮|入口)?"
                        r"|一键导入(?:订阅)?(?:按钮|入口)?在哪(?:里|儿)?", short):
            return Reply("导入步骤", "请在原网站的设备教程末尾核对导入方式。如果教程要求直接登录客户端，"
                         "就不用找一键导入按钮。若仍找不到入口，请告诉我教程标题和客户端名称，不要发送订阅链接。")
        if re.fullmatch(r"(?:是|那个)?一键导入(?:订阅)?(?:按钮)?", short):
            return Reply("导入步骤", "请确认客户端能单独打开，再从系统浏览器里的对应设备教程点「一键导入」。"
                         "如果点过了，请告诉我有没有跳转或出现错误，不要发送订阅链接。")
    if re.fullmatch(r"(?:一定|必须|还需要|还用|需要)(?:要)?重新下载(?:客户端|软件|app)(?:是吗|吗|么)?", short):
        return Reply("客户端选择", "如果现有客户端与购买网站教程里指定的应用一致且能正常打开，一般不用重新下载。"
                     "请先看教程最后一步，重新导入并更新当前订阅。应用不同或无法启动时，请告诉我系统和应用名称。")
    if previous == "应用版本" and re.fullmatch(r"(?:知道|那|您知道)?(?:这是|这|是)?怎么回事(?:吗|嘛)?", short):
        return Reply("应用版本", "只凭名称还无法确定原因。请对比商店里的应用全名和开发者，"
                     "把不同的地方告诉我即可，不用发账号信息。")
    setup = _client_setup(short, previous)
    if setup:
        return setup
    original = re.fullmatch(
        rf"(?P<old>(?:原来|之前|旧版)(?:那个|的)?)?(?P<name>{_CLIENT})(?:不能用|用不了|还能用)了?吗?", short
    )
    if original and ("?" in text or short.endswith("吗")):
        if original["name"] in {"小火箭", "shadowrocket"} and (original["old"] or previous != "版本核对"):
            return _IOS_VERSION
        if original["old"]:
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
    if (previous == "版本核对" and answer.topic == "连接故障"
            and re.fullmatch(r".{1,20}(?:不能用|用不了)了?吗", short)
            and not re.search(r"网站|节点|账号|套餐|付款|订阅|网络|线路", short)):
        return Reply("版本核对", "您指的是刚才的客户端，还是另一个应用？请告诉我应用名称，"
                     "以及它是提示版本不兼容、打不开，还是打开后连接失败。")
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
        if re.fullmatch(rf"(?:我的?)?{_BRAND}的?{_APP}(?:下载|安装)(?:好了|完了|了)(?:之?后)?[,。]?"
                        rf"(?:点击?|点开|双击)(?:了|图标)?(?:还是|仍然|也)?没(?:有)?反应(?:是为什么|怎么回事|怎么办)?"
                        rf"|(?:教程打不开,?)?(?:我|已经|刚|这个|{_APP}){{0,4}}(?:下载(?:完了?|好|安装)?|安装)"
                        rf"(?:完成|好了|了|完)?(?:之?后|以后)?[,。]?(?:双击|点击图标)(?:也|就)?{_OPEN}(?:程序)?"
                        rf"|(?:教程打不开,?)?我?(?:下载)?安装(?:好|完|了)?(?:之?后|以后)[,。]?(?:运行不了|无法运行|启动不了)(?:软件|程序|客户端)", short):
            if previous in _LAUNCH and re.search(r"也|还是|仍然", short):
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
            return Reply("速度澄清", "比如，安装这个 App 时进度条走得慢，请回复「安装慢」。"
                         "已经能打开 App，连接后下载别的文件慢，请回复「连接后慢」。")
        if short in {"安装慢", "安装时慢"}:
            return Reply("下载速度", "请从原网站对应系统的教程进入下载页，用系统浏览器重试。"
                         "有其他网络时可换网对比，使用手机热点会消耗流量。")
        if short == "连接后慢":
            return Reply("线路范围", "请用同一个文件对比两个节点的下载速度，是个别节点慢还是都慢？"
                         "不必发送文件或下载地址。")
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
