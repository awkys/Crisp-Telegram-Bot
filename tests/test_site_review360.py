"""Offline replays for login questions preceding an account migration."""

import unittest

from replay import replay_session
from tests.test_replay import staff, user


LOGIN_PAGE = "现在可以打开了，但是他要登陆"
QUESTION = "我是重新注册吗？因为我拿原来云猫的账号登录不了"


def chat(*messages, gap=19000):
    return replay_session([user(i * gap, text) for i, text in enumerate(messages)], {})


class SiteReviewTests(unittest.TestCase):
    def test_registration_question_is_not_yet_a_missing_subscription(self):
        for wording in (QUESTION, "要重新注册吗，之前的账号登不上去", "我原来的账号登录不了，现在要重新注册吗"):
            for gap in (500, 19000):
                row = chat(LOGIN_PAGE, wording, gap=gap)[-1]
                self.assertEqual((row["topic"], row["outcome"]), ("旧站权益", "answered"))
                for term in ("原站", "找回密码", "工作人员已确认迁移", "指定的新站"):
                    self.assertIn(term, row["reply"])
                self.assertNotIn("订单号", row["reply"])
                self.assertNotIn("https://", row["reply"])
        self.assertTrue(chat(LOGIN_PAGE, QUESTION, QUESTION)[-1]["repeat"])

    def test_staff_confirmation_and_completed_registration(self):
        history = [
            staff(0, "请到新站注册，我给你转移套餐"), staff(44000000, "换条线路试试"),
            user(104519000, LOGIN_PAGE), user(104538000, QUESTION),
            staff(104965000, "重新注册"), staff(104969000, "我给你转移"),
            user(111319000, "我注册成功了"), user(111331000, "现在需要做什么"),
        ]
        _, question, registered, wait = replay_session(history, {})
        self.assertFalse(question["handoff"])
        self.assertEqual((registered["topic"], registered["outcome"]), ("迁移核实", "handoff"))
        self.assertEqual(wait["outcome"], "paused")
        self.assertNotIn("已转移", registered["reply"])

    def test_registration_confirmations_and_actual_site_failures_still_escalate(self):
        for detail in ("新站注册好了", "我注册完了", "我注册成功了", "原站查不到套餐", "旧站订单找不到了",
                       "原站的套餐不见了", "原站还是登不上", "老站账号登录不了", "新站注册满员了",
                       "重新注册原来的年卡怎么办", "我要退款", "人工"):
            for gap in (500, 19000):
                with self.subTest(detail=detail, gap=gap):
                    row = chat(LOGIN_PAGE, QUESTION, detail, gap=gap)[-1]
                    self.assertTrue(row["handoff"])

    def test_no_confirmation_from_hypotheses_and_negations(self):
        for detail in ("我还没注册", "原站有套餐，新站没套餐", "我注册好了？", "如果原站没有套餐怎么办"):
            for gap in (500, 19000):
                row = chat(LOGIN_PAGE, QUESTION, detail, gap=gap)[-1]
                self.assertEqual((row["topic"], row["outcome"]), ("旧站权益", "answered"))
        self.assertTrue(chat(LOGIN_PAGE, QUESTION, "原站有套餐，新站没套餐", "新站注册好了")[-1]["handoff"])

    def test_account_already_recreated_is_verified_without_assuming_payment(self):
        for messages in (("我之前的账号登录不了了，重新注册了 user@example.org",),
                         ("你好我原先的账号登录不了了", "user@example.org", "我现在重新注册了")):
            row = chat(*messages, gap=5000)[-1]
            self.assertEqual((row["topic"], row["outcome"]), ("重新注册核实", "handoff"))
            self.assertIn("原账号所属的网站", row["reply"])
            self.assertIn("如有原套餐", row["reply"])
            self.assertNotIn("订单号", row["reply"])
            self.assertNotIn("example.org", str(row))
