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
STAFF_FOLLOW_UP_SECONDS = 3600
STAFF_REQUEST_SECONDS = 24 * 3600
TRANSFER_REQUEST_SECONDS = 72 * 3600
CONTEXT_SECONDS = 600
REPEAT_SECONDS = 120
IMAGE_CONTEXT_SECONDS = 180
BOT_NICKNAME = "智能客服"


def operator_topic(content):
    """Extract only the kind of follow-up expected by staff, never names or values."""
    if not isinstance(content, str):
        return None
    text = compact(content)
    if re.search(r"密码.{0,6}(?:改成|设置成|改为|要什么)|(?:发|给).{0,5}新密码", text):
        return "人工密码核实"
    if re.search(r"(?:已|完成|不用|不能|不支持|无法|不给你|不可以|不需要).{0,4}(?:转移|迁移)|(?:转移|迁移)(?:好|完|了)", text):
        return None
    if re.search(r"(?:注册|帮你|给你|帮您|给您).{0,18}(?:转移|迁移)", text):
        return "人工待迁移"
    if re.search(r"哪个城市|地区吗|校园网|联通|移动吗|电信|运营商|节点|热点|wi-?fi|重新导入|系统代理", text):
        return "人工网络排查"
    if re.search(r"登录|验证|绑定|商店|账号|账户|注册邮箱|下载.{0,9}退出", text):
        return "人工账号排查"
    if re.search(r"试试|再试|重启|截图|客户端|重置", text):
        return "人工已指导"
    return None


def pause_automation(session, operator_text=None):
    session["manualRevision"] = session.get("manualRevision", 0) + 1
    session["manualUntil"] = time.monotonic() + MANUAL_PAUSE_SECONDS
    session.pop("lastAutoReply", None)
    session.pop("lastImageAt", None)
    session["staffTopic"] = operator_topic(operator_text)


def context_topic(now, last_topic, sent, manual_until, staff_topic=None):
    """Timestamps are in seconds. After a pause, retain no customer or operator text."""
    if (staff_topic == "人工密码核实" and manual_until
            and now - manual_until + MANUAL_PAUSE_SECONDS < STAFF_REQUEST_SECONDS
            and last_topic in {None, "问候", "在线咨询"}):
        return staff_topic
    if last_topic and now - sent < CONTEXT_SECONDS:
        return last_topic
    if not last_topic and manual_until and now >= manual_until and staff_topic:
        age = now - manual_until + MANUAL_PAUSE_SECONDS
        limit = TRANSFER_REQUEST_SECONDS if staff_topic == "人工待迁移" else STAFF_REQUEST_SECONDS
        if age < limit:
            return staff_topic
    if manual_until and 0 <= now - manual_until < STAFF_FOLLOW_UP_SECONDS:
        return "人工跟进"
    if last_topic in {"导入失败", "连接故障", "网络中断", "速度与选线", "下载安装", "商店登录", "登录排查", "账号切换", "苹果账号"} and now - sent < STAFF_FOLLOW_UP_SECONDS:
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
    return re.sub(r"\s+", "", text).replace("帳號", "账号").replace("帐号", "账号").replace("登陆", "登录")


DOWNLOAD_ACCOUNT = r"(?:账[号户]和?密码|(?:苹果|美区|apple|appstore|商店|共享|外区|下载)(?:id|账[号户])|账户登录下载)"

