"""Synthetic store and device-security regressions, including coalesced turns."""

import unittest

from replay import replay_session
from support import route
from tests.test_replay import user


def chat(*parts, gap=6000):
    rules = {"clash": "安卓下载", "账号": "普通账号指引", "登录": "普通登录指引"}
    return replay_session([user(i * gap, text) for i, text in enumerate(parts)], rules)


class RecentStoreTests(unittest.TestCase):
    def test_repeated_account_request_after_the_short_cooldown(self):
        first, follow, duplicate, expired = replay_session([
            user(0, "苹果账号"), user(354492, "苹果账号"), user(360000, "苹果账号"), user(970000, "苹果账号")
        ], {})
        self.assertIn("卡在哪一步", follow["reply"])
        self.assertIn("每30分钟自动更新一次", follow["reply"])
        self.assertNotEqual(follow["reply"], first["reply"])
        self.assertTrue(duplicate["repeat"])
        self.assertEqual(expired["reply"], first["reply"])
        self.assertTrue(chat("苹果账号", "苹果账号")[-1]["repeat"])

    def test_alert_while_already_logged_out_is_a_security_handoff(self):
        for report in (
            "我只在 App Store 登录过的，现在已经退出登上自己的账号了，还是时不时给我弹",
            "退出商店 ID 后一直弹出异常登录",
            "App Store 已经退出了，仍然一直弹窗",
            "我只登录商店，没在系统设置里登录，已经退出了但还是会弹",
            "已经退出过了但是还有弹窗，能帮我删除受信设备吗",
            "受信设备还是没有删除，今天还是有弹窗",
            "能不能在这个 ID 里删除我的信任设备",
            "麻烦帮我把我的设备移除吧，一直在弹窗",
            "可以删掉我的设备吗，别人登录的时候一直给我弹信息",
        ):
            with self.subTest(report=report):
                first, next_turn = chat(report, "还有提示")
                self.assertEqual((first["topic"], first["outcome"]), ("登录安全复查", "handoff"))
                self.assertIn("不能代您移除", first["reply"])
                self.assertIn("不要提供密码或验证码", first["reply"])
                self.assertEqual(next_turn["outcome"], "paused")

    def test_ambiguous_alert_after_switching_back(self):
        first, next_turn = chat("我登录上了 然后退出换回我自己的了 为什么一直显示弹出来这个", "老弹出不同地方的")
        self.assertIn("还是其他应用", first["reply"])
        self.assertEqual(next_turn["outcome"], "handoff")
        self.assertFalse(chat("我已经换回自己的账号了，不再弹窗了")[0]["handoff"])

    def test_new_request_after_logout_is_not_a_duplicate_warning(self):
        first = "登录苹果商店没成功，重新登录自己的 ID 后一直弹出这个，有风险吗"
        parts = (first, "商店已经退出了", "能不能在这个 ID 里删除我的信任设备")
        start, updated, final = chat(*parts)
        self.assertFalse(start["handoff"])
        self.assertIn("不用重复登录", updated["reply"])
        self.assertNotEqual(start["reply"], updated["reply"])
        self.assertFalse(final["repeat"])
        self.assertEqual(final["topic"], "登录安全复查")
        self.assertTrue(final["handoff"])
        merged, = chat(*parts, gap=300)
        self.assertEqual(merged["outcome"], "handoff")
        self.assertEqual(merged["reply"], final["reply"])
        self.assertTrue(chat(first, "还是有弹窗")[-1]["handoff"])

    def test_negative_location_does_not_override_a_second_confirmed_report(self):
        for report in ("没有登录 iCloud", "没登录过系统设置", "不是在手机设置里登录的", "非系统登录",
                       "没有在系统设置中登录共享账号", "只在商店登录，不是系统设置登录",
                       "只登录苹果商店，系统设置是自己的", "手机设置没有登录过共享账号"):
            with self.subTest(report=report):
                self.assertFalse(route(report, {}, "登录提醒").handoff)
                self.assertNotEqual(route(report, {}).topic, "误登系统账号")
        for report in ("没有登录 iCloud，但是我误登了系统设置", "我登录了系统设置，但是没登 iCloud",
                       "没登录过系统设置，但系统设置顶部出现了别人的账号",
                       "不小心登录了 iCloud，帮我移除受信设备"):
            with self.subTest(report=report):
                answer = route(report, {})
                self.assertEqual(answer.topic, "误登系统账号")
                self.assertTrue(answer.handoff)

    def test_no_false_alarm_and_privacy_has_priority(self):
        for text in ("如果退出 App Store 后还是一直弹窗怎么办", "不用帮我删除受信任设备",
                     "我怎么自己删除受信设备", "我已经退出了，现在没有登录请求了",
                     "受信任设备已经删除，不再弹窗", "商店已退出，现在没有弹窗了", "导入时一直弹窗"):
            with self.subTest(text=text):
                self.assertFalse(route(text, {}, "登录提醒").handoff)
        hidden = route("验证码123456，请删除受信设备", {})
        self.assertTrue(hidden.silent)
        self.assertIsNone(hidden.content)
        self.assertEqual(route("转人工，帮我删除受信设备", {}).topic, "人工")

    def test_store_search_does_not_fall_back_to_android(self):
        for text in ("切换了账号，但在 App Store 上找不到 Clash", "苹果商店搜不到小火箭"):
            result, = chat(text)
            self.assertEqual(result["topic"], "商店搜索")
            self.assertIn("iOS", result["reply"])
            self.assertIn("商店地区", result["reply"])
            self.assertNotIn("安卓", result["reply"])
        for text in ("安卓手机找不到 Clash", "App Store 已下载，找不到 Clash 的配置", "找不到 Clash 的订阅"):
            self.assertNotEqual(route(text, {}).topic, "商店搜索")

    def test_identifying_the_store_accounts_after_reporting_a_lock(self):
        for gap in (300, 6000):
            rows = chat("这2个账号都提示被锁定了无法使用", "APP STORE 外网账号，你们网站里的2个", gap=gap)
            if gap == 6000:
                self.assertEqual(rows[0]["topic"], "登录排查")
            self.assertEqual(rows[-1]["topic"], "商店登录")
            self.assertIn("每30分钟自动更新一次", rows[-1]["reply"])
            self.assertNotIn("忘记密码", rows[-1]["reply"])
            self.assertFalse(rows[-1]["handoff"])

    def test_refresh_time_uses_tutorial_only(self):
        for question in ("账号几点更新啊", "请问苹果 ID 几点自动更新？", "共享账号一般几点更换"):
            reply, = chat(question)
            self.assertEqual(reply["topic"], "账号更新时间")
            for expected in ("每30分钟自动更新一次", "付费", "刷新", "iOS 教程"):
                self.assertIn(expected, reply["reply"])
            for secret in ("@", "http", "账号：", "密码："):
                self.assertNotIn(secret, reply["reply"])
        for question in ("网站账号几点更新", "账号流量几点更新啊", "我的套餐几点更新"):
            self.assertNotEqual(route(question, {}).topic, "账号更新时间")
