"""Synthetic turns only, no transport or user configuration."""

import unittest

from dialogue import context_summary, decide_turn, is_device_detail, is_resolved, remember_turn
from support import CONTEXT_SECONDS, MANUAL_PAUSE_SECONDS, TRANSFER_REQUEST_SECONDS, Reply, record_handoff


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.session = {}
        self.now = 0

    def turn(self, text, reply=None, repeat=False):
        self.now += 1
        before = dict(self.session)
        rules = {"苹果": "generic iOS", "人工": "转给客服", "卡|慢": "速度建议"}
        answer = reply or decide_turn(text, self.session, rules, self.now)
        self.assertEqual(self.session, before)
        remember_turn(self.session, text, answer, self.now, repeat=repeat)
        if answer.content and not repeat:
            self.session["lastAutoReply"] = (answer.topic, self.now)
        return answer

    def test_store_question_survives_acknowledgements_greetings_and_model(self):
        self.assertEqual(self.turn("苹果账号").topic, "苹果账号")
        self.assertEqual(self.turn("已付费").topic, "购买后查看")
        self.assertTrue(self.turn("好的").silent)
        self.assertEqual(self.turn("在吗").topic, "问候")
        self.turn("另外一句话", Reply("AI", "模型的回答"))
        answer = self.turn("密码不对")
        self.assertEqual(answer.topic, "商店登录")
        self.assertIn("每30分钟", answer.content)
        self.assertTrue(self.turn("密码还是不对").handoff)

    def test_new_question_supersedes_apple_and_does_not_cross_sessions(self):
        self.turn("苹果账号")
        self.assertNotEqual(decide_turn("密码不对", {}, {}, self.now).topic, "商店登录")
        self.assertEqual(self.turn("还是没有节点").topic, "导入失败")
        self.assertNotIn("苹果", context_summary(self.session, self.now))
        self.assertEqual(self.turn("密码不对").topic, "登录排查")
        self.assertEqual(self.turn("我要退款").topic, "退款")

    def test_explicit_login_correction_replaces_the_store_topic(self):
        self.turn("苹果账号")
        self.turn("密码不对")
        self.assertEqual(self.turn("我说的是网站密码").topic, "网站登录")
        self.assertEqual(self.turn("密码不对").topic, "网站密码")

    def test_do_not_ask_for_a_symptom_already_provided(self):
        self.turn("节点全部超时")
        question = self.turn("我是苹果手机")
        self.assertIn("热点", question.content)
        self.assertNotIn("没有节点", question.content)
        self.assertTrue(self.turn("移动").silent)
        self.assertIn("节点超时", context_summary(self.session, self.now))
        self.assertTrue(self.turn("都超时").handoff)
        self.session.clear()
        self.turn("连不上")
        self.turn("安卓手机")
        self.turn("电信")
        self.assertEqual(self.turn("全部超时").topic, "网络对照结果")

    def test_switching_device_does_not_inherit_attempts(self):
        self.turn("苹果手机节点全部超时")
        self.turn("换了热点")
        self.turn("现在用安卓手机没有节点")
        summary = context_summary(self.session, self.now)
        self.assertIn("安卓", summary)
        self.assertIn("列表为空", summary)
        self.assertNotIn("换网", summary)
        self.assertNotIn("iOS", summary)

    def test_success_clears_the_previous_step(self):
        self.turn("苹果账号")
        self.assertTrue(self.turn("好了，谢谢").silent)
        self.assertEqual(context_summary(self.session, self.now), "")
        self.assertEqual(self.turn("密码不对").topic, "登录排查")
        self.turn("连不上")
        self.assertTrue(self.turn("换了热点可以了，谢谢").silent)
        self.assertEqual(context_summary(self.session, self.now), "")

    def test_resolution_clears_cooldown_without_losing_payment_guard(self):
        self.turn("连不上")
        self.session.update(lastPaymentAt=1, recentReplies={b"cooldown": 1}, lastImageAt=1, lastMissAt=1)
        for answer in ("还没解决了", "换了热点还没解决了", "换了热点也不能用了", "已经解决了吗？", "我安装好了"):
            self.assertFalse(is_resolved(answer))
        self.assertTrue(self.turn("谢谢，已经解决了").silent)
        self.assertEqual(self.session, {"lastPaymentAt": 1})

    def test_device_detail_is_anchored(self):
        for text in ("我是苹果手机", "电信", "苹果手机，联通", "安卓手机", "我用的是移动宽带", "苹果手机\n联通"):
            self.assertTrue(is_device_detail(text))
        for text in ("苹果账号", "苹果手机密码不对", "移动端无法使用", "不是联通", "联通？"):
            self.assertFalse(is_device_detail(text))

    def test_cooldown_or_small_talk_does_not_refresh_context(self):
        self.turn("付款失败")
        self.now += 40
        self.turn("付款失败", repeat=True)
        self.now = CONTEXT_SECONDS - 2
        self.turn("在吗")
        self.assertTrue(self.turn("谢谢").silent)
        self.assertNotEqual(self.turn("已扣款").topic, "到账核实")

    def test_staff_acknowledgement_preserves_only_active_request(self):
        record_handoff(self.session, "到新站注册后我给您转移套餐", self.now)
        record_handoff(self.session, "好的", self.now + 10)
        self.now += MANUAL_PAUSE_SECONDS + 10
        self.turn("在吗")
        self.assertEqual(self.turn("注册好了").topic, "迁移核实")
        record_handoff(self.session, "好的", self.now + TRANSFER_REQUEST_SECONDS)
        self.assertIsNone(self.session["staffTopic"])

    def test_assisted_transfer_persists_across_different_setup_steps(self):
        record_handoff(self.session, "已转移", self.now)
        self.now += MANUAL_PAUSE_SECONDS
        for fragment in ("又不行了", "怎么导入", "教程在哪里", "找不到最后一步", "怎么重新导入"):
            with self.subTest(fragment=fragment):
                answer = self.turn(fragment)
                self.assertIn("新站", answer.content)
                self.assertNotIn("原网站", answer.content)
                self.assertFalse(answer.check_renewal)
        self.assertEqual(decide_turn("新站没有套餐", self.session, {}, self.now).topic, "迁移后核实")
        self.assertEqual(self.turn("苹果账号").topic, "苹果账号")
        self.assertNotIn("新站", context_summary(self.session, self.now))

    def test_device_carrier_and_steps_form_one_troubleshooting_case(self):
        self.turn("我连不上")
        self.assertEqual(self.turn("我是苹果手机").topic, "网络信息补充")
        self.assertTrue(self.turn("中国移动").silent)
        self.assertEqual(self.turn("我试过热点").topic, "排查结果确认")
        self.assertTrue(self.turn("已经换了热点").silent)
        self.turn("重启过了", repeat=True)
        answer = self.turn("还是超时")
        self.assertTrue(answer.handoff)
        self.assertFalse(answer.check_renewal)
        self.assertNotIn("运营商", answer.content)
        summary = context_summary(self.session, self.now)
        for label in ("iOS", "移动", "换网", "重启"):
            self.assertIn(label, summary)

    def test_install_progress_and_clarification(self):
        self.assertEqual(self.turn("一键导入没反应").topic, "导入未跳转")
        self.assertEqual(self.turn("我已经装了").topic, "安装后导入")
        self.assertTrue(self.turn("还是没反应").handoff)
        self.session.clear()
        self.turn("他为什么下载这么慢")
        self.assertEqual(self.turn("啥").topic, "速度澄清")
        self.assertEqual(self.turn("我说这个APP下载的").topic, "下载速度")

    def test_only_positive_handoff_requests_take_priority(self):
        for text in ("不用转人工了", "先别转人工", "不用给我转接人工客服", "我不是找人工"):
            self.assertTrue(self.turn(text).silent)
        self.assertEqual(self.turn("我不是要人工，我是想找教程").topic, "使用教程")
        self.assertTrue(self.turn("不要人工，算了还是转人工吧").handoff)

    def test_request_history_is_bounded_and_allowlisted(self):
        self.turn("苹果手机连不上，联通")
        for message in ("user@example.test", "密码:ExampleOnly123", "https://example.test"):
            self.assertTrue(self.turn(message).silent)
            self.assertNotIn(message, str(self.session))
        self.session["lastPaymentAt"] = self.now
        self.assertIn("尚未核实", context_summary(self.session, self.now))
        self.assertNotIn("iOS", context_summary(self.session, self.now + CONTEXT_SECONDS))
        self.turn("private", Reply("私有关键词", "private answer"))
        self.assertNotIn("私有关键词", str(self.session["dialogue"]))
        self.assertNotIn("私有关键词", context_summary(self.session, self.now))
        self.assertNotIn("私有关键词", context_summary(self.session, self.now + CONTEXT_SECONDS))

    def test_handoff_clears_old_history_and_limits_password_follow_up(self):
        self.turn("连不上")
        self.session.update(lastPaymentAt=1, recentReplies={}, lastImageAt=1, lastMissAt=1)
        record_handoff(self.session, "密码要改成什么", self.now)
        for key in ("dialogue", "lastPaymentAt", "lastImageAt", "lastAutoReply", "recentReplies", "lastMissAt"):
            self.assertNotIn(key, self.session)
        self.now += MANUAL_PAUSE_SECONDS
        self.assertEqual(self.turn("ExampleOnly123").topic, "敏感资料")
        self.assertNotIn("ExampleOnly123", str(self.session))
        record_handoff(self.session, None, self.now)
        self.assertIsNone(self.session["staffTopic"])
