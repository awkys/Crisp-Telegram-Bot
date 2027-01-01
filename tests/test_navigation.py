"""Portal selection, fail-closed link parsing, and mocked Crisp delivery."""

import unittest
from unittest.mock import MagicMock, patch

import requests

import navigation
from navigation import SITES, live_links, profile_site, published_links, site_for_url, source_site
from replay import replay_session
from tests.test_apple_accounts import BotTestCase
from tests.test_replay import staff, user


QUESTION = "你好，我的电脑上进不去网站"
FOLLOW = "打开兔子app也连接不上"
RULES = {"进不去|链接打不开": "旧网站提示", "卡": "测速教程", "兔子": "站点介绍"}


def chat(*parts, source="https://bnsrf.com/", gap=6000):
    items = [user(i * gap, text) for i, text in enumerate(parts)]
    return replay_session(items, RULES, site_url=source)


def page(primary, *others):
    text = f'<a href="{primary}" class="button"><span>官方</span>主站</a>'
    return text + ''.join(f'<a href="{link}"><b>备用线路</b></a>' for link in others)


class SiteTests(unittest.TestCase):
    def test_all_five_sources_and_clean_portal_paths(self):
        expected = {
            "www.bnsrf.com": "https://zt.vcyt.lol/",
            "ym.bnsrf.com": "https://ym.ivpky.app/portalym",
            "mm.bnsrf.com": "https://meng.serty.app/portalmm",
            "nx.bnsrf.com": "https://nx.ivpky.app/portalnx",
            "xhj.bnsrf.com": "https://xhj2.ivpky.app/portalxhj",
        }
        with patch("requests.get", side_effect=AssertionError("Replay must be offline")):
            for host, url in expected.items():
                for message in (QUESTION, "网站打不开", "最新地址", "主站好像进不去了"):
                    with self.subTest(host=host, text=message):
                        row, = chat(message, source="https://" + host + "/auth?token=secret#fragment")
                        self.assertIn("\n" + url + "\n", row["reply"])
                        self.assertNotIn("secret", str(row))
                        self.assertEqual(row["reply"].count("https://"), 1)
        self.assertEqual(site_for_url("https://ym.ivpky.app/login"), "ym")
        self.assertEqual(source_site({"data": {"support_site_host": "nx.bnsrf.com"}}), "nx")

    def test_screenshot_flow_with_and_without_page_permission(self):
        first, follow = chat(QUESTION, FOLLOW)
        self.assertIn("https://zt.vcyt.lol/", first["reply"])
        self.assertEqual(follow["topic"], "入口与客户端")
        self.assertNotIn("http", follow["reply"])
        self.assertIn("App", follow["reply"])
        self.assertEqual(chat(QUESTION, FOLLOW, "网站还是打不开")[-1]["topic"], "网站备用入口")
        ask, first = chat(QUESTION, FOLLOW, source=None)
        self.assertEqual(ask["topic"], "确认网站")
        self.assertNotIn("http", ask["reply"])
        self.assertIn("https://zt.vcyt.lol/", first["reply"])
        self.assertIn("App", first["reply"])
        merged, = chat(QUESTION, FOLLOW, source=None, gap=300)
        self.assertEqual(merged["reply"], first["reply"])

    def test_missing_source_and_explicit_brand_corrections(self):
        for source in (None, "https://bnsrf.com.example.com/", "https://fake.example@bnsrf.com",
                       "https://ym.bnsrf.com:1234", "file://bnsrf.com/", "http://[not-a-host",
                       "https://bad.example/?next=https://bnsrf.com"):
            self.assertIsNone(site_for_url(source))
            self.assertEqual(chat("官网打不开", source=source)[0]["topic"], "确认网站")
        for answer in ("云猫", "我用的是云猫", "ym.bnsrf.com", "https://ym.bnsrf.com/"):
            for source in (None, "https://bnsrf.com"):
                row = chat("官网打不开", answer, source=source)[-1]
                self.assertIn("https://ym.ivpky.app/portalym", row["reply"])
        row = chat("官网打不开", "https://ym.bnsrf.com/?token=private", source=None)[-1]
        self.assertIsNone(row["reply"])
        self.assertNotIn("private", str(row))
        self.assertIn("云猫", chat("云猫的官网打不开")[0]["reply"])
        self.assertEqual(chat("云猫网站打不开，兔子网站打不开")[0]["topic"], "确认网站")

    def test_actual_retry_can_switch_once_but_a_rephrasing_cannot(self):
        rows = chat("网站打不开", "网站打不开", "还是打不开", "这个也进不去", "在吗")
        self.assertEqual([r["outcome"] for r in rows], ["answered", "handled", "answered", "handoff", "paused"])
        self.assertTrue(rows[1]["repeat"])
        self.assertIn(SITES["bun"].portals[1], rows[2]["reply"])
        self.assertNotIn(SITES["bun"].portals[0], rows[2]["reply"])
        for gap in (300, 6000):
            rows = chat(QUESTION, "还是不行", gap=gap)
            self.assertEqual(rows[-1]["topic"], "网站主站" if gap == 300 else "网站备用入口")
        blocked = "\n".join(SITES["bun"].portals) + "\n官方主站还要两个备用路线好像都进不去了"
        self.assertTrue(chat(QUESTION, blocked)[-1]["handoff"])
        self.assertNotEqual(chat(QUESTION, "打开了", "还是打不开")[-1]["topic"], "网站备用入口")
        self.assertNotEqual(chat(QUESTION, "还是打不开", gap=601000)[-1]["topic"], "网站备用入口")

    def test_unrelated_destinations_and_protected_requests(self):
        for question in ("安卓的安装包链接打不开", "电脑上所有网页都打不开", "重置密码的网址打不开",
                         "网站登录不上", "苹果账号", "我的订阅链接打不开", "学校官网打不开",
                         "教程打不开", "官网打不开，验证码123456", "登录后还是打不开谷歌网站"):
            row, = chat(question)
            self.assertNotIn("https://", row["reply"] or "")
        first, second = chat("安卓的安装包链接打不开", "链接打不开显示not found")
        self.assertIn("浏览器", first["reply"])
        self.assertEqual((second["topic"], second["handoff"]), ("下载地址核实", True))
        self.assertTrue(chat(QUESTION, "人工", gap=200)[-1]["handoff"])
        self.assertEqual(chat("导入订阅失败", "还是报错", gap=300)[0]["outcome"], "answered")
        self.assertTrue(chat("导入订阅失败", "还是报错")[-1]["handoff"])

    def test_site_is_not_a_substitute_for_app_or_account_support(self):
        for question in ("官网打不开，苹果ID被锁定了", "官网打不开，退出App Store后还弹窗"):
            self.assertNotIn("https://", chat(question)[0]["reply"] or "")
        self.assertNotIn("https://", chat("官网打不开", "苹果id", gap=300)[0]["reply"] or "")
        for follow in ("网站能打开，兔子app还是连接不上", "app也连接不上，节点超时",
                       "app也连接不上，账号登录失败", "谷歌App也连接不上"):
            self.assertNotIn(chat(QUESTION, follow)[1]["topic"], {"入口与客户端", "网站主站", "网站备用入口"})
        self.assertTrue(chat(QUESTION, FOLLOW, "网站打不开", source=None)[2]["repeat"])
        self.assertEqual(chat(QUESTION, FOLLOW, "网站打不开")[2]["topic"], "网站备用入口")

    def test_direct_host_failure_and_explicit_backup_request(self):
        for question in ("导航页打不开", "我点你们的网站打不开"):
            self.assertIn(SITES["bun"].portals[0], chat(question)[0]["reply"])
        self.assertIn(SITES["ym"].portals[0], chat("ym.bnsrf.com打不开", source=None)[0]["reply"])
        self.assertIn(SITES["ym"].portals[1], chat("https://ym.ivpky.app/portalym 打不开")[0]["reply"])
        for question in ("ym.bnsrf.com.invalid 打不开", "https://ym.ivpky.app/portalnx打不开",
                         "https://ym.ivpky.app/portalym?token=secret打不开"):
            self.assertNotIn("https://", chat(question)[0]["reply"] or "")
        for follow in ("主站好像进不去了", "我已经试过了还是不行", "可以发个备用网址吗"):
            self.assertEqual(chat(QUESTION, follow)[1]["topic"], "网站备用入口")
        for claim in ("主站和备用都试过了，还是不行", "主站和备用都打不开", "官方网站和备用地址都无法访问"):
            self.assertEqual(chat(claim)[0]["topic"], "网站访问核实")
        self.assertFalse(chat("如果主站和备用都打不开怎么办")[0]["handoff"])

    def test_online_and_offline_records_are_scoped(self):
        row, = replay_session([dict(user(100, QUESTION), last_page={"page_url": "https://mm.bnsrf.com/"})], {})
        self.assertIn(SITES["mm"].portals[0], row["reply"])
        row, = replay_session([staff(100, "稍等"), user(200, QUESTION)], {}, site_url=SITES["ym"].page)
        self.assertEqual((row["outcome"], row["reply"]), ("paused", None))
        profile = {"email": "name@example.org", "site": "ym"}
        info = {"email": profile["email"], "contact_email": profile["email"], "db_profiles": [profile]}
        self.assertEqual(profile_site(info), "ym")
        self.assertIsNone(profile_site(dict(info, db_profiles=[profile, dict(profile, site="mm")])))
        self.assertIsNone(profile_site(dict(info, contact_email="different@example.org")))
        self.assertIsNone(profile_site(dict(info, db_profiles=[dict(profile, site="not-known")])))
        self.assertIsNone(profile_site(dict(info, db_profiles=[dict(profile, website_url=SITES["mm"].page)])))

    def test_buttons_are_pinned_per_site_even_after_rotation(self):
        a, b, c = SITES["ym"].portals
        self.assertEqual(published_links("ym", page(b, a, c, a)), (b, a, c))
        for bad in (a + "?code=abc", a + "#abc", "javascript:alert(1)", "https://untrusted.invalid/",
                    SITES["bun"].portals[0], a.replace("https:", "http:"), a.replace("/portalym", "/login")):
            self.assertEqual(published_links("ym", page(a, bad, b)), (a, b))
            self.assertEqual(published_links("ym", page(bad, b)), ())

    def test_refresh_caches_approved_results_and_fails_closed_on_unrecognized_content(self):
        a, b, c = SITES["ym"].portals
        response = MagicMock(status_code=200)
        response.__enter__.return_value = response
        response.iter_content.return_value = [page(c, b).encode()]
        with patch.dict(navigation._cache, clear=True), patch("navigation.requests.get", return_value=response) as get:
            self.assertEqual(live_links("ym"), (c, b))
            self.assertEqual(live_links("ym"), (c, b))
            get.assert_called_once_with(SITES["ym"].page, timeout=(2, 3), allow_redirects=False, stream=True)
            navigation._cache.clear()
            response.iter_content.return_value = [page("https://unknown.invalid/", b).encode()]
            self.assertEqual(live_links("ym"), ())
            navigation._cache["ym"] = (0, ())
            get.side_effect = requests.Timeout()
            self.assertEqual(live_links("ym"), ())
            self.assertEqual(live_links("bun"), SITES["bun"].portals)