# Keep security, order and account-access questions ahead of general tutorial advice.
PRIORITY = (
    ("退款", r"退款|退费|退订|取消订单|退钱|费用退回|麻烦退回",
     "退款或取消订单需要人工核实。请提供购买网站、订单号、付款时间和退款原因。截图请遮挡支付信息，处理结果以对应网站核实为准。"),
    ("登录提醒", r"登录请求|异地登录|信任设备|icloud|(?:账号|账户|id|登录|商店|共享).{0,18}(?:退出不了|退出失败|无法退出|退不出|登出不了|怎么退出|弹窗|一直弹|老是弹)"
     r"|(?:退出不了|无法退出|退不出|一直弹|老是弹|弹窗).{0,12}(?:账号|账户|id|登录|验证)|(?:账号|账户|id).{0,6}退出$",
     "请先确认提示来自 App Store 还是系统设置。不是您本人发起的登录请点“不允许”，不要提供验证码。若只在 App Store 登录过共享账号，请在商店头像页确认已退出。若在系统设置里仍显示该账号，请勿抹掉设备，发打码截图给人工核实。"),
    ("验证码", r"验证码|双重(?:认证|验证)|安全码|两步验证|共享账号需要验证",
     "请问是网站邮箱验证，还是 App Store 登录验证？网站邮件请检查垃圾箱，并使用最近一次收到的邮件。若商店要求验证陌生手机号，请取消操作。请勿发送验证码、密码或完整手机号。"),
    ("下载账号入口", r"(?<!有)(?:没有|没看到|找不到|看不[见到]|不显示|没显示|哪里看|在哪(?!儿?买)|怎么看).{0,10}" + DOWNLOAD_ACCOUNT
     + "|" + DOWNLOAD_ACCOUNT + r".{0,12}(?:(?:在哪|哪里)(?!儿?买)|看不[见到]|找不到|不显示|没显示|没有了)"
     r"|(?:购买|买了|充值|付费|买套餐|开通).{0,18}(?:显示|看[到见]|提供).{0,8}(?:账号|密码|id)|^苹果商店账号[?。!]*$",
     f"如果您找的是下载用的苹果账号，付费开通套餐后，请登录原网站，刷新首页，下拉打开「使用教程」里的 iOS 教程，刷新教程页面即可查看。{UPDATE_NOTICE}已付费仍看不到，请发网站域名和打码后的页面截图，无需重复购买。"),
    ("邀请返佣", r"邀请.{0,16}(?:充值|金额|奖励)|返佣|返现",
     "请在原网站的邀请记录中核对订单状态和结算时间。若已确认金额与可用金额不一致，请发网站名称和打码后的记录截图，工作人员会按该站规则核实。"),
    ("付款未生效", r"[未没不]到[账帐](?!号|户)|重复(?:扣款|付款|支付)|扣[款钱]了"
     r"|(?:付款|付费|支付|续费|续完|充值|充了|交了|已买|买了|购买|缴费).{0,35}"
     r"(?:(?:没有?|未)(?:生效|更新|开通|变化|刷新|显示|自动展期|到账|延长|加上)|还(?:没|未)|依旧|无效|到[账帐](?!号|户)|到期日还是|还是显示)",
     "请先不要重复付款。请用付款时的邮箱登录原网站，核对订单状态、套餐到期日和流量重置日。若已扣款但权益未更新，请发网站域名、订单号、付款时间和金额，方便人工核实。截图请遮挡敏感信息。"),
    ("支付失败", r"(?:支付|付款|下单|扫码支付|续费|支付二维码)(?:页面|账户|显示|二维码|一直|总是|提示|码|也|都){0,4}(?:失败|不了|异常|失效|过期|扫不出|没[用反])"
     r"|(?:无法|不能|付不了).{0,4}(?:支付|付款|款|续费)",
     "请先查看是否已扣款。已扣款请勿再次支付，发订单号和付款时间给人工核实。未扣款可在原网站订单页刷新支付二维码，或用系统浏览器重新打开支付页。仍失败请发打码后的报错截图。"),
    ("订单凭证", r"发票|开票",
     "能否开票需要按购买网站核实。请提供网站名称和订单号，先不要发送身份证件或银行卡信息。"),
    ("套餐迁移", r"转移|迁移|转套餐|换平台|会员.{0,6}导过来",
     "请先不要重复购买。请提供原网站和目标网站的域名、注册邮箱及原订单号，工作人员会核对剩余权益和迁移条件。不同网站的套餐不一定互通。"),
    ("注销", r"注销(?:账号|账户)?|删除(?:账号|账户)",
     "账号注销需要人工核实。请说明注册网站和要注销的账号邮箱，先确认是否仍有未使用的套餐或待处理的订单。请勿发送登录密码。"),
)


