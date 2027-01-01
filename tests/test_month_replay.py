"""Synthetic, offline regressions for the 30-day replay."""

import unittest
from unittest.mock import patch

from navigation import SITES, record_operator
from replay import replay_session
from tests.test_replay import staff, user


def chat(*messages, gap=5000, site=None):
    return replay_session([user(i * gap, text) for i, text in enumerate(messages)], {}, site_url=site)


class MonthReplayTests(unittest.TestCase):
    def test_declared_site_and_clarification_match_the_source(self):
        for site in SITES.values():
            for prompt in ("网站给我一个 我的平板打不开官网", "我电脑上进不去网站", "怎么打开不了登录页面"):
                known, backup = chat(prompt, "我另外一个手机进不去", site=site.page)
                self.assertIn(site.portals[0], known["reply"])
                self.assertIn(site.portals[1], backup["reply"])
                unknown, again, named = chat(prompt, "我另外一个手机进不去", site.label)
                self.assertEqual(unknown["topic"], "确认网站")
                self.assertTrue(again["repeat"])
                self.assertIn(site.portals[0], named["reply"])

    def test_multidevice_and_payment_details(self):
        self.assertEqual(chat("安卓的下载好了可以打开，Windows的打不开")[0]["topic"], "电脑启动")
        self.assertEqual(chat("客户端下载安装后打不开")[0]["topic"], "启动排查")
        self.assertEqual(chat("兔子冲浪的客户端下载了 点了没反应是为什么")[0]["topic"], "启动排查")
        self.assertEqual(chat("好的 我现在试试")[0]["outcome"], "handled")
        self.assertEqual(chat("test@example.net", "一样的", gap=500)[0]["topic"], "资料补充")
        rows = chat("半年额度用完了，又充了半年，什么时候额度到账？",
                    "之前充的半年的额度还没到期，就把100G用完了")
        self.assertEqual(rows[-1]["topic"], "流量与周期")
        self.assertFalse(rows[-1]["handoff"])

    def test_shared_account_failures_must_be_repeated_clear_and_recent(self):
        for question in ("两组共享账号都登录不了", "共享账号都被锁定了"):
            first, second = chat(question, question, gap=2400000)
            self.assertFalse(first["handoff"])
            self.assertEqual(second["topic"], "商店复查")
            self.assertTrue(second["handoff"])
            self.assertFalse(chat(question, question, gap=3610000)[-1]["handoff"])
            self.assertFalse(chat(question, "如果共享账号都被锁定了怎么办", gap=2400000)[-1]["handoff"])
            self.assertFalse(chat(question, "已解决，谢谢", question, gap=850000)[-1]["handoff"])

    def test_link_destinations_are_not_interchangeable(self):
        for parts, topic in (
            (("重置密码", "我打不开重置的链接怎么回事"), "密码链接排查"),
            (("密码重置链接也点不开",), "密码链接排查"),
            (("点击 iOS 导入时链接打不开",), "导入未跳转"),
            (("iOS 客户端不能导入", "链接打不开啊"), "导入未跳转"),
            (("教程打不开",), "教程位置"),
            (("请给我个买账号的网址",), "账号确认"),
            (("账号无法登录", "上面智能客服给的网页打不开"), "链接确认"),
            (("Shadowrocket 无法下载，显示网址无效",), "下载受阻"),
        ):
            with self.subTest(topic=topic):
                result = chat(*parts, site=SITES["mm"].page)[-1]
                self.assertEqual(result["topic"], topic)
                self.assertNotIn("https://", result["reply"])
        self.assertTrue(chat("iOS 客户端不能导入", "链接打不开啊", "前两个导入的链接都打不开")[-1]["handoff"])
        self.assertTrue(chat("无法导入，手动和一键导入都不行，没有节点出现")[0]["handoff"])
        self.assertFalse(chat("如果手动和一键导入都不行怎么办")[0]["handoff"])

    def test_staff_referral_uses_pinned_host_and_historical_time(self):
        with patch("requests.get", side_effect=AssertionError("offline only")):
            for site in SITES.values():
                posted = staff(0, site.portals[0] + "#ignored")
                question = user(700000, "这个网站我上不去")
                primary, = replay_session([staff(0, site.page), question], {})
                self.assertIn(site.portals[0], primary["reply"])
                rows = replay_session([posted, staff(30000, "去这个网站注册，我给你转移套餐"),
                                       user(32000, "你好"), question, user(710000, "还是打不开")], {})
                self.assertEqual([r["outcome"] for r in rows], ["paused", "answered", "handoff"])
                self.assertIn(site.portals[1], rows[1]["reply"])
                self.assertNotIn("ignored", str(rows))
                explicit, = replay_session([posted, user(700000, "萌猫官网打不开")], {})
                self.assertIn(SITES["mm"].portals[0], explicit["reply"])
                self.assertEqual(replay_session([posted, user(21600000, "这个网站我上不去")], {})[0]["topic"], "确认网站")
        session = {}
        record_operator(session, "https://zt.bunsurf.store/#ignored", 0)
        self.assertEqual(session["staffPortal"], ("bun", None, 0))
        self.assertNotIn("ignored", str(session))
        rows = replay_session([staff(0, "https://zt.bunsurf.store/#ignored"),
                               staff(3000, "你好，去这个网站，我给你转移套餐"),
                               user(12000000, "我一直无法进入你给我发的这个链接")], {})
        self.assertIn(SITES["bun"].portals[0], rows[-1]["reply"])

    def test_staff_link_resets_and_cannot_be_invented_or_leaked(self):
        main = SITES["ym"].portals[0]
        for prefix in ([staff(0, main + "?token=private")], [staff(0, main + "/subscription")],
                       [staff(0, main + " 还有别的网址")], [staff(0, "https://ym.bnsrf.com.example.org")],
                       [staff(0, main), staff(5000, "请下载客户端")],
                       [staff(0, main), user(6000, "已解决，谢谢")], [staff(0, main), user(660000, "购买套餐")]):
            row = replay_session([*prefix, user(720000, "这个网站我上不去")], {})[-1]
            self.assertEqual(row["topic"], "确认网站")
            self.assertNotIn("https://", row["reply"])

    def test_refund_question_then_action(self):
        first, second, third = chat("请问我这个付费的能不能退回 操作不对", "开通了一个月，麻烦退回下", "转人工")
        self.assertEqual(first["topic"], "退款")
        self.assertFalse(first["handoff"])
        self.assertTrue(second["handoff"])
        self.assertNotEqual(first["reply"], second["reply"])
        self.assertEqual(third["outcome"], "paused")
        for other in ("支付失败怎么退回上一页", "我不需要退款", "怎么退回之前的配置"):
            self.assertFalse(chat(other)[0]["handoff"])

    def test_sensitive_login_followups_and_account_corrections(self):
        for message in ("输入密码说验证失败", "还是无法退出"):
            self.assertEqual(chat("苹果账号退出不了", message)[-1]["topic"], "登录安全复查")
        self.assertTrue(chat("能不能把我的设备在受信任里面删掉")[0]["handoff"])
        self.assertFalse(chat("我自己怎么把设备在受信任里面删掉")[0]["handoff"])
        self.assertEqual(chat("账号登录不了", "我不是苹果")[-1]["topic"], "网站登录")
        self.assertEqual(chat("我之前的账号无法登录，现在重新注册了")[0]["topic"], "重新注册核实")
        self.assertEqual(chat("外网账号无法使用")[0]["topic"], "账号确认")
        self.assertEqual(chat("苹果ID锁定了", "我应该怎么弄")[-1]["topic"], "下载方式核对")
        self.assertEqual(chat("我想换成另一种半年卡")[0]["topic"], "续费与升级")

    def test_later_reask_advances_but_does_not_refresh_the_cooldown(self):
        for parts, expected in (
            (("连不上网", "显示失败超时"), "网络对照结果"),
            (("VPN 连接不上", "打开VPN没有网络了"), "网页访问排查"),
            (("导入失败", "导入时报 SSL 错误"), "导入状态核对"),
            (("如何更新节点", "以前下载的过期了，怎么更新"), "更新订阅"),
            (("需要一个Apple ID", "需要苹果ID"), "苹果账号"),
        ):
            with self.subTest(parts=parts):
                first, follow = chat(*parts, gap=185000)
                self.assertEqual(follow["topic"], expected)
                self.assertIsNotNone(follow["reply"])
                self.assertNotEqual(first["reply"], follow["reply"])
                self.assertFalse(follow["handoff"])
        rows = chat("节点超时", "节点超时", "节点超时", gap=610000)
        self.assertEqual(len({r["reply"] for r in rows}), 1)
        self.assertIn("不用重新下载", chat("怎么更新节点", "要重新下载吗")[-1]["reply"])

    def test_repeat_staff_nudge_stays_visible_to_humans(self):
        rows = replay_session([user(0, "人工"), user(605000, "转人工"), user(606000, "你好"),
                               user(1210000, "人工，之前的订单有问题"), staff(1220000, "已收到"),
                               user(1830000, "人工客服")], {})
        self.assertEqual([r["outcome"] for r in rows], ["handoff", "handoff", "paused", "handoff", "handoff"])
        self.assertIsNone(rows[1]["reply"])
        self.assertTrue(all(rows[i]["reply"] for i in [0, 3, 4]))
        self.assertIsNotNone(chat("转人工", "人工", gap=3600000)[1]["reply"])
