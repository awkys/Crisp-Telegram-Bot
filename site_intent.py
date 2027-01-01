"""Recognize requests for our site's address, independently of site selection."""

import re
from unicodedata import normalize


_TRADITIONAL = str.maketrans(
    "網頁進開訪問點發給無舊鏈壞還換過試們個這裡電腦請現機連雲貓靈備戶應該訂閱驗證碼帳號轉",
    "网页进开访问点发给无旧链坏还换过试们个这里电脑请现机连云猫灵备户应该订阅验证码账号转",
)
_OTHER_TASK = re.compile(
    r"密码|验证码|订阅|教程|支付|付款|收款|扣款|退款|发票|订单|重置|二维码|邀请|注册失败|"
    r"登(?:录|陆|入)?(?:不|失败|错误|异常)|无法登|账号|账户|邮箱|转人工|转真人|"
    r"如果|假如|要是|万一|会不会|不是|并非|不用发|不要发|无需|还没试|没试过|"
    r"解决了|已解决|好了|恢复了|正常了|可以了|能用了|(?:已经|现在|成功)(?:正常)?(?:打开|访问|进去)|"
    r"(?:能|可以)(?:打开|访问|进去)了"
)
_NETWORK = re.compile(
    r"(?:所有|全部|任何|其他|其它|别的|海外|国外|外国|很多|多个|各种|第三方)(?:的|个)?网[站页]|"
    r"连(?:接|上)(?:了|后|成功|上了|但是|却|也)|(?<!备用)网站都打不开|节点|(?<!备用)线路|代理|vpn|翻墙|"
    r"谷歌|google|百度|油管|youtube|推特|twitter|facebook|chatgpt|openai|抖音|小红书|"
    r"淘宝|京东|拼多多|亚马逊|学校|商户|公司官网|苹果官网|netflix|instagram|telegram|tiktok|"
    r"(?:用|开启|打开|连上?)(?:的|了)?(?:小火箭(?:app)?|shadowrocket)(?:[,。!?]|连接)"
)
# Match the whole clause. In particular, never take an arbitrary prefix in
# “某某网站打不开” as evidence that the visitor is asking for our own website.
_DEVICE = r"(?:电脑|手机|平板|苹果电脑|苹果手机|安卓|pc|mac|windows|win(?:10|11)|ios|iphone|浏览器|safari|chrome|edge)"
_CONTEXT = (
    r"(?:你好|您好|请(?:问(?:一下)?)?|客服|我(?:这边?)?|主要|现在|今天|刚刚|突然|一直|好像|为什么|为啥|怎么|但是?|"
    rf"在|用|的|上|里|端|点击?|{_DEVICE}){{0,10}}"
)
_OWNER = r"(?:你们|您们|咱们|你家|你|兔子(?:冲浪)?|bunsurf|云猫|萌猫|灵溪|小火箭)(?:加速器)?的?"
_ADDRESS = r"(?:官网|网站|站点|导航(?:站|页(?:面)?)|用户中心|网址|域名|新站|旧站|老站|主站|主页(?:面)?|登[录陆]页(?:面)?)(?:首页|入口|网址|地址|链接|域名)?"
_BACKUP = r"备用(?:入口|站点|网址|地址|域名|网站|链接)"
_SITE = (
    rf"(?:(?:{_OWNER})?(?:(?:这|那)个|此|该|最新|之前|原来|原|旧|新|老|官方|备用|购买|注册|登录){{0,2}}的?"
    rf"{_ADDRESS}|{_OWNER}网页|(?:{_OWNER})?{_BACKUP})"
)
_ROCKET_SITE = re.compile(rf"(?=小火箭){_SITE}|小火箭的?(?:最新|官方|备用)的?地址")
_FAILURE = (
    r"(?:打不开|打开不了|没法打开|无法打开|不能打开|打开失败|进不去|上不去|进不了|无法进入|"
    r"点不开|点不进|无法访问|访问不了|访问失败|不能访问|访问不到|无法搜到|加载不出来|失效|过期|"
    r"无法连接|连接不上|连接超时|连接失败|被屏蔽|被封|被墙)"
)
_STILL = r"(?:还是|仍然|仍|依旧|依然|也|又|还|一样|都)"
_TAIL = r"(?:了|啊|呀|呢|嘛|吗|咋办|怎么办|怎么回事|为什么|什么原因|怎么解决|可以去哪里找你们){0,4}"
_ALTERNATES = r"(?:和|跟|及|还有|还要|加上)(?:一|两|二|三|几|[1-9])?个?备用(?:路线|线路|网址|域名|站点|地址|入口|网站|链接)?"
_ALL_FAILED = re.compile(
    rf"{_CONTEXT}(?:{_OWNER})?(?:(?:官方)?(?:主站|官网|网站){_ALTERNATES}|"
    rf"(?:官方)?(?:主站|官网){_FAILURE}了?(?:{_BACKUP}|备用)|"
    rf"(?:{_BACKUP}|备用)的?(?:和|跟|及)(?:官方)?(?:主站|官网)|(?:网站)?主备(?:入口|地址|网址)?)"
    rf"(?:好像|现在|已经)?(?:全|都|也)(?:试过了?(?:都|还是)?)?(?:{_FAILURE}|不行){_TAIL}"
)
_INTERMITTENT = r"都?有的?时候?(?:可以|能)(?:用|打开|进去)有的?时候?(?:不行|不可以|用不了|打不开|进不去)"
_BLOCKED = re.compile(
    rf"{_CONTEXT}(?:{_SITE}(?:{_ALTERNATES})?{_CONTEXT}(?:{_STILL}|显示|提示){{0,3}}{_FAILURE}"
    rf"|{_SITE}{_INTERMITTENT}"
    rf"|(?:打开{_SITE})?(?:显示|提示)?(?:{_STILL})?{_FAILURE}{_SITE}"
    rf"|打开{_SITE}(?:一直)?(?:没反应|转圈|空白|白屏|加载不出来)){_TAIL}"
    rf"(?:我这边?点[哪那]个都{_FAILURE}了?)?"
)
_REQUEST = re.compile(
    rf"{_CONTEXT}(?:(?:能不能|可以|麻烦|帮忙|能否|再|把|给|发|下|一下|一个|个|我|提供|有没有|有){{1,8}}{_SITE}"
    rf"(?:(?:发|给我)(?:我|给我|一下|下){{1,3}})?"
    rf"|{_SITE}(?:是?多少|是?什么|是?啥|是哪[个里]|在哪[里儿]?|怎么进|怎么找|怎么打开|换了吗|有吗|"
    rf"发(?:我|给我|一下|下){{1,3}}|给我(?:发一下|发下|一下|一个)?|找不到|忘记了?|忘了)"
    rf"|(?:兔子(?:冲浪)?|bunsurf|云猫|萌猫|灵溪)的?链接(?:发给?我|给我)(?:一下|一个|下|个)?"
    rf"|(?:忘了|忘记了?|不记得|找不到|搜不到){_SITE}"
    rf"|(?:{_OWNER})?(?:最新|现在|新|备用|官方)?的?(?:官网|网址|域名|网站地址)(?:地址|网址|链接)?"
    rf"|(?:{_OWNER})?(?:(?:最新|备用|官方)的?地址|{_BACKUP})"
    rf"|(?:可以|能不能|麻烦)?(?:再|帮我|给我)?换(?:一|另一个)?个?(?:网址|地址|入口|域名))"
    rf"(?:了|吗|呢|啊|呀|谢谢|可以吗|请问){{0,3}}"
)
_RETRY = re.compile(
    rf"{_CONTEXT}(?:(?:刚才|刚刚)?(?:你们?|您)?(?:刚|刚才)?发(?:来|给我)?的|这[个条]|那[个条]|新发的)?"
    rf"(?:{_SITE}|(?:(?:最新|备用|新)的?)?(?:链接|地址)|新的?连接|备用(?:入口)?|页面|网页)?(?:我|已经|又|也|好像)?"
    rf"(?:(?:换|切换|试|用|复制|打开)(?:了|过|到|成|过了)?"
    rf"(?:别的|其他|其它|一个|个|另一个|系统|手机)?(?:手机流量|热点|流量|网络|wi-?fi|chrome|safari|{_DEVICE})?"
    rf"(?:试过|试了)?了?(?:之后|后)?)?"
    rf"(?:{_STILL}){{0,3}}(?:显示|提示)?(?:{_FAILURE}(?:{_SITE})?|不行|没用|没反应|不可以){_TAIL}"
)
_ATTEMPT = re.compile(r"还是|依旧|依然|仍|也|又|还|一样|都|换|试|复制|用了|发的|发来的|发给我的|这[个条]|那[个条]|主站|备用")
_SHARED_LINK = (r"(?:(?:刚才|刚刚)?(?:你们?|您|客服)(?:刚才|刚)?(?:给我发来?|发给我|发来?|给我)的"
                r"(?:这[个条])?(?:链接|网址|网站|官网|站点)|新的?[链连]接|这[个条]链接)")
