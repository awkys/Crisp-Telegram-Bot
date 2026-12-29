"""Anonymised variants of network conversations and counterexamples."""

import unittest

from network_followup import network_followup
from support import Reply, compact, route


class NetworkFollowupTests(unittest.TestCase):
    def answer(self, message, prior=None):
        rules = {"试用|体验": "试用方案", "用不了|节点": "通用排查", "gpt": "应用介绍"}
        routed = route(message, rules, prior)
        return network_followup(compact(message), prior, routed) or routed

    def test_experience_is_not_a_trial_request(self):
        for prior in (None, "连接故障", "速度与选线"):
            with self.subTest(prior=prior):
                reply = self.answer("已经严重影响我的使用体验！", prior)
                self.assertEqual(reply.topic, "线路范围" if prior else "问题澄清")
                self.assertNotIn("试用", reply.content)
        self.assertEqual(self.answer("有免费试用可以体验吗", "连接故障").topic, "试用")

    def test_following_an_app_comparison_a_failed_node_switch_needs_review(self):
        first = self.answer("GPT 反复重新连接")
        self.assertEqual(first.topic, "应用访问")
        second = self.answer("那用 Claude 呢？", first.topic)
        self.assertEqual(second.topic, "应用对比")
        last = self.answer("换日本的线路还是这样啊", second.topic)
        self.assertTrue(last.handoff)
        self.assertIn("不用重复", last.content)
        self.assertNotIn("更新订阅", last.content)
        self.assertFalse(last.check_renewal)

    def test_regional_outage_following_a_network_complaint(self):
        follow = self.answer("什么原因？", "网络变化")
        self.assertIn("节点", follow.content)
        self.assertEqual(follow.topic, "线路范围")
        self.assertTrue(self.answer("上午到现在美区的都用不了", follow.topic).handoff)
        self.assertFalse(self.answer("美区的都用不了", "商店登录").handoff)
        self.assertFalse(self.answer("美区节点都用不了吗？", "网络变化").handoff)
        self.assertFalse(self.answer("上午美国节点都不行，现在好了", "线路范围").handoff)
        self.assertFalse(self.answer("美区的账号都用不了", "连接故障").handoff)
        self.assertEqual(self.answer("要么掉线要么慢得要死", "连接故障").topic, "线路范围")

    def test_understand_import_and_connected_steps(self):
        reply = self.answer("我的 iPad 上节点没有网速，已经重新导入过了")
        self.assertEqual(reply.topic, "导入后连接")
        self.assertIn("是否显示已连接", reply.content)
        self.assertIn("报错", reply.content)
        self.assertFalse(reply.check_renewal)
        self.assertNotEqual(self.answer("节点没有网速，还没重新导入过").topic, "导入后连接")
        self.assertNotEqual(self.answer("节点没有网速，重新导入失败").topic, "导入后连接")

    def test_multi_page_failure_is_not_an_enquiry_about_the_service_url(self):
        reply = self.answer("用 Mac 怎么联网？浏览器好多网页都打不开")
        self.assertEqual(reply.topic, "网页访问排查")
        self.assertIn("普通网页", reply.content)
        self.assertNotIn("域名", reply.content)
        self.assertEqual(self.answer("苹果电脑打不开原网站").topic, "网站入口")

    def test_mobile_data_import_is_distinct_from_quota(self):
        for prior in ("人工网络排查", "网络对照结果", "导入失败"):
            reply = self.answer("您好，怎么流量导入？", prior)
            self.assertEqual(reply.topic, "热点导入")
            self.assertIn("手机的个人热点", reply.content)
            self.assertIn("移动数据", reply.content)
            self.assertIn("勿发送", reply.content)
        self.assertNotEqual(self.answer("怎么流量导入？", "流量核对").topic, "热点导入")
        self.assertNotEqual(self.answer("怎么重置流量？", "人工网络排查").topic, "热点导入")

    def test_completed_hotspot_test_should_not_restart_checklist(self):
        for prior in (None, "连接故障", "人工网络排查", "热点导入"):
            for text in ("连上手机热点也不行", "连上个人热点也连不上，怎么办？"):
                reply = self.answer(text, prior)
                self.assertTrue(reply.handoff)
                self.assertNotIn("切换", reply.content)
                self.assertIn("遮挡", reply.content)
        for text in ("我还没连上手机热点也不行", "如果连上手机热点也不行怎么办？",
                     "连上手机热点可以用了", "我换了节点正常了", "日本节点还是这样吗？",
                     "可以换别的节点吗", "我还没换其他节点还是这样"):
            with self.subTest(text=text):
                self.assertIsNone(network_followup(compact(text), "人工网络排查", Reply("连接故障", "旧建议")))

    def test_other_high_priority_replies_are_not_overwritten(self):
        for text in ("换了节点还是这样，能退款吗", "账号不能用，连上手机热点也不行", "转人工",
                     "刚才的验证码是 123456", "已解决"):
            with self.subTest(text=text):
                self.assertIsNone(network_followup(compact(text), "连接故障", route(text, {}, "连接故障")))
        for answer in (Reply("敏感资料", None, silent=True), Reply("人工", "接手", handoff=True)):
            self.assertIsNone(network_followup("连上手机热点也不行", "连接故障", answer))


if __name__ == "__main__":
    unittest.main()
