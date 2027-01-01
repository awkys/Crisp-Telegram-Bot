"""Select a customer portal from a fixed set of public navigation pages.

Conversation data only selects a site. Neither the address fetched by the bot
nor a link sent to a visitor is ever copied from the conversation.
"""

import re
import threading
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import urlsplit

import requests

from site_intent import (
    all_addresses_failed, mentions_rocket_site, shared_link_failed, site_access_failed, site_retry_failed, site_text,
    unnamed_page_failed, wants_backup, wants_site_address,
)
from support import CONTEXT_SECONDS, REPEAT_SECONDS, Reply, compact, migration_follow_up, record_handoff


@dataclass(frozen=True)
class Site:
    label: str
    page: str
    portals: tuple
    aliases: tuple = ()


# Published navigation buttons, in the order verified on 2026-12-31. A change
# of order or removal takes effect on refresh. New destinations require review.
SITES = {
    "bun": Site("兔子冲浪", "https://bnsrf.com/", (
        "https://zt.vcyt.lol/", "https://bun.yuncat.online/", "https://bun.cnx2025.xyz/",
    ), ("www.bnsrf.com", "zt.bunsurf.store", "bun.cetkny.store")),
    "ym": Site("云猫", "https://ym.bnsrf.com/", (
        "https://ym.ivpky.app/portalym", "https://yun.vcyt.lol/portalym", "https://ym.mmycn.site/portalym",
    ), ("ym.entyc.top", "ym.cetkny.store", "yun.cny2025.store")),
    "mm": Site("萌猫", "https://mm.bnsrf.com/", (
        "https://meng.serty.app/portalmm", "https://mm.ivpky.app/portalmm", "https://meng.vcyt.lol/portalmm",
    ), ("mm.entyc.top", "meng.mmycn.site")),
    "nx": Site("灵溪", "https://nx.bnsrf.com/", (
        "https://nx.ivpky.app/portalnx", "https://ling.serty.app/portalnx", "https://ling.mmycn.site/portalnx",
    ), ("nx.entyc.top", "un.nxske.com")),
    "xhj": Site("小火箭", "https://xhj.bnsrf.com/", (
        "https://xhj2.ivpky.app/portalxhj", "https://xiao2.serty.app/", "https://xiao.mmycn.site/portalxhj",
    ), ("xhj.entyc.top", "xhj.ivpky.app", "xhj.cetkny.store", "xiao.serky.top")),
}
_HOSTS = {host: key for key, site in SITES.items()
          for host in (urlsplit(site.page).hostname, *site.aliases, *(urlsplit(u).hostname for u in site.portals))}
_NAMES = {site.label: key for key, site in SITES.items()}
_NAMES.update({"兔子": "bun", "bunsurf": "bun", "云猫加速器": "ym", "萌猫加速器": "mm", "灵溪加速器": "nx"})
_LABEL = "(?:" + "|".join(map(re.escape, _NAMES)) + ")"
_SITE_PAIR = re.compile(rf"(?:原来|之前|原站|旧站)?是?({_LABEL})(?:和|跟|、|,?现在是|,?变成了?)({_LABEL})")


def distinct_sites(text):
    """Recognize two known brands without treating either as the purchase site."""
    pair = _SITE_PAIR.fullmatch(text)
    return bool(pair and _NAMES[pair[1]] != _NAMES[pair[2]])


_ASK = Reply("确认网站", "您要打开的是兔子冲浪、云猫、萌猫、灵溪还是小火箭的网站？"
             "可在另一台设备的首页或注册邮件里查看站点名称。只回复名称即可，我会发对应的用户中心地址。"
             "请不要发送密码或订阅链接。")
_ASK_APP = Reply("确认网站", "您说的是小火箭网站还是小火箭 App？如果是网站，请回复站点全名。"
                 "如果是 App，请告诉我卡在哪一步。")
_REVIEW = Reply("网站访问核实", "先不用反复尝试。工作人员会核实该站点的访问情况。"
                "请只补充浏览器显示的错误和所用网络，截图请遮挡账号和链接参数。", handoff=True)