_LINK_PROBLEM = re.compile(
    rf"{_CONTEXT}(?:{_FAILURE}{_SHARED_LINK}|{_SHARED_LINK}{_CONTEXT}(?:{_STILL}){{0,3}}(?:显示|提示)?{_FAILURE}){_TAIL}"
)
_UNNAMED_PAGE = r"(?:(?:这|那)个|该|此)?网[站页址]"
_UNNAMED_FAILURE = re.compile(
    rf"{_CONTEXT}(?:{_UNNAMED_PAGE}{_CONTEXT}(?:{_STILL}|显示|提示){{0,3}}{_FAILURE}"
    rf"|(?:{_STILL})?{_FAILURE}{_UNNAMED_PAGE}){_TAIL}"
)


def site_text(content):
    """Interpret intent and brand names in the same script."""
    return normalize("NFKC", content).casefold().translate(_TRADITIONAL)


def _clauses(content):
    # A short address enquiry or a failed retry fits in one or two sentences.
    # Long transcripts and pasted diagnostics cannot reliably establish scope.
    if not isinstance(content, str) or len(content) > 512:
        return ()
    text = site_text(content)
    # Two site clauses can be separated by a space as well as a line break.
    text = re.sub(r"(?<=给我一个)\s+(?=我的?(?:电脑|手机|平板))", ",", text)
    text = re.sub(r"\s+", "", text.replace("\n", ","))
    # A request for a direct login address can specify a network constraint.
    text = re.sub(r"(?:不用|无需|不需要)(?:翻墙|vpn)也?(?:能|可以)(?:登[录陆]|访问|打开)的(?=网址|官网|网站)", "", text)
    if _OTHER_TASK.search(text) or _NETWORK.search(text):
        return ()
    return re.split(r"[,。!?:;…]+", re.sub(r",(?=有的?时)", "", text))