class NavigationDeliveryTests(BotTestCase):
    def load_rules(self, filename):
        self.handler.config["autoreply"] = RULES
        lookup = patch.object(self.handler, "query_user_profiles_across_sites", return_value=[])
        lookup.start()
        self.addCleanup(lookup.stop)

    async def test_crisp_page_from_metadata_is_used_without_external_contact_lookup(self):
        metas = {"last_page": {"page_url": "https://ym.bnsrf.com/?token=hidden"}}
        self.handler.client.website.get_conversation_metas.return_value = metas
        with patch.object(self.handler, "_conversation_site") as pages, \
                patch.object(self.handler, "live_links", return_value=SITES["ym"].portals) as get:
            await self.handler.messageForward(dict(self.message, content=QUESTION))
            pages.assert_not_called()
            get.assert_called_once_with("ym")
        self.assertIn(SITES["ym"].portals[0], self.crisp.call_args.args[2]["content"])
        self.assertNotIn("hidden", str(self.telegram.mock_calls))
        self.assertNotIn("hidden", str(self.handler.callbackContext.bot_data))

    async def test_widget_marker_works_without_page_permission_or_profile(self):
        self.handler.client.website.get_conversation_metas.return_value = {
            "data": {"support_site_host": "bnsrf.com"}
        }
        with patch.object(self.handler, "_conversation_site") as pages, \
                patch.object(self.handler, "live_links", return_value=SITES["bun"].portals) as lookup:
            await self.handler.messageForward(dict(self.message, content=QUESTION))
            pages.assert_not_called()
            lookup.assert_called_once_with("bun")
        self.assertIn(SITES["bun"].portals[0], self.crisp.call_args.args[2]["content"])

    async def test_crisp_uses_only_latest_page_and_never_follows_a_redirect(self):
        self.handler.config["crisp"].update(id="demo", key="dummy")
        with patch.object(self.handler.requests, "get") as get:
            response = get.return_value
            response.status_code = 206
            records = [{"page_url": SITES["mm"].page, "timestamp": 1},
                       {"page_url": SITES["ym"].page, "timestamp": 3}]
            response.json.return_value = {"data": records}
            self.assertEqual(self.handler._conversation_site("session_test"), "ym")
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            records.append({"page_url": "https://unknown.invalid", "timestamp": 4})
            self.assertIsNone(self.handler._conversation_site("session_test"))
            response.status_code = 302
            self.assertIsNone(self.handler._conversation_site("session_test"))

    async def test_permission_failure_and_retry_during_manual_takeover(self):
        self.handler.config["crisp"].update(id="demo", key="dummy")
        with patch.object(self.handler.requests, "get") as get:
            get.return_value.status_code = 403
            with self.assertLogs(level="WARNING"):
                self.assertIsNone(self.handler._conversation_site("session_test"))
            self.assertIsNone(self.handler._conversation_site("session_test"))
            get.assert_called_once()
        with patch.object(self.handler, "_conversation_site", return_value="bun"), \
                patch.object(self.handler, "live_links", return_value=SITES["bun"].portals):
            await self.handler.messageForward(dict(self.message, content=QUESTION))
        self.assertIn(SITES["bun"].portals[0], self.crisp.call_args.args[2]["content"])

        def human_reply(key):
            self.handler.pause_automation(self.handler.callbackContext.bot_data["session"])
            return SITES[key].portals

        with patch.object(self.handler, "live_links", side_effect=human_reply):
            await self.handler.messageForward(dict(self.message, fingerprint=2, content="这个也进不去"))
        self.crisp.assert_called_once()

    async def test_failed_delivery_does_not_reserve_a_backup_or_a_cooldown(self):
        self.info["site"] = "bun"
        self.crisp.side_effect = [RuntimeError("not delivered"), None]
        with patch.object(self.handler, "live_links", return_value=SITES["bun"].portals):
            with self.assertLogs(level="WARNING"):
                await self.send(QUESTION)
            answer, _ = await self.send(QUESTION)
        self.assertIn(SITES["bun"].portals[0], answer)