PASSWORD = re.compile(r"(?:忘|找回|修改|更改|重置|重制|改一下|改).{0,9}密码|密码.{0,7}(?:忘|重置|修改|改不了|错误|不对|有误)")
STORE = re.compile(r"苹果的?(?:账号|账户|id|商店)|apple|appstore|外区|美区|非国区|海外账[号户]|共享|小火箭")
LOGIN = re.compile(r"登(?:录|入)?(?:不上|不了|不进|失败|不进去)|(?:不能|无法|没办法)登[录入]|被锁|锁定|被禁用|被冻结|账号异常|账号.{0,6}(?:不能用|用不了|不行)")
PAID = re.compile(r"已(?:经)?(?:买|购|付|充|续|缴)|(?:买|购买|付|充|续|交)(?:款|钱|费|值|完|过|套餐)?了|付完|购买后|续费后|还没过期|没到期|未到期")
FOLLOW_UP = re.compile(r"(?:还是|仍然|依然|也|都|试过了[,.，。]?)(?:不行|不可以|不[能好]用|没用|用不了|连不上|登不上|不成功|没反应)|全都试过了")
THANKS = re.compile(r"(?:好[的嘞了]?|嗯|行|收到|知道了|明白了|谢谢[你您]?|多谢|辛苦了|已经好了|解决了|可以了|我试试|我试一下|不用了|[,.。!~])+")


def follow_up(text, topic, recent_image):
    """Use short answers to a previous question without retaining the chat text."""
    short = text.strip("啊呀呢哦。!?,…")
    if recent_image and re.fullmatch(
        r"(?:你好|您好|请问)?(?:这个|这样|是这样吗|就是这样|如图|这是怎么了|这是什么意思|"
        r"这是什么情况|什么情况|这个怎么办|你看下|你看看|怎么回事|显示这个|就显示这样)[?]*|[?]+", text.rstrip("。!")
    ):
        return Reply("截图核实", "已收到截图，我会请工作人员结合前面的消息核实。请勿补发密码、验证码或订阅链接。", handoff=True)

    if topic in {"苹果账号", "下载账号入口", "购买后查看", "开通前查看", "账号切换", "下载方式核对", "商店登录", "账号更新时间"}:
        if re.fullmatch(
            r"(?:那|请问)?(?:苹果账号|苹果id|appleid|账号|密码|它)?(?:每隔?|隔)?(?:多久|多长时间|什么时候|几分钟)"
            r"(?:会|才)?(?:自动)?(?:换|更新|刷新|更换)(?:一次|的|吗)?", short
        ):
            return Reply("账号更新时间", f"{UPDATE_NOTICE}付费开通套餐后，刷新原网站的 iOS 教程页面即可查看最新账号。")
        if re.fullmatch(r"(?:我)?(?:还没|没|还没有|没有)(?:买|购买|开通|付款|付费|支付)?(?:过|套餐|会员)?", short):
            return Reply("开通前查看", f"请先确认套餐支持您的设备。{TUTORIAL_STEPS}{UPDATE_NOTICE}")
        if re.fullmatch(r"(?:我)?(?:已经|刚刚?|已)?(?:买|购买|付费|付款|支付|开通|续费|充值)(?:了|过)?(?:套餐|会员)?了?", short):
            return Reply("购买后查看", f"已付费无需重复购买。请核对登录邮箱和订单邮箱是否一致，再刷新原网站「使用教程」里的 iOS 教程页面。{UPDATE_NOTICE}若订单已生效但仍看不到账号，请发网站域名和打码后的教程截图。")
        if re.search(r"还是没有|还是看不到|仍然没有|还[是]?找不到|刷新.{0,6}(?:没|不)|依然没有", short):
            return Reply("账号入口核实", "请先别重复购买。请发原网站域名和打码后的教程页面截图，工作人员会核对订单生效情况和账号入口。请遮挡账号、密码和订阅地址。", handoff=True)

    if topic in {"支付失败", "付款未生效", "已购买"}:
        if re.fullmatch(r"(?:还)?(?:没|没有|未)扣[款钱]", short):
            return Reply("未扣款", "请在原网站确认订单仍待支付，再从订单详情重新打开支付页面。若后来出现扣款，请停止支付并让人工核实订单。")
        if re.fullmatch(r"(?:我)?(?:已经|已|刚刚?)?(?:扣[款钱]了?|付[款钱]了|付过了)|(?:但|还是|仍然)?(?:没有?|未)(?:更新|生效|到账|开通)", short):
            return Reply("到账核实", "请勿重复支付。请发原网站域名、订单号、支付时间和金额，工作人员会核对订单。支付截图请遮挡姓名、卡号和验证码。", handoff=True)

    if topic in {"验证码", "登录排查", "商店验证提示", "登录异常", "账号确认", "商店退出", "密码查询"}:
        if re.fullmatch(r"(?:是|登录)?(?:官网|网站|邮箱|网页)(?:的|登录|验证|收不到)?", short):
            return Reply("网站登录", "请确认正在使用原注册网站和注册邮箱，检查垃圾邮件。重置密码请使用登录页的「忘记密码」。若收不到邮件，请提供网站域名和操作时间，勿发送密码或验证码。")
        if re.fullmatch(r"(?:是|登录)?(?:苹果|苹果商店|appstore|商店|小火箭)(?:的|登录|验证)?", short):
            return Reply("商店验证", "如果 App Store 要求验证不属于您的手机号，请取消操作，不要向任何人索取或发送验证码。请确认只在商店登录，若仍有提示，请发打码截图供人工核实。")
    if topic in {"连接故障", "导入失败", "速度与选线", "网络中断", "网络切换", "订阅操作", "连接确认"} and re.search(
        r"(?:换过|试过|切过|换了|更新了|重新导入了|试了).{0,12}(?:还是|也|仍然|都)?(?:不行|没用|连不上|超时|失败|用不了)", short
    ):
        return Reply("排查后仍失败", "您已做过排查，请补充设备系统、客户端名称、网络运营商和打码后的报错截图，方便人工继续核实。请遮挡订阅链接和二维码。", handoff=True)
    return None