def wants_site_address(content: str) -> bool:
    """A site is inaccessible or the customer is asking for its current address."""
    return any(_BLOCKED.fullmatch(part) or _REQUEST.fullmatch(part) for part in _clauses(content))


def mentions_rocket_site(text: str) -> bool:
    """The app and one site share a name. Only a site phrase selects this brand."""
    return bool(_ROCKET_SITE.search(text))


def wants_backup(content: str) -> bool:
    """Distinguish an explicit request from reports that a backup failed."""
    return any(("备用" in part or "换" in part and "换了吗" not in part) and _REQUEST.fullmatch(part)
               for part in _clauses(content))


def site_access_failed(content: str) -> bool:
    return any(_BLOCKED.fullmatch(part) for part in _clauses(content))


def unnamed_page_failed(content: str) -> bool:
    """After an app issue, an unnamed web page may belong to that app."""
    return bool(_UNNAMED_FAILURE.fullmatch("".join(_clauses(content))))


def all_addresses_failed(content: str) -> bool:
    text = "".join(_clauses(content))
    return not text.endswith("吗") and bool(_ALL_FAILED.fullmatch(text))


def shared_link_failed(content: str) -> bool:
    """A previously shared link may be a tutorial, installer, or portal."""
    return bool(_LINK_PROBLEM.fullmatch("".join(_clauses(content))))


def site_retry_failed(content: str) -> bool:
    """Only call after delivering a site address. An unchanged question is not a retry."""
    parts = _clauses(content)
    text = "".join(parts)
    if re.search(r"客户端|app|软件|不能用|还没|没有试|要不要|是否|不行吗|打不开吗", text):
        return False
    if len(parts) > 1 and _BLOCKED.fullmatch(parts[0]) and _ATTEMPT.search("".join(parts[1:])):
        # "官网打不开，换了浏览器还是不行" names the site and then the failed test.
        text = "".join(parts[1:])
    return bool(_RETRY.fullmatch(text) and (_ATTEMPT.search(text) or re.fullmatch(_FAILURE + _TAIL, text)))
