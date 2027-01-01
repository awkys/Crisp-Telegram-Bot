"""Anonymous login follow-ups, including questions and confirmed failures."""

import unittest

from replay import replay_session
from tests.test_replay import user


ERROR = ("App Store 账户被锁定是什么情况", "显示验证失败是什么情况")
REGION = ("海外账户为什么都登陆不了", "海外账户无法登陆")
REPORTED = ("苹果账户登录不了", "海外苹果账户显示登录不了")
AMBIGUOUS = ("ID验证失败怎么办", "还是不行")


def chat(*messages, gap=15000):
    return replay_session([user(i * gap, msg) for i, msg in enumerate(messages)], {})


class StoreReviewTests(unittest.TestCase):
    def test_explanation_question_then_failure_during_download(self):
        for question in ("显示验证失败是什么情况", "提示验证失败，是什么意思？", "验证失败怎么回事"):
            for result in ("登录时", "下载的时候", "我登录不上，在下载的过程中登录账户时显示验证失败",
                           "已用最新账号仍验证失败", "已刷新还是验证失败"):
                with self.subTest(question=question, result=result):
                    start, explain, review = chat(ERROR[0], question, result)
                    self.assertEqual((explain["topic"], explain["outcome"]), ("商店报错确认", "answered"))
                    self.assertIn("验证失败", explain["reply"])
                    self.assertNotEqual(start["reply"], explain["reply"])
                    self.assertEqual((review["topic"], review["outcome"]), ("商店复查", "handoff"))
                    self.assertNotIn("客户端", review["reply"])

    def test_one_clarification_per_login_issue(self):
        for pair in (ERROR, REGION, REPORTED, AMBIGUOUS):
            with self.subTest(pair=pair):
                combined, = chat(*pair, gap=500)
                self.assertFalse(combined["handoff"])
                for gap in (15000, 160000):
                    first, check, failed = chat(*pair, "还是不行", gap=gap)
                    self.assertEqual(check["outcome"], "answered")
                    self.assertNotEqual(first["reply"], check["reply"])
                    self.assertTrue(failed["handoff"])
                    self.assertFalse(failed["repeat"])
                picture = replay_session([user(0, pair[0]), user(6000, {}, type="image"), user(9900, pair[1])], {})
                self.assertTrue(picture[-1]["handoff"])

    def test_page_and_account_types_after_clarification(self):
        for pair in (REGION, AMBIGUOUS):
            for msg, topic in (("网站", "网站登录"), ("我自己的账号", "个人苹果账号"), ("在系统设置里", "系统验证确认"),
                               ("我的海外苹果账户登录不了怎么办", "个人苹果账号")):
                answer = chat(*pair, msg)[-1]
                self.assertEqual(answer["topic"], topic)
                self.assertFalse(answer["handoff"])
                self.assertNotIn("每30分钟", answer["reply"])
            download = chat(*pair, "下载账号")[-1]
            self.assertIn("App Store", download["reply"])
            self.assertIn("每30分钟", download["reply"])
            self.assertNotIn("http", download["reply"])

    def test_actual_retries_and_risk_take_priority(self):
        for failure in ("刷新了还是登录不了", "两个账号都被锁定了", "还是验证失败"):
            self.assertTrue(chat(REPORTED[0], failure)[-1]["handoff"])
        for pair in (ERROR, REPORTED, AMBIGUOUS):
            for msg in ("如果刷新后还是不行怎么办", "已经解决了"):
                self.assertFalse(chat(*pair, msg)[-1]["handoff"])
            for msg in ("我误登了系统设置", "人工", "已尝试仍然失败"):
                self.assertTrue(chat(*pair, msg)[-1]["handoff"])
            private = chat(*pair, "123456")[-1]
            self.assertEqual(private["topic"], "敏感资料")
            self.assertNotIn("123456", str(private))

    def test_failed_download_accounts_are_not_a_client_problem(self):
        for parts in (("海外账号登不进去", "还有其他的了吗", "你发的都不行"),
                      ("海外账号登不进去", "教程里的账号都不行"),
                      ("为什么登录不上苹果商店一直显示发生未知错误", "还是不可以，都用过了")):
            for gap in (500, 15000):
                row = chat(*parts, gap=gap)[-1]
                self.assertEqual((row["topic"], row["outcome"]), ("商店复查", "handoff"))
                self.assertIn("下载账号", row["reply"])
                self.assertNotIn("客户端", row["reply"])
        other = chat("导入失败", "你发的都不行")[-1]
        self.assertNotEqual(other["topic"], "商店复查")

    def test_later_foreign_account_question_does_not_repeat_tutorial(self):
        first, check, later = replay_session([
            user(0, REPORTED[0]), user(53000, REPORTED[1]), user(3802000, "海外苹果账户登录不了怎么办")
        ], {})
        self.assertEqual(later["outcome"], "answered")
        self.assertIn("Apple 支持", later["reply"])
        self.assertNotIn(later["reply"], (first["reply"], check["reply"]))
