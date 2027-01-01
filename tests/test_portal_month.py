"""Offline portal regressions from the monthly review. No customer identifiers."""

import unittest

from navigation import EntryRequest, SITES
from replay import replay_session
from tests.test_replay import user


def chat(*texts, source=None, gap=6000):
    return replay_session([user(i * gap, t) for i, t in enumerate(texts)], {}, site_url=source)


class MonthlyPortalTests(unittest.TestCase):
    def assert_portal(self, row, key, index=0):
        self.assertEqual(row["topic"], "网站备用入口" if index else "网站主站")
        self.assertIn("\n" + SITES[key].portals[index] + "\n", row["reply"])
        self.assertEqual(row["reply"].count("https://"), 1)

    def test_site_requests_are_scoped_to_the_actual_source(self):
        for text in (
            "电脑safari无法搜到该网站", "怎么打开不了登录页面", "把你们最新的网址给我一下",
            "请问一下 现在网站打不开嘛 我这点那个都打不开", "新站网址是哪里请问",
            "你好 请给我一个不用翻墙能登陆的网址",
        ):
            with self.subTest(message=text):
                self.assertEqual(chat(text)[0]["topic"], "确认网站")
                for key, site in SITES.items():
                    self.assert_portal(chat(text, source=site.page)[0], key)

    def test_explicit_brand_and_correction_override_a_stale_page(self):
        for text, key in (("兔子这个网址打不开", "bun"), ("雲貓官網打不開", "ym"),
                          ("小火箭的用户中心进不去", "xhj"), ("小火箭这个网址打不开", "xhj"),
                          ("小火箭登录页打不开", "xhj"), ("靈溪網站打不開", "nx")):
            self.assert_portal(chat(text, source=SITES["mm"].page)[0], key)
        first, second = chat("你好 云猫的链接给我一个", "网址", source=SITES["bun"].page)
        self.assert_portal(first, "ym")
        self.assertTrue(second["repeat"])
        self.assert_portal(chat("官网打不开", "不是兔子，是云猫", source=SITES["bun"].page)[1], "ym")
        self.assertEqual(chat("云猫官网打不开，mm.bnsrf.com")[0]["topic"], "确认网站")
        self.assertEqual(chat("官网打不开", "不记得了")[1]["outcome"], "handoff")

    def test_reported_urls_are_not_sent_back(self):
        for key, site in SITES.items():
            main = site.portals[0]
            with self.subTest(brand=key):
                for question in (main + "，网站打不开", "官网打不开\n" + main, main + "进不去"):
                    self.assert_portal(chat(question, source=SITES["bun"].page)[0], key, 1)
                self.assert_portal(chat("官网打不开", main, gap=300)[0], key, 1)
                self.assert_portal(chat("网站打不开，" + site.page, source=SITES["mm"].page)[0], key)
        self.assert_portal(chat("网站打不开，ym.bnsrf.com", source=SITES["bun"].page)[0], "ym")
        self.assert_portal(chat("网站打不开", "旧网址是 https://ym.entyc.top/portalym")[1], "ym")
        self.assert_portal(chat("https://ym.ivpky.app/auth/login 打不开")[0], "ym", 1)

    def test_ask_what_failed_unless_a_portal_was_actually_given(self):
        for text in ("你好，我一直无法进入你给我发的这个链接", "新的连接还是显示无法访问"):
            with self.subTest(message=text):
                self.assertEqual(chat(text, source=SITES["mm"].page)[0]["topic"], "确认网站")
                self.assert_portal(chat("云猫官网", text)[1], "ym", 1)
                self.assertEqual(chat("云猫官网", text, gap=610000)[1]["topic"], "确认网站")
        blocked, = chat("电脑浏览器屏蔽这些网页 怎么办啊", source=SITES["bun"].page)
        self.assertIn("下载", blocked["reply"])
        self.assertNotIn("https://", blocked["reply"])

    def test_explicit_backup_request_survives_clarification_and_rotation(self):
        for prompt in ("给个备用入口", "可以发个备用网址吗", "主站打不开，发下备用地址"):
            rows = chat(prompt, "云猫", "备用网址", "这个也不行")
            self.assertEqual(rows[0]["topic"], "确认网站")
            self.assert_portal(rows[1], "ym", 1)
            self.assertTrue(rows[2]["repeat"])
            self.assert_portal(rows[3], "ym", 2)
        main, backup, other = SITES["ym"].portals
        rotated = lambda key: (backup, other, main)
        self.assertEqual(EntryRequest("ym", backup=True).render(lookup=rotated).sent, (other,))
        self.assertEqual(EntryRequest("ym", (main,), retry=True).render(lookup=rotated).sent, (main, backup))
        self.assertTrue(EntryRequest("ym", backup=True).render(lookup=lambda key: (main,)).handoff)

    def test_repeated_main_link_is_not_a_failed_backup(self):
        main, backup, _ = SITES["bun"].portals
        rows = chat("兔子官网", main + "打不开", main + "打不开", backup + "打不开")
        self.assert_portal(rows[0], "bun")
        self.assert_portal(rows[1], "bun", 1)
        self.assertTrue(rows[2]["repeat"])
        self.assertEqual(rows[3]["outcome"], "handoff")
        for text in ("官方主站还要两个备用路线好像都进不去了", "主备都打不开", "备用地址和主站都不行",
                     "主站打不开，备用入口也打不开", "官网和备用链接都打不开"):
            self.assertTrue(chat(text)[0]["handoff"])
        for text in ("如果主备都打不开怎么办", "学校官网和备用都打不开"):
            self.assertFalse(chat(text)[0]["handoff"])

    def test_app_network_account_and_foreign_hosts_are_not_portals(self):
        for text in (
            "太卡了 89m但是打不开网页", "你好，我的vpn显示正常，但是我打不开任何外网网址",
            "我打不开重置的链接怎么回事", "点击ios导入的时候 导入不了打不开链接",
            "教程打不开", "请给我个买账号的网址", "上面智能客服给的网页打不开",
            "用小火箭，网站打不开", "淘宝，网站打不开", "example.com，网站打不开",
            "官网打不开，https://ym.bnsrf.com.example.com/", "官网打不开，ym.bnsrf.com:8080",
            "https://ym.ivpky.app/portalnx，网站打不开", "https://unknown.example@ym.bnsrf.com/，网站打不开",
            "官网打不开，https://ym.ivpky.app/portalym?token=private", "官网打不开，转人工",
        ):
            with self.subTest(message=text):
                row, = chat(text, source=SITES["bun"].page)
                self.assertNotIn("https://", row["reply"] or "")
                self.assertNotIn("private", str(row))
        self.assertEqual(chat("云猫官网", "小火箭")[1]["topic"], "确认网站")
        self.assertEqual(chat("云猫官网", "转人工")[1]["outcome"], "handoff")
