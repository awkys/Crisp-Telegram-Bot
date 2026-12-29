"""Anonymous regression scenarios for UI obstacles and real versus preview turns."""

import unittest

from dialogue import decide_turn
from replay import replay_session
from tests.test_replay import user


RULES = {"套餐|购买": "套餐通用回复", "苹果|ios": "设备通用回复", "导入不|错误": "导入通用回复",
         "下载|客户端": "下载通用回复", "人工": "转给工作人员"}


def chat(*parts, gap=6000):
    return replay_session([user(i * gap, part) for i, part in enumerate(parts)], RULES)


class MonthlyFollowupTests(unittest.TestCase):
    def test_latency_question_after_success_does_not_replay_setup(self):
        for gap in (300, 6000):
            with self.subTest(gap):
                rows = replay_session([
                    user(0, "应该选哪个节点"), user(6000, "可以用了"),
                    user(6000 + gap, "应该要选后面数字大的节点嘛"),
                ], RULES)
                self.assertEqual(rows[-1]["topic"], "延迟读数")
                self.assertIn("较小", rows[-1]["reply"])
                self.assertNotEqual(rows[0]["reply"], rows[-1]["reply"])
        self.assertNotEqual(chat("套餐流量数字越大越好吗")[0]["topic"], "延迟读数")

    def test_rephrasing_in_one_batch_is_not_a_second_attempt(self):
        for first, second, topic in (
            ("重置密码的网址打不开", "修改密码的页面打不开", "密码链接排查"),
            ("订单可以开发票吗", "买了套餐能开票吗", "订单凭证"),
            ("苹果账户登录不了", "海外苹果账户登录不了", "商店登录"),
        ):
            with self.subTest(topic):
                one, = chat(first, second, gap=300)
                self.assertEqual((one["topic"], one["outcome"]), (topic, "answered"))
                a, b, c = chat(first, second, "有人吗")
                self.assertFalse(a["handoff"])
                self.assertTrue(b["handoff"])
                self.assertEqual(c["outcome"], "paused")
        self.assertTrue(chat("重置密码的网址打不开", "最新的链接也失效了", gap=300)[0]["handoff"])
        self.assertTrue(chat("登错了苹果ID", "不是商店", gap=300)[0]["handoff"])

    def test_store_login_stays_in_context_without_swallowing_a_failed_attempt(self):
        rows = chat("你们的苹果ID登录不上", "一直在登录页面加载中", "现在呢", "我还是登陆不上你们的apple id")
        self.assertEqual([r["topic"] for r in rows], ["商店登录", "商店加载", "商店加载", "商店复查"])
        self.assertIn("App Store", rows[1]["reply"])
        self.assertTrue(rows[-1]["handoff"])
        self.assertFalse(rows[-1]["repeat"])
        self.assertFalse(chat("网页登录页面一直加载中")[0]["handoff"])
        self.assertEqual(chat("苹果ID无法登录", "官网账号登录不上")[-1]["topic"], "网站登录")

    def test_verified_account_comparison_avoids_guessing_the_platform(self):
        comparison = "我自己的账号能登录，你们发的那个显示错误"
        result = chat(comparison)[0]
        self.assertTrue(result["handoff"])
        self.assertNotIn("App Store", result["reply"])
        self.assertEqual(chat("苹果账号", comparison)[-1]["topic"], "商店复查")
        self.assertFalse(chat("如果我自己的账号能登录，你们发的那个显示错误呢")[0]["handoff"])
        self.assertTrue(chat("三个苹果账号都试过，页面一直转")[0]["handoff"])

    def test_store_error_clarification_and_repeated_failure(self):
        first, second, third = chat("苹果ID异常", "App Store 账号显示异常", "iOS App Store 账号异常")
        self.assertIn("每30分钟", first["reply"])
        self.assertIn("锁定", second["reply"])
        self.assertEqual(third["outcome"], "handoff")
        self.assertFalse(any(r["repeat"] for r in (first, second, third)))
        self.assertNotEqual(chat("苹果账号", "网站账号异常")[-1]["topic"], "商店登录")

    def test_multi_site_failure_is_not_a_request_for_the_service_url(self):
        first = chat("电脑上一直打不开任何网页")[0]
        self.assertEqual(first["topic"], "网页访问排查")
        self.assertNotEqual(chat("电脑打开官网的教程页面失败")[0]["topic"], "网页访问排查")
        self.assertTrue(chat("节点延迟很高", "用哪个节点都很卡")[-1]["handoff"])
        self.assertEqual(chat("节点延迟很高", "反正就是加载很慢")[-1]["topic"], "网页访问排查")
        self.assertEqual(chat("网好卡", "怎么这么卡")[-1]["topic"], "线路范围")

    def test_version_detail_before_reply_is_a_single_question(self):
        first = user(0, "连接不上")
        question = user(5000, "需要下载新的吗？")
        for delay in (300, 5000):
            rows = replay_session([first, question, user(5000 + delay, "客户端不能用了？")], RULES)
            self.assertEqual(rows[-1]["topic"], "版本核对")
            self.assertFalse(rows[-1]["handoff"])
            failed = replay_session([first, question, user(5000 + delay, "版本一致，客户端还是不能用了")], RULES)
            self.assertEqual(failed[-1]["topic"], "客户端核实")
            self.assertTrue(failed[-1]["handoff"])

    def test_existing_migration_issue_takes_priority_over_repeating_quota_faq(self):
        a, b = chat("突然没有流量", "我从旧站转到新站，今天突然没流量了")
        self.assertEqual(a["topic"], "流量核对")
        self.assertEqual(b["topic"], "迁移后流量核实")
        self.assertTrue(b["handoff"])
        self.assertNotIn("已迁移", b["summary"])
        self.assertFalse(chat("突然没有流量", "如果从旧站转到新站，仍然没流量怎么办")[-1]["handoff"])

    def test_distinguish_config_save_launch_and_connection(self):
        for gap in (300, 6000):
            with self.subTest(gap):
                last = chat("订阅导入失败", "导入不了，保存不成功", gap=gap)[-1]
                self.assertEqual((last["topic"], last["outcome"]), ("导入保存", "answered"))
                self.assertIn("配置列表", last["reply"])
        review = chat("配置保存失败", "试过了，还是保存失败")[-1]
        self.assertTrue(review["handoff"])
        for text in ("您好，下载完双击点不开", "教程打不开，我下载安装之后，运行不了程序"):
            self.assertEqual(chat(text)[0]["topic"], "启动排查")
        failed = chat("导入配置成功了，网络连不上，重启也没用")[0]
        self.assertTrue(failed["handoff"])
        self.assertIn("重启", failed["summary"])
        self.assertFalse(chat("如果导入配置成功了，网络连不上重启也没用怎么办")[0]["handoff"])

    def test_vpn_permission_obstacle_replaces_generic_tutorial(self):
        first, second, last = chat("导入配置弹不出VPN权限窗口", "用不了", "请问")
        self.assertEqual(first["topic"], "配置授权")
        self.assertTrue(second["handoff"])
        self.assertEqual(last["outcome"], "paused")
        self.assertTrue(chat("都试过了，导入配置弹不出vpn权限窗口")[0]["handoff"])
        for text in ("如果导入配置弹不出权限窗口", "登录弹窗没出现", "保存订单失败", "订阅好了，支付不弹窗"):
            self.assertNotIn(chat(text)[0]["topic"], {"导入保存", "配置授权", "导入复查"})
        self.assertEqual(chat("导入配置失败，验证码123456")[0]["outcome"], "pending")

    def test_checkout_distinguishes_missing_entry_from_merchant_warning(self):
        first, second = chat("怎么买套餐", "没看到购买套餐的页面")
        self.assertNotEqual(first["reply"], second["reply"])
        self.assertEqual(second["topic"], "购买入口")
        for gap in (300, 6000):
            warning = chat("不能支付", "微信提示商户收款账户有问题无法支付", gap=gap)[-1]
            self.assertTrue(warning["handoff"])
            self.assertIn("停止付款", warning["reply"])
        for text in ("如果商户收款账号异常无法付款怎么办", "我自己的账号有问题无法支付", "付款失败"):
            self.assertNotEqual(chat(text)[0]["topic"], "收款异常核实")

    def test_renewal_confirmation_retains_subscription_step_and_payment_guard(self):
        a, b, c = chat("续费了还要导入吗", "我已经续费了", "教程在哪里")
        self.assertEqual(a["topic"], "更新订阅")
        self.assertIsNone(b["reply"])
        self.assertIn("已付费", b["summary"])
        self.assertEqual(c["topic"], "教程位置")
        self.assertIn("已付费", c["summary"])
        self.assertEqual(chat("续费了怎么复制新的链接没有用")[0]["topic"], "导入保存")
        self.assertTrue(chat("我的教程点不进去，我套餐还没到期啊")[0]["handoff"])

    def test_ios_download_question_does_not_recommend_payment_twice(self):
        first, follow = chat("下载苹果App必须先网站充钱之后才能下载吗", "我现在没渠道下载ios的app")
        self.assertEqual(first["topic"], "苹果下载条件")
        self.assertIn("每30分钟", first["reply"])
        self.assertIn("入口", follow["reply"])
        prompt = chat("我点了iOS", "直接弹出商店了", "是需要买套餐然后再下载软件吗", gap=300)
        self.assertEqual(prompt[-1]["topic"], "苹果下载条件")
        paid = chat("下载苹果App必须先网站充钱之后才能下载吗", "我已付费")[-1]
        self.assertEqual(paid["topic"], "购买后查看")
        self.assertIn("每30分钟", paid["reply"])
        for result in (first, follow):
            self.assertNotIn("http", result["reply"])
            self.assertNotIn("@", result["reply"])
        for text in ("购买套餐会开发票吗", "我想退款", "转人工", "验证码123456"):
            self.assertNotEqual(decide_turn(text, {"lastAutoReply": ("苹果下载条件", 1)}, {}, 2).topic, "苹果下载条件")
