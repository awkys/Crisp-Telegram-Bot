"""Anonymous regression scenarios. Only synthetic examples, no saved transcripts."""

import unittest

from replay import replay_session
from support import route


RULES = {"体验|试用": "试用说明", "续费|购买|套餐|升级": "下单说明", "苹果|ios": "设备通用说明",
         "导入|连接失败|节点": "连接说明", "GPT": "应用通用说明", "你好": "欢迎语"}


def turns(*parts, wait=6000):
    now = 10000
    rows = []
    for text in parts:
        if isinstance(text, int):
            now += text
            continue
        human = text.startswith("客服/")
        rows.append({"timestamp": now, "type": "text", "from": "operator" if human else "user",
                     "content": text[3:] if human else text})
        now += wait
    return replay_session(rows, RULES)


class ReplayQualityTests(unittest.TestCase):
    def test_installation_failure_greetings_and_staff_request(self):
        for wait in (900, 6000):
            rows = turns("我现在下载完了", "但是软件打不开", "你好", 6000,
                         "我现在app下载完了", "但是打不开", "这是什么原因", "你好", "转人工",
                         "你好", "还在吗", wait=wait)
            self.assertEqual(sum(r["handoff"] for r in rows), 1)
            self.assertEqual(rows[-1]["outcome"], "paused")
            self.assertNotIn("下单说明", [r["reply"] for r in rows])
            self.assertLessEqual(sum(r["topic"] == "问候" and bool(r["reply"]) for r in rows), 1)

    def test_device_switch_and_explicit_resolution(self):
        rows = turns("买了", "手机可以用", "电脑打不开", "好的可以用了")
        self.assertEqual(rows[1]["outcome"], "handled")
        self.assertIn("Windows", rows[2]["reply"])
        self.assertNotIn("购买", rows[2]["reply"])
        self.assertFalse(rows[3]["reply"])

    def test_payment_is_a_step_not_a_second_installation_guide(self):
        rows = turns("怎么下载软件", "客服/您是否已购买", 660000,
                     "先买套餐才能下载吗", "我购买了然后呢", "登上去一直显示出错")
        self.assertEqual([r["topic"] for r in rows], ["使用教程", "开通前咨询", "开通与导入", "登录排查"])
        self.assertNotEqual(rows[0]["reply"], rows[2]["reply"])
        self.assertIn("App Store", rows[-1]["reply"])

    def test_explicit_manual_operations_are_handoffs(self):
        for text in ("麻烦帮我重置流量", "请将费用退回", "申请退款", "帮我注销账号", "你们看不到我续费了吗"):
            with self.subTest(text=text):
                first, follow = turns(text, "您好")
                self.assertTrue(first["handoff"])
                self.assertEqual(follow["outcome"], "paused")
        for text in ("如何自己重置流量", "暂时不需要重置流量", "我不想申请退款，我要升级", "如何申请退款",
                     "如果付费后才可以用吗", "我已购买，怎么下载"):
            with self.subTest(text=text):
                self.assertFalse(turns(text)[0]["handoff"])

    def test_invoice_followup_does_not_disappear_into_cooldown(self):
        a, b = turns("可以开发票吗", "你能开发票吗！")
        self.assertEqual(a["topic"], "订单凭证")
        self.assertEqual(b["topic"], "开票核实")
        self.assertTrue(b["handoff"])
        self.assertFalse(b["repeat"])

    def test_repeated_failure_requires_a_real_prior_answer(self):
        a, b = turns("订阅导入失败", "试过了，依旧订阅导入失败")
        self.assertTrue(a["reply"])
        self.assertTrue(b["handoff"])
        self.assertIn("不用重复", b["reply"])
        for follow in ("订阅导入失败", "如果依旧订阅导入失败怎么办"):
            with self.subTest(follow=follow):
                self.assertFalse(turns("订阅导入失败", follow)[-1]["handoff"])
        one, = turns("节点超时", "节点超时", wait=200)
        self.assertFalse(one["handoff"])
        self.assertEqual(one["indices"], [0, 1])

    def test_same_question_after_staff_is_not_a_greeting(self):
        rows = turns("客服/换手机流量导入", 660000, "请问怎么流量导入？",
                     "客服/设置为系统代理", 660000, "是在哪点")
        self.assertEqual(rows[0]["topic"], "热点导入")
        self.assertIn("系统代理", rows[-1]["reply"])
        self.assertNotEqual(turns("是在哪点")[0]["topic"], "代理设置")
        self.assertEqual(turns("客服/设置为系统代理", "是在哪点")[0]["outcome"], "paused")

    def test_do_not_send_the_same_clarification_after_a_network_test(self):
        rows = turns("连不上", "热点", "怎么解决")
        self.assertEqual(rows[-1]["topic"], "线路范围")
        self.assertIn("热点", rows[-1]["reply"])
        self.assertTrue(turns("连不上", "换日本的节点还是这样啊")[-1]["handoff"])
        self.assertNotIn("试用", turns("很多节点很慢", "非常影响使用体验")[-1]["reply"])

    def test_store_questions_do_not_trigger_generic_download_or_connection_replies(self):
        for text, topic in (
            ("我自己的美区账号下载软件为什么要钱", "商店下载费用"),
            ("港区商店搜不到GPT", "商店搜索"),
            ("苹果商店界面怎么变成英文了", "商店语言"),
            ("没有台区手机号怎么注册苹果ID呢", "个人苹果账号"),
            ("手机和平板用不同客户端会互相影响吗", "设备限制"),
        ):
            with self.subTest(text=text):
                reply = route(text, RULES)
                self.assertEqual(reply.topic, topic)
                self.assertNotIn("http", reply.content)
        check = route("App Store 登录为什么提示验证码", RULES)
        self.assertIn("不要", check.content)
        self.assertNotIn("网站邮箱验证", check.content)
        self.assertTrue(turns("共享账号提示冻结", "共享账号又冻结了")[-1]["handoff"])

    def test_payment_and_quota_questions_do_not_prompt_repayment(self):
        landed = route("支付宝已付款成功，微信提示付款失败", RULES)
        self.assertIn("不要再", landed.content)
        self.assertEqual(route("支付宝付款失败，微信也支付失败", RULES).topic, "支付失败")
        self.assertEqual(route("流量可以结转吗", RULES).topic, "流量结转")
        self.assertTrue(turns("续费之后经常出现这个问题")[-1]["handoff"])

    def test_login_failure_is_not_an_update_and_a_question_mark_is_not_hello(self):
        self.assertTrue(turns("我登录后仍然无法工作")[0]["handoff"])
        self.assertEqual(turns("升级后才出现这个")[0]["topic"], "更新后故障")
        last = turns("下载完了", "找不到图标了", "？")[-1]
        self.assertEqual(last["outcome"], "pending")
        self.assertIsNone(last["reply"])

    def test_reimport_after_a_question_records_the_step(self):
        row, = turns("节点没有网速？我已经重新导入了配置")
        self.assertEqual(row["topic"], "导入后连接")
        self.assertIn("已尝试 重新导入", row["summary"])
        self.assertNotIn("已尝试", turns("没有重新导入，连接不上")[0]["summary"])