_APP = re.compile(r"(?:我|我的|打开|用|这个|那个|的|兔子冲浪|兔子|bunsurf|云猫|萌猫|灵溪){0,5}"
                  r"(?:app|客户端|软件)(?:也|还|现在|一直|都|还是){0,3}"
                  r"(?:连接?不上|无法连接|用不了|打不开|无法使用)[了啊呀。!?]*")
_BRAND = r"(?:兔子冲浪|兔子|bunsurf|云猫|萌猫|灵溪|小火箭)"
_SITE_ANSWER = re.compile(rf"(?:不是{_BRAND}的?[,。]?)?(?:我|是|用的|买的|说的|问的|指的|之前|那个|这个|网站|站点|的){{0,6}}"
                          rf"({_BRAND})(?:加速器|网站|的)?[。!?,啊呀]*")
_UNKNOWN_SITE = re.compile(r"(?:我|也|都|已经|网站|网址|名字|站名|域名){0,4}"
                           r"(?:不知道|不清楚|忘记?|不记得|记不清|找不到|没有记录)(?:了|啊|呀|是哪个|哪个网站)*[。!?,]*")
_BROWSER_BLOCK = re.compile(r"(?:(?:你好|您好)[,。]?)?(?:我的?)?(?:电脑|手机)?浏览器(?:提示|显示)?(?:拦截|屏蔽|阻止)了?(?:这[些个])?网页"
                            r"(?:[,。]?(?:怎么办|怎么解决)啊?)?[。!?]*")
_DOMAIN = re.compile(r"://|[a-z0-9-]+\.[a-z0-9-]+")
_PUBLIC_URL = re.compile(r"(?:https?://)?((?:[a-z0-9-]+\.)+[a-z0-9-]+)(/[a-z0-9/_-]*)?")
_HOST_ANSWER = re.compile(r"(?:我|是|用的|这个|之前|原来|原|旧|的|网址|地址|域名|网站){0,7}")
# A pasted URL can point out a page without requesting a portal. Treat the
# suffix as opaque and never pass this match to public-address selection.
_APP_SITE_REFERENCE = re.compile(r"https?://([a-z0-9.-]+)(?:[/#][a-z0-9._/#~-]*)?[\s,。]*这个网站[。!?]*")


def site_for_url(value):
    """Match the exact hostname only. Never retain a page path, query, or fragment."""
    if not isinstance(value, str) or not value or re.search(r"[\s\\]", value):
        return None
    try:
        u = urlsplit(value if "://" in value else "https://" + value)
        if u.scheme not in ("http", "https") or u.username is not None or u.port not in (None, 80, 443):
            return None
        return _HOSTS.get(u.hostname)
    except ValueError:
        return None


def _public_addresses(text):
    """Extract approved site keys and their pinned portal URLs, never visitor text.

    Evaluate entire ASCII tokens, so a query, foreign host, userinfo, etc.
    cannot be mistaken for a known site. A familiar login or retired portal
    path can identify a brand without becoming a destination.
    """
    addresses = []
    for token in re.findall(r"[!-~]+", text):
        if not _DOMAIN.search(token):
            continue
        match = _PUBLIC_URL.fullmatch(token.strip("(:,!;)"))
        if not match or not (key := site_for_url(match[1])):
            return None
        portals = SITES[key].portals
        path = (match[2] or "").rstrip("/")
        if path and path not in {"/auth/login", "/auth/register", *(urlsplit(u).path for u in portals)}:
            return None
        url = next((u for u in portals if urlsplit(u).hostname == match[1]), None)
        addresses.append((key, url))
        text = text.replace(token, ",")
    return text, addresses


def source_site(*records):
    """Crisp page records, last_page, or a site marker supplied by the chat widget."""
    for record in records:
        if not isinstance(record, dict):
            continue
        page, data = record.get("last_page"), record.get("data")
        for value in (record.get("page_url"), page.get("page_url") if isinstance(page, dict) else page,
                      data.get("support_site_host") if isinstance(data, dict) else None):
            key = site_for_url(value)
            if key:
                return key
    return None


