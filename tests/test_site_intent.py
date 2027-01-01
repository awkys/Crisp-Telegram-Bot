"""Address routing should not intercept network, login or unrelated website failures."""

import unittest

from site_intent import site_retry_failed, wants_site_address


class SiteIntentTests(unittest.TestCase):
    def test_access_problem_in_either_word_order(self):
        for text in (
            "你好，我的电脑上进不去网站", "网站打不开", "官网打不开了！", "安卓手机打不开这个网址",
            "苹果电脑打不开原网站", "域名无法访问", "我的电脑上访问不了你们的网站",
            "打开不了兔子冲浪官网", "你们的网站怎么进不去了", "兔子的网站一直进不去",
            "你好网址失效可以去哪里找你们呢", "电脑上进不去网站\n打开兔子app也连接不上",
            "你們的網站打不開", "我的電腦上進不去網站", "用户中心进不去了", "官网连接不上了",
            "手机可以打开，但是我的电脑上进不去网站",
            "手机浏览器显示无法访问此网站", "打开网站显示无法访问此网站",
            "打开官网一直转圈", "云猫的网页打不开",
            "主要我现在网址都有的时候可以用有时候不行", "这个主页面怎么进不去了，是我网卡了吗",
            "主站好像进不去了", "官方主站还要两个备用路线好像都进不去了",
            "主站和两个备用线路都打不开", "导航站无法访问",
            "网址有时可以用，有时不行",
        ):
            with self.subTest(text=text):
                self.assertTrue(wants_site_address(text))

    def test_address_request(self):
        for text in (
            "最新的官网", "最新的官网网址是多少", "云猫官网地址", "请问官网网址是多少？",
            "你们的网址是什么", "网址是多少", "官网呢", "忘了之前那个网址了", "给我个新网址",
            "麻烦把你们的官网发给我一下", "你们的网址发我一下", "你好，发一下兔子的网址",
            "官网地址换了吗", "网站地址", "新的域名", "发我一个备用网址", "现在的官网是哪个",
            "官网是啥", "请问有新的官网吗", "有没有你们的网址",
            "最新地址", "小火箭官网",
        ):
            with self.subTest(text=text):
                self.assertTrue(wants_site_address(text))

    def test_ordinary_network_and_other_destinations_are_not_our_site(self):
        for text in (
            "电脑上所有网页都打不开", "连接后打不开网站", "节点都无法访问", "打不开任何网站",
            "电脑上一直打不开任何网页", "电脑打开了VPN，可是网站打不开", "网站都打不开",
            "网页打不开", "连接成功了，但网站打不开", "国外网站打不开", "其他网站打不开",
            "为什么谷歌官网打不开", "打不开 YouTube 网站", "推特的网址是多少",
            "学校官网打不开", "淘宝网站打不开", "登录后打不开商户网站", "https://example.org/打不开",
            "打开兔子app也连接不上", "我下载的软件打不开", "官网能打开但是连不上节点",
            "小火箭App打不开", "安卓安装包链接打不开", "链接打不开显示not found",
            "备用线路无法连接", "我的" * 2000 + "官网打不开", "我的" * 200 + "官网打不开",
        ):
            with self.subTest(text=text):
                self.assertFalse(wants_site_address(text))
                self.assertFalse(site_retry_failed(text))

    def test_other_obstacles_hypotheses_and_success(self):
        for text in (
            "重置密码的网址打不开", "官网的教程打不开", "官网打不开教程", "订阅网址失效",
            "支付网址打不开", "付款网站打不开", "我申请退款，官网打不开", "网站登录不上",
            "官网密码错误", "登录不了网站", "登录网站失败", "验证码的网址打不开",
            "官网打不开，现在好了", "刚才网址打不开，现在能用了", "网站不是打不开",
            "不是网站打不开，是登录失败", "如果官网打不开怎么办", "还没试，网站打不开怎么办",
            "不用发官网地址", "刚才那个网址能打开了", "我在网站", "你们的官网支持哪些套餐",
            "之前网址打不开，可以打开了",
        ):
            with self.subTest(text=text):
                self.assertFalse(wants_site_address(text))
                self.assertFalse(site_retry_failed(text))

    def test_only_a_negative_result_after_the_supplied_link_is_a_retry(self):
        for text in (
            "还是打不开", "仍打不开", "换了浏览器还不行", "换了浏览器，还是进不去",
            "这个也不行", "您刚发的链接还是打不开", "你发的网址也打不开", "这个地址失效了",
            "我已经用系统浏览器试过了，依然打不开", "换了手机热点也访问不了", "网站还是上不去",
            "换过网络也没用", "还是打不开怎么办？",
            "换了浏览器，还是无法打开网站", "换了手机热点还是打不开官网",
            "新的地址也打不开", "官网打不开，换了浏览器还是不行",
        ):
            with self.subTest(text=text):
                self.assertTrue(site_retry_failed(text))
        for text in (
            "官网打不开", "网站打不开", "发个新地址", "换了浏览器", "我试试", "我没有试",
            "如果仍然打不开怎么办", "网站换了浏览器可以了", "还是打不开吗", "现在可以打开了",
            "App还是打不开", "打开兔子app也连接不上", "还是登录不上", "客户端也不行",
            "这个账号也打不开", "这个订阅链接无效", "充值还是不行", "还没试过", "新的链接呢",
        ):
            with self.subTest(text=text):
                self.assertFalse(site_retry_failed(text))
