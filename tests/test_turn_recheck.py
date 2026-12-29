"""Redacted scenarios and negative controls for multi-turn review."""

import unittest

from replay import replay_session
from tests.test_replay import user


def chat(*parts, gap=6000):
    return replay_session([user(i * gap, text) for i, text in enumerate(parts)], {})


class RecheckTests(unittest.TestCase):
    def test_follow_up_requires_an_actual_reply_or_an_action(self):
        for parts, initial in (
            (("无法使用", "还是无法使用"), "连接故障"),
            (("网好卡电信的", "一样卡的不行现在"), "速度与选线"),
            (("苹果ID异常", "App Store账号显示异常", "iOS App Store账号显示异常"), "商店登录"),
            (("苹果ID登不上", "一直在登录页面加载中", "我还是登录不上你们的Apple ID"), "商店加载"),
            (("更改密码的网址打不开", "修改密码的网址打不开"), "密码链接排查"),
            (("更改密码的网址打不开", "重置密码的网址打不开"), "密码链接排查"),
            (("我改不了密码", "收不到重置密码邮件"), "网站密码"),
            (("我下载完了", "但是软件打不开", "但是打不开"), "启动排查"),
        ):
            with self.subTest(parts=parts):
                merged, = chat(*parts, gap=300)
                self.assertEqual((merged["topic"], merged["outcome"]), (initial, "answered"))
                separate = chat(*parts)
                self.assertEqual(separate[-1]["outcome"], "handoff")
                self.assertEqual(sum(r["handoff"] for r in separate), 1)
        for parts in (
            ("无法使用", "换了网络", "还是无法使用"),
            ("网很差", "全局和规则都很差"),
            ("节点连不上", "一键导入配置成功了，网络连不上，重启也没用"),
            ("节点一直用不了", "怎么弄都没用"),
            ("共享账号都不行", "被锁定了要重置密码"),
            ("苹果账号退出不了", "系统设置顶部"),
        ):
            with self.subTest(parts=parts):
                self.assertTrue(chat(*parts, gap=300)[-1]["handoff"])

    def test_version_questions_and_device_corrections(self):
        rows = chat("原来那个小火箭不能用了吗", "需要下载新的？", "？", "小火箭不能用了？")
        self.assertFalse(any(r["handoff"] for r in rows))
        self.assertIn("先不用卸载", rows[0]["reply"])
        self.assertIn("一致", rows[1]["reply"])
        self.assertTrue(rows[-1]["repeat"])
        rows = chat("苹果ID登不上", "还有个设备登录不上了", "AppleID账号", "这个账号验证失败了")
        self.assertIn("另一台设备", rows[1]["reply"])
        self.assertEqual([r["handoff"] for r in rows], [False, False, False, True])
        self.assertNotIn("每30分钟", rows[2]["reply"])
        for gap in (300, 6000):
            self.assertTrue(chat("这个是那个账号Apple ID", "不是Store账号", gap=gap)[-1]["handoff"])

    def test_attempts_are_not_hypotheses_or_a_recovery(self):
        for report in ("三个海外苹果账号都试了，全部一直转", "下载用的三个苹果账号都试过了，全部显示验证错误"):
            self.assertTrue(chat(report)[0]["handoff"])
        for report in ("三个苹果账号都试了，但不是登录失败", "如果几个苹果账号都试了，还登不上怎么办",
                       "几个苹果账号都试了，还是失败，但现在能用了"):
            for prior in ((), ("苹果账号",)):
                with self.subTest(report=report, prior=prior):
                    self.assertFalse(chat(*prior, report)[-1]["handoff"])
        recovered, = chat("导入配置成功了，网络连不上，重启也没用，后来好了")
        self.assertEqual(recovered["outcome"], "handled")
        self.assertTrue(chat("重启没用，后来好了，转人工")[0]["handoff"])
        self.assertTrue(chat("重启没用，后来好了，我要退款")[0]["handoff"])

    def test_nudges_only_escalate_when_a_clarification_stalls(self):
        for prefix in (("这个怎么处理",), ("苹果账号", "这个不行")):
            with self.subTest(prefix=prefix):
                rows = chat(*prefix, "你好", "在吗", "在吗")
                self.assertEqual([r["outcome"] for r in rows[-3:]], ["answered", "handoff", "paused"])
                self.assertFalse(chat(*prefix, "你好", "在吗", gap=300)[-1]["handoff"])
                self.assertFalse(chat(*prefix, "你好", "在吗", gap=121000)[-1]["handoff"])
                self.assertFalse(chat(*prefix, "你好", "谢谢", "可以用了", "在吗")[-1]["handoff"])
        self.assertFalse(any(r["handoff"] for r in chat("你好", "在吗", "在吗", "你好")))
        rows = replay_session([user(0, "这个怎么处理"), user(5000, "你好"), user(5200, "在吗")], {})
        self.assertFalse(any(r["handoff"] for r in rows))

    def test_explicit_merchant_warning_and_long_delay(self):
        for warning in ("微信提示商户收款帐号异常", "对方账户异常，无法支付", "提示收款异常"):
            for gap in (300, 6000):
                with self.subTest(warning=warning, gap=gap):
                    last = chat("无法支付", warning, gap=gap)[-1]
                    self.assertTrue(last["handoff"])
                    self.assertIn("停止付款", last["reply"])
        for line in ("不是商户收款账号异常", "如果商户收款账号异常怎么办", "我自己的账号异常",
                     "商户收款账户有问题，支付成功了", "我续费一个月没生效吗", "我续费一个月了没上去，已经正常了"):
            self.assertNotIn(chat(line)[-1]["topic"], {"收款异常核实", "到账核实"})
        self.assertTrue(chat("我续费已经一个多月了还没生效")[0]["handoff"])

    def test_login_and_purchase_are_different_tasks(self):
        for gap in (300, 6000):
            last = chat("登录苹果显示错误", "我买了套餐的", gap=gap)[-1]
            self.assertEqual(last["topic"], "登录排查")
            self.assertIn("登录", last["reply"])
            self.assertFalse(last["handoff"])
        first, repeated = chat("忘记密码了", "密码忘记了，登录不上无法续费")
        self.assertNotEqual(first["reply"], repeated["reply"])
        self.assertIn("哪一步", repeated["reply"])
        self.assertEqual(chat("网址登录不进去，全都试过了，帮我发个账号密码")[0]["topic"], "登录复查")
        self.assertFalse(chat("如果网址登录不进去，全都试过了，帮我发个账号密码")[0]["handoff"])
        rows = chat("我点了iOS", "直接弹出商店了", "是需要买套餐然后再下载软件吗")
        self.assertIn("App Store", rows[1]["reply"])
        self.assertIn("每30分钟", rows[2]["reply"])

    def test_import_after_wrong_app_and_scan(self):
        a, b = chat("我下载的小火箭界面和教程不一样", "下载的软件不一样，没法导入")
        self.assertEqual(a["topic"], "客户端选择")
        self.assertTrue(b["handoff"])
        self.assertIn("暂停导入", b["reply"])
        rows = chat("现在选择节点怎么都要扫码", "我会员还没到期", "怎么更新订阅", "转人工")
        self.assertEqual([x["topic"] for x in rows], ["导入状态核对", "导入状态核对", "更新订阅", "人工"])
        self.assertFalse(rows[1]["handoff"])
        self.assertTrue(rows[-1]["handoff"])

    def test_repeated_checklists_yield_to_the_next_question(self):
        first, follow = chat("苹果账号", "老是登不上外区的账号")
        self.assertIn("每30分钟", first["reply"])
        self.assertIn("验证失败", follow["reply"])
        self.assertNotIn("每30分钟", follow["reply"])
        self.assertEqual(chat("为什么我链接了没反应", "用不了")[-1]["topic"], "网络信息补充")
        first, paid, follow = chat("续费了还要导入吗", "我已续费了", "重新导入数据吗")
        self.assertIn("更新", first["reply"])
        self.assertIsNone(paid["reply"])
        self.assertIn("不用重新导入", follow["reply"])
        self.assertIn("已付费", follow["summary"])

    def test_guide_obstacle_is_not_guessed_to_be_a_network_failure(self):
        wrong_app, = chat("我一点一键导入就跳到邮件里，退不出来")
        self.assertEqual(wrong_app["topic"], "导入未跳转")
        self.assertIn("邮件列表", wrong_app["reply"])
        missing, paused = chat("按教程试过了还是不弹窗", "还是没有弹窗")
        self.assertTrue(missing["handoff"])
        self.assertEqual(paused["outcome"], "paused")
        self.assertFalse(chat("如果按教程试过了还是不弹窗怎么办")[0]["handoff"])

    def test_copied_prompts_cannot_create_a_purchase_or_replay_a_tutorial(self):
        for copied in (
            "请按顺序排查：确认登录的是购买套餐对应网站，套餐未到期且流量充足",
            "亲，系统检测到您的账号套餐已过期，当前可能无法正常使用。请登录",
            "进入首页或套餐页面，选择适合的套餐并按页面提示付款即可。套餐价格、优惠活动和支付方式",
        ):
            with self.subTest(copied=copied):
                first, quoted = chat("用不了", copied)
                self.assertEqual((quoted["outcome"], quoted["reply"]), ("pending", None))
                self.assertEqual(quoted["summary"], first["summary"])
                for parts in ((copied, "用不了"), ("用不了", copied)):
                    merged, = chat(*parts, gap=300)
                    self.assertEqual((merged["reply"], merged["summary"]), (first["reply"], first["summary"]))
                self.assertTrue(chat(copied + "，转人工")[0]["handoff"])
                self.assertEqual(chat(copied, "验证码123456", gap=300)[0]["topic"], "敏感资料")
