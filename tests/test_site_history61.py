"""Synthetic cross-site support histories. No configuration or external calls."""

import unittest
from unittest.mock import patch

from navigation import SITES
from replay import replay_session
from support import CONTEXT_SECONDS
from tests.test_replay import staff, user


SOURCE, TARGET = SITES["ym"], SITES["bun"]
REGISTER = "你好，去这个网站注册，我给你转移套餐"


def replay(*events):
    with patch("requests.get", side_effect=AssertionError("Offline replay only")):
        return replay_session(list(events), {}, site_url=SOURCE.page)


def referred(*questions, link=TARGET.portals[0], start=800000):
    return replay(staff(0, link), staff(20000, REGISTER),
                  *(user(start + 12000 * i, q) for i, q in enumerate(questions)))


class SiteHistoryTests(unittest.TestCase):
    def test_referred_site_overrides_source_and_skips_failed_portal(self):
        for site in SITES.values():
            for question in ("新站打不开", "我进不去新的网站", "刚才你给我的网站打不开",
                             "这个网站我上不去", "我一直无法进入你给我发的这个链接"):
                with self.subTest(site=site.label, question=question):
                    row, = referred(question, link=site.portals[0] + "#/register")
                    self.assertIn(site.portals[1], row["reply"])
                    self.assertNotIn(site.portals[0], row["reply"])
                    self.assertNotIn("#/register", row["reply"])
        row, = referred("新站打不开", link=TARGET.page)
        self.assertIn(TARGET.portals[0], row["reply"])

    def test_reference_does_not_override_a_new_destination_or_expire_late(self):
        for question, expected in (("萌猫官网打不开", SITES["mm"]), ("你们官网打不开", SOURCE),
                                   ("最新网站打不开", SOURCE)):
            with self.subTest(question=question):
                self.assertIn(expected.portals[0], referred(question)[0]["reply"])
        self.assertIn(SOURCE.portals[0], referred("新站打不开", start=21600000)[0]["reply"])
        self.assertEqual(referred("新站打不开", start=40000)[0]["outcome"], "paused")
        self.assertTrue(referred("新站打不开，请转人工")[0]["handoff"])

    def test_repeat_does_not_cycle_through_more_urls(self):
        first, repeated, failed = referred("新站打不开", "新站打不开", "还是打不开")
        self.assertIn(TARGET.portals[1], first["reply"])
        self.assertTrue(repeated["repeat"])
        self.assertIsNone(repeated["reply"])
        self.assertEqual(failed["topic"], "网站访问核实")
        self.assertTrue(failed["handoff"])

    def test_registration_at_referred_portal_requires_verification(self):
        for site in SITES.values():
            link = site.portals[0]
            for text in (f"注册了 {link} demo@example.org", f"已经注册 {link}",
                         f"我在{link}注册好了", f"{link}\n注册完成"):
                with self.subTest(site=site.label, text=text):
                    row, = referred(text, link=link)
                    self.assertTrue(row["handoff"])
                    self.assertEqual(row["topic"], "迁移核实")
                    self.assertNotIn("example.org", str(row))
                    self.assertNotIn("https://", str(row))

    def test_no_transfer_from_an_address_or_unconfirmed_registration(self):
        link = TARGET.portals[0]
        for text in (link, "demo@example.org", f"{link} demo@example.org", f"还没注册 {link}",
                     f"已经注册 {link}？", f"在{link}谁注册了", f"注册地址是{link}",
                     f"注册了 {SOURCE.page}", f"注册了 {link}?code=example",
                     "注册了 https://example.invalid/", "注册了 https://zt.vcyt.lol.invalid/"):
            with self.subTest(text=text):
                row, = referred(text)
                self.assertFalse(row["handoff"])
                self.assertIsNone(row["reply"])
        self.assertFalse(replay(staff(0, link), user(800000, f"已经注册 {link}"))[0]["handoff"])
        self.assertFalse(referred(f"已经注册 {link}", start=21600000)[0]["handoff"])
        self.assertEqual(referred(f"已注册 {link}?token=example")[0]["topic"], "敏感资料")

    def test_app_followup_clarifies_before_selecting_a_portal(self):
        for app, question in (("ChatGPT打不开", "这个网站打不开"), ("GPT登不上", "网站打不开"),
                              ("Google网页打不开", "那个网页打不开了")):
            with self.subTest(question=question):
                _, ask, duplicate, third = replay(user(0, app), user(12000, question),
                                                  user(24000, question), user(36000, "第三方网站"))
                self.assertEqual(ask["topic"], "入口确认")
                self.assertNotIn("https://", ask["reply"])
                self.assertTrue(duplicate["repeat"])
                self.assertIsNone(duplicate["reply"])
                self.assertEqual(third["topic"], "网页访问排查")
        for answer, site in (("兔子", TARGET), ("本站用户中心", SOURCE), ("你们的网站", SOURCE)):
            row = replay(user(0, "GPT登不上"), user(12000, "这个网站我上不去"), user(24000, answer))[-1]
            self.assertIn(site.portals[0], row["reply"])

    def test_clarifying_a_delivered_portal_keeps_the_chosen_site(self):
        sent = [user(0, "兔子网站打不开"), user(12000, "我找不到")]
        first, asked, backup = replay(*sent, user(24000, "网站打不开"))
        self.assertIn(TARGET.portals[0], first["reply"])
        self.assertEqual(asked["topic"], "入口确认")
        self.assertIn(TARGET.portals[1], backup["reply"])
        self.assertEqual(replay(*sent, user(24000, "之前买的套餐找不到了"))[-1]["topic"], "权益核实")

    def test_explicit_site_request_and_expired_app_context(self):
        for question, site in (("你们的网站也打不开", SOURCE), ("官网打不开", SOURCE),
                               ("兔子官网打不开", TARGET)):
            with self.subTest(question=question):
                row = replay(user(0, "GPT登不上"), user(12000, question))[-1]
                self.assertIn(site.portals[0], row["reply"])
        row = replay(user(0, "GPT登不上"), user(CONTEXT_SECONDS * 1000, "这个网站打不开"))[-1]
        self.assertIn(SOURCE.portals[0], row["reply"])