def profile_site(info):
    """Only an unambiguous match to the contact already known to Crisp."""
    email = info.get("contact_email")
    profiles = info.get("db_profiles") or []
    if not email or len(profiles) != 1 or email != info.get("email"):
        return None
    profile = profiles[0]
    if str(profile.get("email") or "").strip().lower() != email:
        return None
    label = compact(str(profile.get("site") or ""))
    host = site_for_url(profile.get("website_url"))
    key = _NAMES.get(label) or (label if label in SITES else None)
    return None if host and key and host != key else host or key


class _Buttons(HTMLParser):
    def __init__(self, site):
        super().__init__()
        self.allowed = {url.rstrip("/"): url for url in site.portals}
        self.links = []
        self.primary = None
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        link = self.allowed.get((attrs.get("href") or "").rstrip("/"))
        self.anchor = (link, "primary" in classes, [])

    def handle_data(self, text):
        if self.anchor:
            self.anchor[2].append(text)

    def handle_endtag(self, tag):
        if tag != "a" or not self.anchor:
            return
        link, primary, parts = self.anchor
        self.anchor = None
        label = compact("".join(parts))
        if primary or "官方主站" in label:
            self.primary = link
        elif not re.search(r"备用(?:线路|路线|入口)", label):
            return
        if link and link not in self.links:
            self.links.append(link)


def published_links(key, html):
    buttons = _Buttons(SITES[key])
    buttons.feed(html)
    buttons.close()
    if not buttons.primary:
        return ()
    return (buttons.primary,) + tuple(url for url in buttons.links if url != buttons.primary)


_cache = {}
_locks = {key: threading.Lock() for key in SITES}


def live_links(key):
    """Fetch only the public root. No Crisp credentials, cookies or customer URLs."""
    site = SITES[key]
    with _locks[key]:
        now = time.monotonic()
        deadline, links = _cache.get(key, (0, site.portals))
        if now < deadline:
            return links
        try:
            with requests.get(site.page, timeout=(2, 3), allow_redirects=False, stream=True) as response:
                if response.status_code == 200:
                    data = bytearray()
                    for chunk in response.iter_content(16384):
                        data.extend(chunk)
                        if len(data) > 256 * 1024:
                            break
                    links = published_links(key, data.decode("utf-8")) if len(data) <= 256 * 1024 else ()
                elif response.status_code < 500:
                    links = ()
                else:
                    raise requests.RequestException()
        except requests.RequestException:
            # Only a transport failure may reuse the previously verified list.
            _cache[key] = (now + 30, links)
            return links
        except (UnicodeError, ValueError, AssertionError):
            links = ()
        _cache[key] = (now + 300, links)
        return links


@dataclass(frozen=True)
class EntryReply(Reply):
    site: str = ""
    sent: tuple = ()


# An empty entry records only the request for a backup during clarification.
_ASK_BACKUP = EntryReply("确认网站", "您要哪个站点的备用入口？请回复兔子冲浪、云猫、萌猫、灵溪或小火箭。"
                         "不用发送密码或订阅链接。")


