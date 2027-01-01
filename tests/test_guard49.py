"""Synthetic boundaries for old-site registration and App Store handoffs."""
import unittest

from replay import replay_session
from tests.test_replay import user


def chat(*parts, gap=11000):
    return replay_session([user(i * gap, part) for i, part in enumerate(parts)], {})


OLD_SITE = ("之前这个是萌猫加速器来着", "现在变成了灵溪，然后显示本站没有我的账号了")
STORE = ("苹果id都登不进去怎么办", "还有其他账号吗")


class Guard49Tests(unittest.TestCase):
    def test_registration_capacity_requires_a_report_and_old_site_context(self):
        for line in ("在这个灵犀注册账号后又显示满员", "提示注册满员", "注册人数已满",
                     "在新站注册后显示人数已满", "新站注册已满", "新站已经停止注册了", "注册满员了怎么办？"):
            with self.subTest(line=line):
                self.assertFalse(chat(line)[0]["handoff"])
                for gap in (900, 11000):
                    rows = chat(*OLD_SITE, line, gap=gap)
                    self.assertEqual((rows[-1]["topic"], rows[-1]["outcome"]), ("原站核实", "handoff"))
                    self.assertEqual(sum(row["handoff"] for row in rows), 1)
        for line in ("如果注册满员怎么办", "注册满员？", "新站注册满员了吗", "万一网站提示注册已满怎么办"):
            last = chat(*OLD_SITE, line)[-1]
            self.assertEqual(last["topic"], "旧站权益")
            self.assertFalse(last["handoff"])
        self.assertFalse(chat(*OLD_SITE, "注册没满，已经好了")[-1]["handoff"])

    def test_failure_and_request_for_another_account_are_one_issue(self):
        for line in ("App Store的账户全部无法使用，是否有新的账户提供？", "苹果商店账号全都无法使用",
                     "苹果商店的账户都登不进去", "苹果商店账号全都无法使用，怎么办？",
                     "苹果商店账号全都无法使用了，还有吗", "这几个苹果账号全都无法使用怎么办",
                     "苹果账号都无法使用咋办"):
            with self.subTest(line=line):
                row, = chat(line)
                self.assertEqual((row["topic"], row["outcome"]), ("商店复查", "handoff"))
        for tail in ("", "怎么办？", "，还有其他吗"):
            report = "你们提供的id都登录不进去" + tail
            self.assertFalse(chat("网站密码忘了", report)[-1]["handoff"])
            for gap in (900, 11000):
                rows = chat(*STORE, report, gap=gap)
                self.assertEqual((rows[-1]["topic"], rows[-1]["outcome"]), ("商店复查", "handoff"))
                self.assertEqual(sum(row["handoff"] for row in rows), 1)

    def test_multiple_abnormal_accounts_and_single_error_are_distinct(self):
        many = "苹果id现在都异常了咋回事"
        single = "os app store账号显示异常"
        for parts in ((many, single), (single, many)):
            for gap in (900, 11000):
                rows = chat(*parts, gap=gap)
                handoff, = [row for row in rows if row["handoff"]]
                self.assertEqual(handoff["topic"], "商店复查")
                for word in ("App Store", "付费", "教程", "刷新", "每30分钟"):
                    self.assertIn(word, handoff["reply"])
        self.assertEqual(chat(many, single)[-1]["outcome"], "paused")
        self.assertFalse(chat(single)[0]["handoff"])
        for gap in (900, 11000):
            reply = chat("苹果账号", single, gap=gap)[-1]
            self.assertEqual(reply["topic"], "商店登录")
            self.assertNotIn("多个账号", reply["reply"])
            self.assertFalse(reply["handoff"])

    def test_attempts_are_not_failures(self):
        for prefix in ((), ("苹果账号",), STORE):
            for text in ("两个账号都试过了", "是不是两个账号都试过了才能换", "是否两个账号都试过了"):
                self.assertFalse(chat(*prefix, text)[-1]["handoff"])
            for end in ("可以用了", "登录成功了", "都没有问题", "没有报错", "没问题了", "可以正常登录"):
                self.assertEqual(chat(*prefix, "两个账号都试过了，" + end)[-1]["outcome"], "handled")
        rows = chat("苹果账号", "两个账号都试过了", "都不行")
        self.assertEqual(rows[1]["topic"], "多账号确认")
        self.assertTrue(rows[2]["handoff"])
        for text in ("两个账号都试过了，还是不行", "三个苹果账号都试过了，还是登录不了",
                     "几个苹果ID都试了，全都显示这个"):
            last = chat("苹果账号", text)[-1]
            self.assertEqual((last["topic"], last["outcome"]), ("商店复查", "handoff"))

    def test_conditional_reports_and_other_objects(self):
        for text in ("如果苹果商店账号全部禁用了怎么办", "万一两个苹果账号都锁定了怎么办",
                     "假如两个账号都登不进去怎么办", "如果两个账号都被锁了怎么办",
                     "我的两个个人账号都用不了", "教程里的兑换码全部用不了"):
            with self.subTest(text=text):
                self.assertFalse(chat("苹果账号", text)[-1]["handoff"])
        self.assertNotEqual(chat("如果小火箭用不了怎么办")[0]["topic"], "商店登录")
        self.assertNotEqual(chat("苹果账号", "如果网站账号锁定怎么办")[-1]["topic"], "商店登录")