SECRET_VALUE = re.compile(r"(?:密码|口令|验证码|密钥)(?:[:=]|是|为)+[!-~]{3,}")


def detail_only(text, previous):
    """A contact, order number or pasted secret by itself is not a new question."""
    if SECRET_VALUE.search(text) or (previous == "人工密码核实" and re.fullmatch(r"[!-~]{4,128}", text)):
        return Reply("敏感资料", None, silent=True)
    if re.fullmatch(r"\d{4,}", text):
        return Reply("资料补充", None, silent=True)
    if "@" not in text and "://" not in text:
        return None
    remainder, count = re.subn(r"https?://[!-~]+|[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,253}\.[a-z]{2,}", "", text)
    if count and re.fullmatch(r"[,;:]+[!-~]{4,}", remainder):
        return Reply("敏感资料", None, silent=True)
    if count and re.fullmatch(r"(?:我的?|注册|邮箱|账号|账户|网址|链接|是|为|和|谢谢|[,.:;!。]){0,16}", remainder):
        return Reply("资料补充", None, silent=True)
    return None


def case_follow_up(short, previous, recent_image):
    """Interpret brief answers only in the appropriate conversation."""
    registered = short in {"已注册", "已经注册", "注册完成", "注册成功", "新站注册好了"} or re.fullmatch(
        r"(?:我)?(?:现在|刚刚?|已经|已)?(?:在.{1,12})?(?:重新)?注册(?:成功)?(?:了|过|好啦|好了|啦|guo)"
        r"(?:,?[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})?", short
    )
    if previous in {"人工待迁移", "套餐迁移"} and (registered or short in {"可以了吗", "转好了吗", "已经好了吗"}):
        return Reply("迁移核实", "我会请工作人员核对新站注册和原套餐的迁移进度。先不用再次购买。收到迁移完成的确认后，再按新站教程重新导入订阅。", handoff=True)
    if registered and previous in {"登录排查", "登录异常", "旧站权益", "网站登录", "网页要求登录"}:
        return Reply("重新注册核实", "请核对新注册的网站和原订单所在网站是否一致。新账号不一定能看到原订单。请告诉我两个网站的名称，先不要重复购买，工作人员会核实原套餐。", handoff=True)
    if registered:
        return Reply("注册后确认", "您是首次注册准备使用，还是已按客服指引注册新站、等待转移原套餐？若已有订单，请先不要重复付款。")
    if previous == "人工待迁移" and re.search(r"(?:能|可以)(?:登上|登录|打开|访问).{0,6}(?:网站|网页)", short):
        return Reply("迁移前确认", "请先确认已在工作人员指定的网站完成注册，再在这里留言告知。请等工作人员核对原套餐，无需再次付款。")

    if previous in {"人工网络排查", "连接故障", "网络中断", "网络切换", "速度与选线", "卡", "导入失败"}:
        if re.fullmatch(r"(?:我|我是|我现在在公司是|用的|是)?(?:中国)?(?:移动|联通|电信|广电)(?:的|宽带|网络)?|不是校园网", short):
            return Reply("网络信息补充", "收到网络信息。请只补充还没说过的城市、所选节点和测试结果。如果方便，发一张客户端状态页截图，遮挡订阅地址和二维码。")
        if previous == "人工网络排查" and re.fullmatch(
            r"(?:对|是)?(?:我)?(?:现在)?(?:在|是)?(?:[\u4e00-\u9fff]{2,5}[省市]|湖北|福建(?:福州|厦门)?|厦门|福州)(?:地区|城市里面)?", short
        ):
            return Reply("地区补充", "收到地区信息。请只补充尚未提供的运营商、所用网络和报错提示。无需提供具体住址或 IP。")
        if re.search(r"之前.{0,6}(?:都|还|挺)正常|(?:神魔|什么)都打不开|^搞什么飞机$", short):
            return Reply("网络变化", "请问从什么时候开始异常？请看一下是全部节点都无法访问，还是只有某个应用受影响。告诉我设备系统、网络运营商和测试结果即可。")
        if re.search(r"直连.{0,8}发不出去|(?:hy2?|h2)也一样|(?:校园网|代理).{0,12}都试了", short):
            return Reply("网络复查", "我会请工作人员核对线路。请补充异常开始时间和当前节点名，如果已经发过就不用重发。截图请遮挡订阅信息。", handoff=True)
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
    if previous in {"网站找回", "网站入口", "地区补充"} and re.fullmatch(r"我(?:现在)?在(?:厦门|福州|福建|[\u4e00-\u9fff]{2,5}(?:市|地区))", short):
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
        r"我再试试|是的|对|不是|没有问题|没事了我知道怎么回事了|确实可以了🤭?|这两天没有这个现象了|"
        r"已经解决了信息|好的信息|.{0,24}就可以了,?谢谢|.{0,30}它打开了|.{0,15}没收到了,?谢谢你们", short
    ):
        return Reply("确认或补充", None, silent=True)
    if re.fullmatch(r"hi|hello|在不|有人么+|在不在", short):
        return Reply("在线咨询", "您好，请告诉我使用的网站和遇到的问题。请勿发送密码或验证码。")

    follow = case_follow_up(short, previous, recent_image)
    if follow:
        return follow

    if re.fullmatch(r"(?:我)?还(?:有|剩)\d{1,4}天", short):
        if previous == "续费提醒" and EXPIRY_DISPUTE:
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

    if re.search(
        r"(?:热点|流量|wi-?fi|网络|重启|更新|导入).{0,12}(?:还是|也|都|还)(?:不行|没用|没有用|一样|不可以)|"
        r"(?:换了|试过了|你发的|怎么弄|试了好几次)[,。]?(?:还是|都|也)?(?:不行|没用|没有用)|"
        r"都试过了|每一个都尝试过了|用哪个都不行|热点也试过了,?没有用|还是不可以都用过了", short
    ):
        return Reply("排查后核实", "收到，您已做过尝试。请只补充还没提供的设备系统、客户端名称和打码后的报错截图，工作人员会结合之前的步骤核实。", handoff=True)

    if (recent_image or previous and previous not in {"问候", "在线咨询"}) and re.fullmatch(
        r"(?:也|还|还是|仍然|都|又|换了还是|这样|这个|里面的|你发的|发给我的这个)?(?:不行|不可以|没用|一样|不行了|还是不行|也不行)|"
        r"(?:还有|有)(?:其他|别的)?解决办法(?:么|吗)?|两个都试了|每个都试了|试好几次了|(?:[两一二三四五六七八九十\d]+个)+都不行|"
        r"还是不行辛苦看下|刷新了也这样|不行,应该不是账号的原因", short
    ):
        return Reply("仍未解决", "收到，前面的方法没有解决。请补充卡住的步骤和打码后的提示，工作人员会结合上文继续处理。", handoff=True)

    if recent_image and re.fullmatch(
        r"(?:这个|这样|这个问题|这样的情况|这|这是)?(?:具体)?(?:怎么操作|怎么处理|怎么办|如何解决|什么意思|"
        r"啥情况|怎么弄|怎么回事|什么原因|啥问题)|(?:一直|仍然|就是|就|现在都是)?显示这样|要点哪个|这样对吗|"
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
    if re.fullmatch(r"(?:这个|我的|这个是|是)?(?:账[户号]|登录界面|登录账号问题|账号怎么弄|登录界面一直转圈圈怎么办)|(?:在|是)登录账号问题", short):
        return Reply("账号确认", "您说的是网站注册账号、客户端订阅，还是应用商店登录？请说明卡在哪个页面和具体提示，不要发账号密码或验证码。")
    if re.fullmatch(
        r"(?:我|这个|这样|这个问题|这|这是|这种情况|这样的情况|那|我应该|看看|知道是|看不懂|是)?(?:具体|该|要|应该|到底)?"
        r"(?:怎么办|咋办|怎么弄|怎么操作|如何操作|怎么搞|怎么处理|怎么解决|如何解决|如何使用|怎么回事|什么情况|啥情况|"
        r"什么原因|什么意思|怎么了|为什么|有什么解决办法|怎么会这样|为什么会这样|能解决吗|现在需要做什么|需要做什么|"
        r"咋回事|啥问题|还有办法解决吗|还有其他解决办法|要点哪个|是不是出问题了)(?:一下|下|吗|了|嘛|么|好几天了)?|"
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
    text = compact(content)
    details = detail_only(text, previous_topic)
    if details:
        return details
    if re.search(r"人工|真人|人呢|没人回|有人回复吗|回复.{0,4}慢|回复一下|尽快回复|一个回复也没有", text):
        reply = next((v for k, v in rules.items() if "人工" in k.split("|") and isinstance(v, str)), None)
        return Reply("人工", reply or "已收到您的人工客服请求。请留言说明问题，工作人员看到后会跟进。", handoff=True)

    for topic, pattern, message in PRIORITY:
        if re.search(pattern, text):
            if topic == "付款未生效" and re.search(
                r"(?:苹果账号|苹果id|appleid|共享账号|美区账号|下载账号).{0,5}(?:没|未|不)(?:更新|显示|刷新)", text
            ):
                return Reply("下载账号入口", APPLE_REPLY)
            return Reply(topic, message)

    if PASSWORD.search(text) and not STORE.search(text) and "解压" not in text and "压缩包" not in text:
        return Reply("网站密码", "请在原注册网站的登录页点「忘记密码」，用注册邮箱收取重置邮件。若链接打不开，请将最新邮件中的完整链接复制到系统浏览器打开，并检查垃圾箱。仍有问题请发网站域名和打码截图，请勿发送密码、重置链接或验证码。")

    if len(text) <= 40 and THANKS.fullmatch(text):
        return Reply("确认或致谢", None, silent=True)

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

    if matches_apple_request(text):
        verification = FAQ.get("商店验证提示")
        if verification and verification[0].search(text):
            return verification[1]
        return Reply("苹果账号", APPLE_REPLY)

    paid = bool(PAID.search(text))
    recent_purchase = previous_topic in {"已购买", "购买后查看", "付款未生效"}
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
    if decision.check_renewal and recent_purchase:
        return Reply(decision.topic, decision.content)
    return decision


def account_or_service_reply(text, previous_topic, paid):
    if LOGIN.search(text) or re.search(
        r"(?:共享|外区|海外|商店|提供的).{0,5}(?:账号|账户|id|号).{0,9}(?:密码|失效|异常|错误|不能用|用不了)"
        r"|验证失败|未知错误|(?:账号|账户).{0,6}(?:都不管用|登不進|登录都失败)|id异常", text
    ):
        if STORE.search(text) or re.search(r"商店|提供的|给的|下载|几个账号", text) or previous_topic in {"苹果账号", "商店登录"}:
            return Reply("商店登录", f"若下载账号被锁定或无法登录，请先停止反复尝试。{TUTORIAL_STEPS}{UPDATE_NOTICE}{STORE_SAFETY}")
        return Reply("登录排查", "您登录的是原网站，还是 App Store？网站请核对原注册地址和邮箱，忘记密码可在登录页重置。若提示账号锁定，请发打码后的报错截图，勿发送密码或验证码。")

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
        r"|(?:不能|无法).{0,5}(?:导入|订阅|更新|获取节点)|没(?:有|看到)节点|节点导不进"
        r"|(?:tls|ssl|主机名|url|证书).{0,8}(?:错误|无效|失败)|无效的配置", text
    ):
        return Reply("导入失败", "请先在原购买网站确认套餐已生效，再按对应系统的教程重新复制订阅，在客户端手动导入并更新。若列表仍为空或报错，请切换手机热点测试，并发客户端名称和打码后的错误截图。请勿发送订阅链接或二维码。", check_renewal=not paid)
    if re.search(r"(?:下载|安装|软件|客户端|程序|桌面|app).{0,12}(?:不了|不下|失败|打不开|点不开|无法运行|运行不了|无法启动|拦截|不适配)|无法下载|开发者未验证|老版本", text):
        return Reply("下载安装", "请问是下载失败、安装失败，还是安装后打不开？请发设备系统版本、客户端名称和打码后的报错截图。请从原网站教程选择匹配系统的版本，遇到安全拦截请先核实来源，不要关闭系统防护。")
    if re.search(r"超时|timeout|没(?:有)?网(?:络)?|连接?不上|链接不上|无法连接|不能用|没法用|无法使用|用不了|不好使|全挂|没几个能用|(?:节点|连上|vpn).{0,10}(?:没数字|没反应|打不开|不行|失效|error|加载不出)", text):
        return Reply("连接故障", "请先在客户端更新订阅并测试延迟，选有延迟数值的节点连接。如果全部超时，切换 Wi-Fi 和手机热点各试一次。若仍无法连接，请发设备系统、客户端名称、网络运营商和打码后的节点列表截图。", check_renewal=not paid)
    if re.search(r"如何更新|怎么更新|更新节点|刷新订阅|更新订阅|续费.{0,8}(?:重新下载|导入)", text):
        return Reply("更新订阅", "同一网站续费后，通常可在客户端的订阅或配置列表中找到原订阅，点击更新或刷新，再选择节点连接。若订阅地址已更换，请从原网站重新导入。找不到更新入口请告诉我客户端名称。")
    invitation = FAQ.get("邀请链接")
    if invitation and "邀请链接" in text and re.search(r"怎么使用|如何使用|怎么用|咋用", text) and invitation[0].search(text):
        return invitation[1]
    if re.search(r"怎么使用|如何使用|怎么用|咋用|怎么下载|如何下载|软件下载|教程|(?:买|付|充值|已付|给钱).{0,8}(?:然后呢|下一步|操作|怎么弄|怎么安装|使用方法)", text):
        return Reply("使用教程", "登录原网站后，在首页下拉找到「使用教程」，选对应设备系统下载客户端。套餐生效后，从同一网站导入订阅，更新后选择节点连接。请告诉我使用的设备和卡在哪一步。")
    if re.search(r"如何注册|注册账号|不能注册|创建账[户号]失败", text):
        return Reply("注册", "请用系统浏览器打开要使用的网站，在登录页选择注册，填写可正常收信的邮箱。若无法提交，请发网站域名和打码后的错误截图，请勿发送密码或验证码。")
    if re.search(r"怎么收费|优惠(?:码|券)?|月付还是年付|(?:套餐|会员).{0,15}(?:区别|差异|不同|速率)|买一个月", text):
        return Reply("套餐咨询", "不同网站的套餐周期、流量、速率和优惠规则各不相同。请发网站名称和想了解的套餐名称，方便核实。已购买的套餐周期可以在原网站的订单详情中查看。")
    if paid or re.fullmatch(r"(?:刚刚?|已经|我)?(?:购买|续费|买套餐|充值|付款|缴费)了[呀啊呢的。!]*", text):
        return Reply("已购买", "请先不要重复购买。请在原网站核对订单是否已支付，刷新套餐页面。已生效可按使用教程导入或更新订阅。若仍未更新，请发网站域名和订单号给人工核实。")
    if re.search(r"延迟.{0,4}高|太卡|很卡|卡顿|不稳定|网速慢|太慢|很慢|好慢|选.{0,6}节点|节点.{0,6}(?:选|慢|卡)", text):
        return Reply("速度与选线", "请先更新订阅并测试延迟，优先试几个延迟较低的节点。再分别用 Wi-Fi 和手机热点测试同一个节点。若仍卡顿，请告诉我所在地区、运营商和出现问题的时段，截图请遮挡订阅地址。")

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