@dataclass(frozen=True)
class EntryRequest:
    site: Optional[str]
    sent: tuple = ()
    retry: bool = False
    app: bool = False
    ambiguous: bool = False
    backup: bool = False

    def render(self, source=None, *, lookup=None):
        """Pure replay uses the published snapshot. Online delivery passes live_links."""
        key = self.site or source
        if self.ambiguous or key not in SITES:
            return _ASK_BACKUP if self.backup else _ASK
        site = SITES[key]
        if self.retry and len(self.sent) >= 2:
            return _REVIEW
        if self.sent and self.app and not self.retry:
            return EntryReply("入口与客户端", "浏览器能打开刚才的用户中心吗？如果能打开，"
                              "请告诉我 App 是登录失败、没有节点，还是选好节点后连不上。"
                              "如果网站也打不开，请回复「网站还是打不开」。", site=key, sent=self.sent)
        links = lookup(key) if lookup else site.portals
        if not links:
            return Reply("网站入口核实", f"暂时无法确认{site.label}的用户中心地址。请先查看官方导航页 {site.page} "
                         "的「官方主站」，工作人员会核实最新入口。", handoff=True)
        candidates = links[1:] if self.backup else links
        # A repeated request is not evidence that the last address failed.
        if not self.retry and self.sent and self.sent[-1] in candidates:
            url = self.sent[-1]
        else:
            url = next((u for u in candidates if u not in self.sent), None)
        if not url:
            return _REVIEW
        sent = self.sent if url in self.sent else (*self.sent, url)
        backup = url != links[0]
        label = "备用入口" if backup else "用户中心"
        message = f"{site.label}{label}地址是\n{url}\n请复制到系统浏览器打开。"
        if self.app:
            message += "如果网站能打开但 App 连不上，请告诉我卡在登录还是连接节点。"
        return EntryReply("网站备用入口" if backup else "网站主站", message, site=key, sent=sent)


_STAFF_ENTRY_SECONDS = 6 * 3600


def active_staff_portal(session, now):
    prior = session.get("staffPortal")
    if prior and 0 <= now - prior[2] < _STAFF_ENTRY_SECONDS:
        return prior


def staff_portal_after(session, text, now):
    """A staff link can identify a brand. A retired URL is never a destination."""
    if not isinstance(text, str):
        return
    link = text.strip()
    key = site_for_url(link)
    if key and link.startswith("https://"):
        parsed = urlsplit(link)
        # Historical registration links often have a fragment. Store only
        # an allowlisted site key and portal index, never the suffix.
        if parsed.query or parsed.path.rstrip("/") not in {
            "", "/auth/login", "/auth/register", *(urlsplit(url).path.rstrip("/") for url in SITES[key].portals)
        }:
            return None
        index = next((i for i, url in enumerate(SITES[key].portals)
                      if parsed.hostname == urlsplit(url).hostname), None)
        return key, index, now
    # A registration instruction can follow a standalone address. Do not
    # extend the link's age, or carry it through another destination or task.
    if re.search(r"注册|转移|迁移", text) and re.fullmatch(
        r"(?:你好|您好|请|你|您|去|到|在|这个|这里|网站|注册|一下|后|我|给|帮|为|转移|迁移|套餐|会员|[,。!]){2,24}",
        compact(text)
    ):
        return active_staff_portal(session, now)
    if re.fullmatch(r"(?:你|您|你好|您好|,){0,3}(?:是|的|在)?(?:哪个城市|哪个地区|福建地区吗)[?。]*", compact(text)):
        return active_staff_portal(session, now)


def record_operator(session, text, now):
    portal = staff_portal_after(session, text, now)
    record_handoff(session, text, now)
    if portal:
        session["staffPortal"] = portal


def _registration_at_portal(normalized, key):
    """Only a completed registration at the referred site can advance a transfer."""
    if "注册" not in normalized or "?" in normalized:
        return None
    # A standalone contact may follow the public address. Do not strip userinfo
    # or anything embedded in the URL before checking it against the allowlist.
    without_email = re.sub(r"(?<=[\s,。])(?:邮箱[:为是]?)?[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,253}\.[a-z]{2,}[。!]*\s*$",
                           "", normalized)
    parsed = _public_addresses(without_email)
    if not parsed:
        return None
    rest, addresses = parsed
    if len(addresses) != 1 or addresses[0][0] != key:
        return None
    # A comma is the placeholder inserted for the checked URL. Accept
    # "我在 <URL> 注册了", not arbitrary phrases such as "在 <URL> 谁注册了".
    confirmation = compact(rest).strip(",。!")
    confirmation = re.sub(r"^我?(已经|刚刚?|已)?(?:在,+)?", r"\1", confirmation)
    return migration_follow_up(confirmation) if "在" not in confirmation else None


