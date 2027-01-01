"""Offline coverage of intervening questions and actual login attempts."""

import unittest

from replay import replay_session
from tests.test_replay import user


def chat(*messages, gap=15000):
    return replay_session([user(i * gap, msg) for i, msg in enumerate(messages)], {})


EXIT = ("苹果ID退出不了", "软件下载")
LOCKED = ("美区Apple账号登不进去，锁了", "有没有新的")


class LoginReviewTests(unittest.TestCase):
    def test_failure_after_detour_uses_delivered_warning_for_ten_minutes(self):
        for at in (119999, 120000, 599999, 600000):
            with self.subTest(at=at):
                last = replay_session([user(0, EXIT[0]), user(25000, EXIT[1]),
                                       user(at, "登录 ID 后无法退出？")], {})[-1]
                self.assertEqual(last["handoff"], at < 600000)
                self.assertEqual(last["topic"], "登录安全复查" if at < 600000 else "登录提醒")
        for msg in ("我登录了这个 ID 还是无法退出怎么办", "这个 ID 还是无法退出，怎么办？"):
            self.assertTrue(chat(*EXIT, msg)[-1]["handoff"])
            self.assertFalse(chat(*EXIT, "解决了", msg)[-1]["handoff"])

    def test_exit_corrections_hypotheses_and_recovery(self):
        for msg in ("不是苹果ID退出不了，是账号登录失败", "我不是无法退出，是苹果ID无法登陆"):
            last = chat(*EXIT, msg)[-1]
            self.assertEqual((last["topic"], last["outcome"]), ("登录排查", "answered"))
        for msg in ("苹果ID退出不了，不过后来退出来了", "苹果ID退出不了，现在已经好了",
                    "苹果ID退出失败，已经能退出来了"):
            last = chat(*EXIT, msg)[-1]
            self.assertIsNone(last["reply"])
            self.assertFalse(last["handoff"])
        for msg in ("我没说苹果ID无法退出", "苹果ID从来没有退出失败", "我还没试，担心苹果ID退出不了",
                    "假设苹果ID退出不了怎么办", "如果苹果ID无法退出怎么办", "苹果ID怎么退出"):
            self.assertFalse(chat(*EXIT, msg)[-1]["handoff"])

    def test_reworded_exit_in_first_batch_is_not_a_second_attempt(self):
        for msg in ("还是退出不了", "登录ID后无法退出", "我登录了这个ID还是无法退出怎么办"):
            row, = chat(EXIT[0], msg, gap=800)
            self.assertEqual((row["topic"], row["outcome"]), ("登录提醒", "answered"))
        for msg in ("试过了还是退出不了", "还是无法退出，提示验证失败", "账号提示异地登录，还是无法退出",
                    "帮我删除受信任设备", "我误登了系统设置"):
            self.assertTrue(chat(EXIT[0], msg, gap=800)[-1]["handoff"])

    def test_blocked_change_of_download_account(self):
        for msg in ("这个登录不了", "还是登陆不了", "这个账号也登录不进去", "这个登录不了怎么办",
                    "我换了也登不上", "换了一个，还是登录不进去"):
            with self.subTest(msg=msg):
                last = chat(*LOCKED, msg)[-1]
                self.assertEqual((last["topic"], last["outcome"]), ("商店复查", "handoff"))
                self.assertFalse(last["repeat"])
                self.assertFalse(chat(*LOCKED, msg, gap=800)[-1]["handoff"])

    def test_ambiguous_account_does_not_imply_a_failed_remedy(self):
        for detail, topic in (("网站", "网站登录"), ("App Store", "商店登录")):
            _, _, check, follow = chat("苹果账号", "有没有新的", "这个登录不了", detail)
            self.assertEqual((check["topic"], check["outcome"]), ("登录排查", "answered"))
            self.assertEqual(follow["topic"], topic)
        stale = replay_session([user(0, LOCKED[0]), user(550000, LOCKED[1]),
                                user(610000, "这个登录不了")], {})[-1]
        self.assertFalse(stale["handoff"])

    def test_corrections_about_another_account_or_attempt(self):
        for msg in ("这个账号还是登不上，后来又好了", "还是登不上，现在好了", "我怕这个账号还是登不上",
                    "我还没换，还是登不上", "如果再次登录失败怎么办"):
            self.assertFalse(chat(*LOCKED, msg)[-1]["handoff"])
        personal = chat(*LOCKED, "我自己的 Apple ID 登录不进去")[-1]
        self.assertEqual(personal["topic"], "个人苹果账号")
        self.assertNotIn("每30分钟", personal["reply"])
        self.assertEqual(chat(*LOCKED, "网站账号登录不了")[-1]["topic"], "网站登录")
        self.assertTrue(chat(*LOCKED, "这个还是登不上，后来好了，但是又登不上")[-1]["handoff"])
