"""Synthetic conversation checks. No customer data or live service calls."""

import unittest

from replay import replay_session
from tests.test_replay import staff, user


def chat(*messages, gap=5000):
    return replay_session([
        user(i * gap, message) if isinstance(message, str) else message
        for i, message in enumerate(messages)
    ], {})


class HandoffTriageTests(unittest.TestCase):
    def test_valid_term_during_connection_failure_keeps_the_diagnosis(self):
        rows = chat("连接不上", "我没过期啊", "超时", "换了两次网络仍然超时")
        self.assertEqual([r["topic"] for r in rows], ["连接故障", "网络信息补充", "网络对照结果", "排查后仍失败"])
        self.assertEqual([r["handoff"] for r in rows], [False, False, False, True])
        self.assertIn("超时", rows[1]["reply"])

    def test_an_actual_entitlement_conflict_still_goes_to_staff(self):
        for messages in (("我付款了但套餐仍然显示已过期",), ("连接不上", "没过期啊", "订单未生效"),
                         ("电脑连接不上", "但是我看不是还有四天吗"), ("怎么过期了", "套餐显示已过期了")):
            with self.subTest(messages=messages):
                self.assertTrue(chat(*messages)[-1]["handoff"])
        self.assertEqual(chat("支付提示过期")[0]["topic"], "支付失败")

    def test_expired_link_is_not_a_subscription_dispute(self):
        first, second = chat("怎么过期了", "我说的是链接")
        self.assertEqual(first["topic"], "过期对象确认")
        self.assertEqual(second["topic"], "链接确认")
        self.assertFalse(second["handoff"])

    def test_confirm_payment_status_before_suggesting_retry(self):
        for status in ("没有扣款", "没扣", "确认未扣款"):
            with self.subTest(status=status):
                _, question, answer = chat("付款二维码失效", "我试好几次了", status)
                self.assertEqual(question["topic"], "支付状态确认")
                self.assertIn("先暂停支付", question["reply"])
                self.assertEqual(answer["topic"], "未扣款")
                self.assertIn("仍待支付", answer["reply"])
                self.assertFalse(answer["handoff"])

    def test_charged_uncertain_and_failed_retries_get_reviewed(self):
        for topic, statuses in (
            ("到账核实", ("已扣款", "银行卡扣了", "钱已经扣了", "已付款", "已支付", "付过了", "支付成功",
                        "不知道", "好像扣了", "扣了两次", "不确定有没有扣款", "重复扣款了")),
            ("支付核实", ("付款码还是失效", "支付失败了", "换了还是不行", "没扣款但二维码还是失效")),
            ("退款", ("我要退款",)), ("人工", ("转人工",)),
        ):
            for status in statuses:
                with self.subTest(status=status):
                    answer = chat("付款二维码失效", "我试好几次了", status)[-1]
                    self.assertEqual(answer["topic"], topic)
                    self.assertTrue(answer["handoff"])

    def test_charge_disclosed_in_the_same_burst_is_not_delayed(self):
        answer, = chat("付款二维码失效", "试好几次了", "已扣款", gap=500)
        self.assertEqual(answer["topic"], "到账核实")
        self.assertTrue(answer["handoff"])
        unknown, = chat("付款二维码失效", "试好几次了", gap=500)
        self.assertEqual(unknown["topic"], "支付状态确认")
        unpaid, = chat("付款二维码失效", "试好几次了", "还没扣款", gap=500)
        self.assertEqual(unpaid["topic"], "未扣款")
        self.assertIn("待支付", unpaid["reply"])

    def test_store_lock_after_term_correction(self):
        first, clarify, answer = chat("怎么登不上外区id", "没有到期啊", "显示账户被锁定")
        self.assertEqual(clarify["topic"], "商店报错确认")
        self.assertIn("每30分钟", first["reply"])
        self.assertIn("锁定", clarify["reply"])
        self.assertNotIn("刷新教程", clarify["reply"])
        self.assertNotIn("每30分钟", clarify["reply"])
        self.assertNotIn("http", clarify["reply"])
        self.assertEqual(answer["topic"], "商店复查")
        self.assertTrue(answer["handoff"])

    def test_repeated_shared_account_failure_is_not_a_network_issue(self):
        rows = chat("下载软件id账号用不了", "共享账号用不了", "是安装Shadowrocket的账号",
                    "是共享账号id用不了 不是节点", "美区id用不了", gap=160000)
        self.assertEqual([r["outcome"] for r in rows], ["answered", "answered", "pending", "handoff", "paused"])
        self.assertEqual(rows[3]["topic"], "商店复查")
        self.assertNotIn("节点", rows[3]["reply"])
        self.assertNotIn("教程", rows[3]["reply"])

    def test_no_guessing_about_images(self):
        start = ["苹果商店让我用邮箱或电话登陆", user(3000, {}, type="image")]
        first, _, last = chat(*start, "怎么办")
        self.assertEqual(first["topic"], "商店登录入口")
        self.assertIn("如果", last["reply"])
        self.assertIn("每30分钟", last["reply"])
        self.assertTrue(chat(*start, "这是怎么回事")[-1]["handoff"])

    def test_outcome_of_staff_advice_is_not_assumed(self):
        first, second = chat(staff(0, "你用那个苹果账号"), user(1210000, "两个都试了"),
                             user(1217000, "还是不行 🤣"))
        self.assertEqual(first["topic"], "多账号确认")
        self.assertFalse(first["handoff"])
        self.assertTrue(second["handoff"])
        reply, = chat(staff(0, "给你重置了，再试试"), user(1210000, "还是不行啊"))
        self.assertEqual(reply["topic"], "重置后复查")
        self.assertTrue(reply["handoff"])
        self.assertNotIn("登录密码", reply["reply"])
        self.assertIn("重置", reply["reply"])

    def test_traffic_history_and_cycle_questions_progress(self):
        rows = chat("流量明细怎么看以前的 我感觉没用这么多啊", "现在只能看到12月",
                    "现在只剩4gb流量 30天是从哪一天算起", gap=55000)
        self.assertTrue(all(r["outcome"] == "answered" for r in rows))
        self.assertEqual(rows[1]["topic"], "明细范围")
        self.assertIn("生效日", rows[2]["reply"])
        self.assertNotEqual(rows[0]["reply"], rows[2]["reply"])

    def test_one_clarification_does_not_suppress_renewed_urgency(self):
        for messages in (("回复", "人工"), ("给个苹果账号", "现在回复我", "现在回复我"),
                         ("重新发我一份", "里面的还是没用", "还是没用")):
            with self.subTest(messages=messages):
                rows = chat(*messages)
                self.assertFalse(rows[-2]["handoff"])
                self.assertTrue(rows[-1]["handoff"])

    def test_unknown_website_waits_for_a_site_name(self):
        rows = chat("最新地址", "现在回复我", "最新地址", "兔子")
        self.assertFalse(any(r["handoff"] or "http" in (r["reply"] or "") for r in rows[:3]))
        self.assertEqual(rows[-1]["topic"], "网站主站")
        self.assertIn("https://", rows[-1]["reply"])

    def test_agent_identity_and_human_request(self):
        self.assertFalse(chat("人工智能可以回答吗")[0]["handoff"])
        self.assertFalse(chat("我不想转人工了")[0]["handoff"])
        self.assertTrue(chat("人工智能解决不了，转人工")[0]["handoff"])
        request, = chat("请问是人工吗")
        self.assertIn("智能客服", request["reply"])
        self.assertTrue(request["handoff"])

    def test_update_guidance_has_a_bounded_second_step(self):
        q = "我要用苹果账号更新app"
        self.assertTrue(chat(q, q, gap=119999)[1]["repeat"])
        for gap in (120000, 1831000, 3599999):
            with self.subTest(gap=gap):
                first, second = chat(q, q, gap=gap)
                self.assertNotEqual(first["reply"], second["reply"])
                self.assertIn("不要卸载", second["reply"])
                self.assertIn("每30分钟", second["reply"])
        for rows in (chat(q, q, gap=3600000), chat(q, "问题已经解决了", q),
                     chat(q, staff(600000, "好的"), user(1700000, q))):
            self.assertEqual(rows[0]["reply"], rows[-1]["reply"])

    def test_refund_request_after_policy_or_failed_attempts(self):
        policy, action = chat("能退款吗", "我要退款", gap=5587000)
        self.assertFalse(policy["handoff"])
        self.assertTrue(action["handoff"])
        self.assertNotEqual(policy["reply"], action["reply"])
        failed, = chat("我试过了，还是不行，给我退款")
        self.assertTrue(failed["handoff"])
        self.assertIn("之前的尝试", failed["reply"])

    def test_confirmation_of_store_failure_does_not_lead_to_another_tutorial(self):
        for failure in ("密码不对", "两个账号都提示密码错误", "登录时就报错", "无法登录",
                        "这两个都被锁了", "有没有新的帐号。"):
            for gap in (5000, 145000):
                with self.subTest(failure=failure, gap=gap):
                    first, explain, result = chat("苹果账号登录不了", "我还没到期", failure, gap=gap)
                    self.assertIn("每30分钟", first["reply"])
                    self.assertNotIn("刷新教程", explain["reply"])
                    self.assertEqual((result["topic"], result["outcome"]), ("商店复查", "handoff"))
                    self.assertNotIn("忘记密码", result["reply"])
        for other in ("我自己的苹果账号密码错误", "我说的是网站密码", "如果密码不对怎么办", "已经解决了"):
            self.assertNotEqual(chat("苹果账号登录不了", "我还没到期", other)[-1]["topic"], "商店复查")

    def test_handoff_before_another_call_for_staff(self):
        rows = chat("为什么账号都是无效的？", "登录不上", "我登陆不了你们的商店ID", "人呢", gap=45000)
        self.assertEqual([r["outcome"] for r in rows], ["answered", "answered", "handoff", "paused"])
        self.assertNotIn("每30分钟", rows[1]["reply"])
        rows = chat("给的两个帐号都登陆不了", "没到期啊", "hi", "有没有新的帐号", "人工在否", gap=155000)
        self.assertEqual(rows[-2]["topic"], "商店复查")
        self.assertEqual(rows[-1]["outcome"], "paused")

    def test_remaining_days_do_not_replace_the_store_problem(self):
        first, clarify, detail, request = chat("Apple账号显示失败", "我没有过期", "还有20天", "你好人工客服")
        self.assertIn("每30分钟", first["reply"])
        self.assertIn("App Store", clarify["reply"])
        self.assertEqual(detail["topic"], "资料补充")
        self.assertIsNone(detail["reply"])
        self.assertTrue(request["handoff"])
        self.assertIn("登录", request["reply"])
        self.assertNotIn("订单号", request["reply"])

    def test_confirmed_login_failure_and_reset_handling(self):
        rows = chat("登录界面一直转圈", "没过期啊", "登录不了", gap=195000)
        self.assertEqual([r["topic"] for r in rows], ["登录异常", "登录状态核对", "登录复查"])
        self.assertTrue(rows[-1]["handoff"])
        reply = chat(staff(0, "你用那个苹果账号"), user(1000000, "两个都试了"),
                     user(1011000, "两个都登录不上"))[-1]
        self.assertTrue(reply["handoff"])
        for msg in ("已经好了", "流量恢复了", "请问怎么重置密码"):
            self.assertNotEqual(chat(staff(0, "给你重置了，再试试"), user(1210000, msg))[-1]["topic"], "重置后复查")

    def test_specific_login_location_and_non_system_cases(self):
        history = [staff(0, "你用那个苹果账号"), user(1200000, "为什么我手机一直显示这个")]
        for msg in ("我不小心登到设置里了", "我在设置里登录的", "账号显示在设置顶部"):
            row = chat(*history, user(1210000, msg))[-1]
            self.assertEqual((row["topic"], row["handoff"]), ("误登系统账号", True))
        for msg in ("我没在设置里登录", "只在App Store", "系统设置里是我自己的账号"):
            self.assertNotEqual(chat(*history, user(1210000, msg))[-1]["topic"], "误登系统账号")

    def test_registration_and_update_are_distinct_from_requesting_an_id(self):
        register, = chat("怎么注册美区ID")
        self.assertEqual(register["topic"], "苹果注册")
        self.assertIn("注册说明", register["reply"])
        self.assertIn("更新应用", chat("没有国外账号无法更新")[0]["reply"])
        self.assertNotEqual(chat("怎么注册网站账号")[0]["topic"], "苹果注册")

    def test_code_source_survives_term_correction(self):
        history = ["验证码在哪里看", "没有过期啊"]
        self.assertIn("收件箱", chat(*history, "网站邮箱")[-1]["reply"])
        self.assertIn("取消操作", chat(*history, "App Store")[-1]["reply"])
        self.assertTrue(chat(*history, "还是收不到")[-1]["handoff"])

    def test_multiple_failures_after_diagnosis_survive_context_expiry(self):
        for message in ("Clash重新安装了最新版本还是不行", "试了所有节点，重装以后还是用不了",
                        "我卸载重装还是卡死，全部节点都试过了", "客户端重装后还是不行怎么办？"):
            with self.subTest(message=message):
                result = chat("复制导入报错", user(1600000, message))[-1]
                self.assertTrue(result["handoff"])
                self.assertNotIn("购买套餐", result["reply"])
        for message in ("如果我重装Clash还是不行怎么办", "还没重装客户端还是用不了",
                        "Clash重装还是不行，后来好了", "我需要重装客户端吗"):
            self.assertFalse(chat(message)[0]["handoff"])
        self.assertEqual(chat("小火箭重装了还是不行，给我退款")[0]["topic"], "退款")

    def test_intermittent_failure_is_not_another_first_connection_guide(self):
        outage, repeated = chat("又全挂了，能用了一会，现在又全都不能用了",
                                "三天两头都不能用", gap=8000000)
        self.assertEqual(outage["topic"], "网络变化")
        self.assertNotEqual(outage["reply"], repeated["reply"])
        self.assertTrue(repeated["handoff"])
        self.assertFalse(chat("最近三天两头都不能用，现在好了")[0]["handoff"])

    def test_latency_and_web_access_follow_the_question_actually_asked(self):
        prefix = ["连接不上", "我没过期啊"]
        rows = chat(*prefix, "能解决吗", "节点全部都是延迟", "都是超时", "两边都失败了")
        self.assertIn("毫秒", rows[-3]["reply"])
        self.assertIn("热点", rows[-2]["reply"])
        self.assertTrue(rows[-1]["handoff"])
        self.assertFalse(any(r["repeat"] for r in rows))
        self.assertTrue(chat(*prefix, "超时", "都是超时")[-1]["handoff"])
        self.assertEqual(chat(*prefix, "连上但网页打不开")[-1]["topic"], "网页访问排查")
        self.assertEqual(chat(*prefix, "官网打不开")[-1]["topic"], "确认网站")

    def test_charged_but_order_pending_after_question_and_in_bursts(self):
        for message in ("钱扣了，订单还是待支付", "微信支付成功，订单还是待支付"):
            for gap in (5000, 500):
                with self.subTest(message=message, gap=gap):
                    row = chat("付款页面显示二维码失效", "试好几次了", message, gap=gap)[-1]
                    self.assertEqual((row["topic"], row["outcome"]), ("到账核实", "handoff"))
        self.assertFalse(chat("付款二维码失效", "试好几次了", "没有扣款")[-1]["handoff"])

    def test_month_supplied_after_history_request_is_not_ignored(self):
        question, = chat("我买了半年，显示已使用80%的流量，这个比例是指什么")
        self.assertIn("20%", question["reply"])
        self.assertNotIn("订单", question["reply"])
        for message in ("请帮我查11月的", "上个月", "不能切换月份"):
            row = chat("流量明细怎么看以前的", "现在只能看到12月", message)[-1]
            self.assertEqual((row["topic"], row["handoff"]), ("权益核实", True))

    def test_repeated_nudge_while_waiting_for_site_name(self):
        for gap in (5000, 160000):
            for follow in ("现在回复我", "不记得"):
                row = chat("最新地址", "现在回复我", follow, gap=gap)[-1]
                self.assertTrue(row["handoff"])
                self.assertNotIn("https://", row["reply"])
        self.assertEqual(chat("备用网址", "现在回复我", "兔子")[-1]["topic"], "网站备用入口")
