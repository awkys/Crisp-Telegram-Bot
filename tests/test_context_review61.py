"""Synthetic replays of ambiguous client names, delayed nudges and failure reports."""
import unittest

from replay import replay_session
from tests.test_replay import staff, user


def chat(*messages, gap=121000):
    return replay_session([user(i * gap, m) for i, m in enumerate(messages)],
                          {"shadowrocket|ios": "通用系统教程", "muse": "通用客户端说明"})


class ContextReviewTests(unittest.TestCase):
    def test_account_risk_and_pre_purchase_questions_are_not_outages(self):
        for gap in (1000, 6000):
            rows = chat("这个会被封吗", "是充了以后能看外网APP例如gpt这种吗", gap=gap)
            self.assertEqual(len(rows), 1 if gap == 1000 else 2)
            self.assertEqual(rows[-1]["topic"], "开通前咨询")
            self.assertIn("不含第三方应用", rows[-1]["reply"])
            self.assertFalse(rows[-1]["handoff"])
        self.assertNotEqual(chat("已经充值了，GPT打不开")[0]["topic"], "开通前咨询")
        self.assertNotEqual(chat("账号被封了，转人工")[0]["topic"], "开通前咨询")

    def test_simple_setup_and_returning_user(self):
        self.assertIn("选择", chat("怎么连接")[0]["reply"])
        text = "还是这个样子啊 怎么回事儿呢"
        self.assertEqual(chat(text)[0]["topic"], "问题澄清")
        with_image = replay_session([user(0, {}, type="image"), user(8000, text)], {})
        self.assertTrue(with_image[-1]["handoff"])
        self.assertEqual(chat("怎么连接，转人工")[0]["topic"], "人工")

    def test_download_id_has_an_action_and_a_failure_path(self):
        for prompt in ("提供id下载shadow rocket吗", "请问有苹果账号下载小火箭吗？"):
            first, again = chat(prompt, "刷新了还是没看到")
            self.assertEqual(first["topic"], "下载账号入口")
            for phrase in ("付费", "刷新", "教程", "30分钟", "App Store"):
                self.assertIn(phrase, first["reply"])
            self.assertFalse(first["handoff"])
            self.assertTrue(again["handoff"])
        self.assertNotEqual(chat("有订单id下载发票吗")[0]["topic"], "下载账号入口")

    def test_exhausted_store_accounts_are_not_a_request_for_another_id(self):
        rows = chat("App Store的账户全部无法使用，是否有新的账户提供？", "显示验证错误", "还有新的吗")
        self.assertEqual(rows[0]["topic"], "商店复查")
        self.assertEqual([r["outcome"] for r in rows], ["handoff", "paused", "paused"])
        for prompt in ("如果App Store的账户全部无法使用怎么办", "我的苹果账号无法使用",
                       "App Store的账户都试过了", "公司网站的账户全部无法使用"):
            self.assertNotEqual(chat(prompt)[0]["topic"], "商店复查")

    def test_unverified_client_compatibility(self):
        for prompt in ("muse可以吗", "请问能用 Muse 吗？"):
            row, = chat(prompt)
            for phrase in ("购买网站", "设备系统", "Muse"):
                self.assertIn(phrase, row["reply"])
            self.assertFalse(row["handoff"])
        self.assertTrue(chat("能用muse吗，转人工")[0]["handoff"])

    def test_failure_and_hypothetical_are_distinct(self):
        for question in ("我还没试过，要是连不上怎么办", "如果换网络还是不能用怎么办"):
            last = chat("连不上", "连不上", question)[-1]
            self.assertEqual(last["outcome"], "answered")
            self.assertNotIn("工作人员", last["reply"])
        self.assertTrue(chat("连不上", "连不上", "试过了还是连不上")[-1]["handoff"])

    def test_new_evidence_inside_cooldown_is_not_a_duplicate(self):
        first, broken, failed = chat("忘记密码", "修改密码无法打开", "还是打不开", gap=30000)
        self.assertNotEqual(first["reply"], broken["reply"])
        self.assertEqual(broken["topic"], "密码链接排查")
        self.assertTrue(failed["handoff"])
        for msg in ("全部节点显示timeout", "所有节点都超时"):
            follow = chat("连不上", msg, gap=12000)[-1]
            self.assertEqual(follow["topic"], "网络对照结果")
            self.assertIn("热点", follow["reply"])
        for msg, topic in (("安装慢", "下载速度"), ("连接后慢", "线路范围")):
            slow, simpler, selected = chat("他为什么下载这么慢", "啥", msg, gap=13000)
            self.assertNotEqual(slow["reply"], simpler["reply"])
            self.assertEqual(selected["topic"], topic)

    def test_verification_prompt_is_not_confirmed_login_failure(self):
        reply = chat("双重认证怎么办", "现在全部都有双重认证", gap=8000)[-1]
        self.assertFalse(reply["handoff"])
        self.assertIn("取消验证", reply["reply"])
        self.assertIn("30分钟", reply["reply"])
        failure = "你们提供的id都登录不进去"
        self.assertTrue(chat("苹果id都登不进去怎么办", "还有其他账号吗", failure, gap=25000)[-1]["handoff"])
        self.assertFalse(chat("网站密码忘了", failure, gap=25000)[-1]["handoff"])

    def test_registration_capacity_after_site_change(self):
        failure = "在这个灵犀注册账号后又显示满员"
        old, new, blocked, chase = chat("之前这个是萌猫加速器来着", "现在变成了灵溪，然后显示本站没有我的账号了",
                                       failure, "请问这种情况怎么解决呢", gap=30000)
        self.assertNotEqual(old["reply"], new["reply"])
        self.assertEqual(blocked["topic"], "原站核实")
        self.assertTrue(blocked["handoff"])
        self.assertEqual(chase["outcome"], "paused")
        self.assertFalse(chat(failure)[0]["handoff"])
        self.assertFalse(chat("之前这个是萌猫加速器来着", "如果注册满员怎么办", gap=4000)[-1]["handoff"])

    def test_delayed_ping_remembers_only_the_concrete_paused_question(self):
        events = [staff(0, "换流量导入试试"), staff(4500, "你是福建地区吗"),
                  user(106000, "你好，怎么流量导入？")]
        paused, first, ping = replay_session(events + [user(510000, "您好？"), user(1037000, "hello?")], {})
        self.assertEqual((paused["outcome"], first["outcome"]), ("paused", "paused"))
        self.assertIn("移动数据", ping["reply"])
        for extra in ([user(4400000, "hello?")], [staff(210000, "请打开客户端截图"), user(1037000, "hello?")],
                      [user(200000, "已经好了"), user(1037000, "hello?")]):
            self.assertNotIn("移动数据", replay_session(events + extra, {})[-1]["reply"] or "")
        first, follow = chat("网络问题", "hello？", gap=1040000)
        self.assertIn("网络问题", follow["reply"])
        self.assertNotIn("移动数据", follow["reply"])
        self.assertNotEqual(first["reply"], follow["reply"])

    def test_version_and_reinstallation(self):
        before, follow = chat("别人下载的不带Business，我的带了Business", "知道是怎么回事嘛", gap=6000)
        self.assertEqual(follow["topic"], "应用版本")
        self.assertNotEqual(before["reply"], follow["reply"])
        self.assertIn("导入", chat("一定要重新下载软件是吗")[0]["reply"])

    def test_repeat_after_a_tutorial_rotation_preserves_a_useful_answer(self):
        question = "需要一个Apple ID"
        history = [user(0, question), user(1418000, "连接不上"), user(2341000, "怎么更新订阅")]
        first, _, _, later, immediate = replay_session(
            history + [user(2790000, question), user(2797000, question)], {})
        self.assertNotEqual(first["reply"], later["reply"])
        for phrase in ("已付费", "30分钟", "刷新", "App Store"):
            self.assertIn(phrase, later["reply"])
        self.assertTrue(immediate["repeat"])
        self.assertEqual(replay_session(history + [user(3600000, question)], {})[-1]["reply"], first["reply"])
        for boundary in (staff(2400000, "你好"), user(2400000, "解决了")):
            self.assertEqual(replay_session(history + [boundary, user(3050000, question)], {})[-1]["reply"],
                             first["reply"])
