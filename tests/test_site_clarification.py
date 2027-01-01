"""Offline regression for a portal pasted after a third-party login issue."""

import unittest
from unittest.mock import patch

from navigation import SITES
from replay import replay_session
from support import CONTEXT_SECONDS
from tests.test_replay import user


def chat(*parts, gap=59000, rules=None):
    with patch("requests.get", side_effect=AssertionError("Offline replay only")):
        return replay_session([user(i * gap, part) for i, part in enumerate(parts)],
                              rules or {}, site_url=SITES["ym"].page)


class SiteClarificationTests(unittest.TestCase):
    def test_known_link_is_a_reference_not_a_portal_request(self):
        for site in SITES.values():
            with self.subTest(site=site.label):
                first, second = chat("GPT登不上", site.portals[0] + "#/windows/login这个网站",
                                     rules={"login": "不应由链接触发"})
                self.assertEqual(first["topic"], "应用访问")
                self.assertEqual(second["topic"], "入口确认")
                self.assertEqual(second["outcome"], "answered")
                self.assertIn("本站用户中心", second["reply"])
                self.assertIn("第三方应用", second["reply"])
                self.assertNotIn("http", str(second))
                self.assertNotIn("windows", str(second).lower())

    def test_only_in_recent_context_and_no_retained_site(self):
        link = "https://zt.bunsurf.store/#/login这个网站"
        self.assertIsNone(chat(link)[0]["reply"])
        self.assertIsNone(chat("GPT登不上", link, gap=CONTEXT_SECONDS * 1000)[1]["reply"])
        rows = chat("GPT登不上", link, "官网打不开", "兔子网站打不开")
        self.assertEqual(rows[1]["topic"], "入口确认")
        self.assertIn(SITES["ym"].portals[0], rows[2]["reply"])
        self.assertIn(SITES["bun"].portals[0], rows[3]["reply"])

    def test_private_or_untrusted_link_never_selects_a_site(self):
        for url in ("https://zt.vcyt.lol.invalid/#/login", "https://zt.vcyt.lol@invalid.example/#/",
                    "https://zt.vcyt.lol/#/login?token=private", "https://zt.vcyt.lol/#access_token=private"):
            with self.subTest(url=url):
                row = chat("GPT登不上", url + "这个网站")[1]
                self.assertIsNone(row["reply"])
                self.assertNotIn("private", str(row))
        self.assertTrue(chat("GPT登不上", "https://zt.vcyt.lol/#/login这个网站，请转人工")[1]["handoff"])