def entry_request(content, decision, memory, now, *, staff_portal=None, pending_transfer=False):
    """Decide only after merging, privacy checks and any resolution boundary."""
    if len(content) > 512 or decision.topic == "敏感资料":
        return None
    normalized = site_text(content)
    text = compact(normalized)
    recent = memory and 0 <= now - memory.at < CONTEXT_SECONDS
    pending = recent and memory.step == "确认网站"
    previous = memory.entry if recent and not pending else None
    if decision.handoff and decision.topic not in {"仍未解决", "跟进核实", "排查后核实"}:
        return None
    if staff_portal and not 0 <= now - staff_portal[2] < _STAFF_ENTRY_SECONDS:
        staff_portal = None
    if pending_transfer and staff_portal and not decision.handoff and not decision.silent:
        transfer = _registration_at_portal(normalized, staff_portal[0])
        if transfer:
            return transfer
    if re.search(r"密码|验证码|付款|支付|退款|订阅|订单|教程|邮箱|注销|人工|@", text):
        return None
    clarifying = recent and memory.step == "入口确认" and not previous
    if recent and not decision.silent and not decision.handoff:
        if (memory.step in {"应用访问", "网页访问排查"} or clarifying) and unnamed_page_failed(normalized):
            return Reply("入口确认", "打不开的是第三方网站，还是本站用户中心？若是本站，请回复站点名称。"
                         "若是第三方网站，请告诉我其他网页能否打开和浏览器的报错，不必发送完整网址。")
        if clarifying and re.fullmatch(r"(?:是|就是)?(?:第三方|chatgpt|gpt|google|谷歌|youtube|油管|openai|claude|gemini)"
                                      r"(?:的?网站|网页|应用)?[。!]*", text):
            return Reply("网页访问排查", "请确认其他网站能否正常打开。若只有这个网站异常，请告诉我客户端的连接状态"
                         "及浏览器显示的错误，截图请遮挡账号和网址参数。")
        if clarifying and re.fullmatch(r"(?:是|就是)?(?:本站(?:用户中心)?|用户中心|你们的?(?:网站|用户中心))[。!]*", text):
            return EntryRequest(None)
        if memory.step == "应用访问":
            reference = _APP_SITE_REFERENCE.fullmatch(normalized.strip())
            if reference and reference[1] in _HOSTS:
                return Reply("入口确认", "您是无法登录本站用户中心，还是登录第三方应用时遇到问题？"
                             "请只说明出错的页面和提示内容，不用发完整链接、密码或验证码。")
    addresses = []
    if _DOMAIN.search(normalized):
        parsed = _public_addresses(normalized)
        if not parsed:
            return None
        normalized, addresses = parsed
        text = compact(normalized).strip(",。!;:")
    # A bare approved URL can be a clarification even when classified as
    # supplemental detail. No other silent decision should be overridden.
    identified = bool((pending or previous) and addresses and _HOST_ANSWER.fullmatch(text))
    if decision.silent and not (identified and decision.topic == "资料补充"):
        return None
    if pending and _UNKNOWN_SITE.fullmatch(text):
        return Reply("原站核实", "可以先在注册邮件或付款记录里找网站名称。仍不确定时，请告诉我还记得的应用名称"
                     "和大致购买日期，工作人员会协助核实入口。请勿发送付款凭证或密码。", handoff=True)
    if (pending or previous) and re.fullmatch(r"(?:我的?|在)?(?:另外|另|其他)一?(?:个|台|部)?(?:手机|电脑|平板)(?:也)?(?:进不去|打不开)[了啊。!?]*", text):
        if previous:
            return EntryRequest(previous[0], previous[1], retry=True)
        if now - memory.at < REPEAT_SECONDS:
            return _ASK
        return Reply("确认网站", "请在能打开的设备上看一下首页的站点名称，回复名称即可。"
                     "我会发对应的用户中心地址，另一台设备可以用系统浏览器打开。")
    if previous and re.fullmatch(r"我?(?:找不到|没找到|看不见)了?[。!?]*", text):
        return EntryReply("入口确认", "是刚发的用户中心无法打开，还是登录后找不到原来的套餐？"
                          "如果是套餐问题，请先不要重复购买，告诉我原购买网站即可。",
                          site=previous[0], sent=previous[1])
    if not decision.handoff and _BROWSER_BLOCK.fullmatch(text):
        return Reply("确认网站", "浏览器拦截的是网页还是文件下载？如果是官网，请回复站点名称。"
                     "如果是下载，请告诉我浏览器显示的提示，先不要关闭安全防护。")
    if all_addresses_failed(normalized):
        return _REVIEW
    if (pending or previous or clarifying) and (named := _SITE_ANSWER.fullmatch(text)):
        key = _NAMES[named[1]]
        if key == "xhj" and (previous or clarifying) and not (addresses or re.search(r"网站|站点", text)):
            return _ASK_APP
        if any(site != key for site, _ in addresses):
            return EntryRequest(None, ambiguous=True)
        sent = previous[1] if previous and previous[0] == key else ()
        return EntryRequest(key, sent, backup=bool(pending and memory.entry))
    if previous and re.fullmatch(rf"不是{_BRAND}的?[。!,]*", text):
        return EntryRequest(None, ambiguous=True)

    app = bool(_APP.fullmatch(text))
    wants = wants_site_address(normalized)
    if wants:
        app = any(_APP.fullmatch(part) for part in re.split(r"[,。!?:;]+", compact(normalized.replace("\n", ","))))
    shared = shared_link_failed(normalized)
    if staff_portal and not (previous or pending or addresses or decision.handoff):
        key, index, _ = staff_portal
        if ((shared or site_access_failed(normalized) and re.search(r"这[个条]|刚发|发给我|(?<!最)新的?(?:网?站|网址|官网)", text))
                and not any(name in text for name in _NAMES)):
            if index is None:
                return EntryRequest(key)
            return EntryRequest(key, (SITES[key].portals[index],), retry=True)
    if shared and not (addresses or previous or decision.handoff) and (
            not recent or memory.step in {None, "网站入口", "网站找回", "确认网站"}):
        return Reply("确认网站", "打不开的是官网、教程页面，还是下载链接？如果是官网，请回复站点名称。"
                     "其他情况请告诉我页面提示，不用发送完整链接。")
    attempted = bool((addresses or previous) and (shared or site_retry_failed(normalized)))
    failed = bool(addresses and (attempted or site_access_failed(normalized)))
    retry = bool(previous and attempted)
    backup = bool(pending and memory.entry or wants and wants_backup(normalized))
    if previous and memory.step == "入口确认" and site_access_failed(normalized):
        retry = True
    if previous and memory.step == "入口与客户端":
        if not re.search(r"网站|网址|入口|官网|主站|备用", text):
            retry = False
        elif wants and re.search(r"打不开|进不去|无法访问", text):
            retry = True
    if decision.handoff and not (retry or failed) and not (wants and "\n" in content and not previous):
        return None
    if not (wants or failed or retry or identified or (pending or previous) and app):
        return None
    # Shadowrocket is also an app. Only a site name or a direct answer to
    # our question can identify its branded portal.
    brands = {key for name, key in _NAMES.items() if name in text and (
        key != "xhj" or mentions_rocket_site(text))}
    brands.update(site for site, _ in addresses)
    if not brands and "小火箭" in text:
        return _ASK_APP
    if len(brands) > 1:
        return EntryRequest(None, ambiguous=True, backup=backup)
    key = next(iter(brands), None)
    if previous and key and previous[0] != key:
        previous, retry = None, False
    sent = previous[1] if previous else ()
    if failed:
        # Repeating the failed main URL does not mean the visitor tried
        # the backup. Keep that backup on its existing delivery cooldown.
        failures = tuple(dict.fromkeys(url for _, url in addresses if url))
        retry = bool(sent or failures) and not (failures and set(failures).issubset(sent[:-1]))
        sent += tuple(url for url in failures if url not in sent)
    if retry and previous and memory.step == "网站备用入口":
        backup = True
    return EntryRequest(key or (previous[0] if previous else None), sent, retry, app, backup=backup)
