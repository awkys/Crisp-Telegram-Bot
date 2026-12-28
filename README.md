# Crisp Telegram Bot via Python

## 此项目已不再维护，请移步：<https://ai.haruka.cloud>

一个简单的项目，让 Crisp 客服系统支持透过 Telegram Bot 来快速回复。  
使用反馈、功能定制可加群：[https://t.me/dyaogroup](https://t.me/dyaogroup)

Python 版本需求 >= 3.9

## 更新

```bash
cd /var/www/Crisp-Telegram-Bot
git pull
source .venv/bin/activate
pip install -r requirements.txt
systemctl restart crisp-bot.service
journalctl -u crisp-bot.service -f
```

## 现有功能

- 基于 Crisp 客服系统
- 基于 Telegram 话题群将消息分栏
- 自动推送文字、图片到指定聊天
- 支持回复后推送回对应客户
- 兼容V2B以显示套餐信息
- 关键词回复以及基于GPT的智能回复

## 智能客服与历史会话复盘

在项目根目录使用已配置的 Python 环境运行以下命令。第一条只读取 Crisp，第二条使用模拟服务运行测试。

```bash
python3 audit_conversations.py --days 30
python3 -m unittest discover -v
```

复盘脚本使用 `config.yml` 中的 Crisp 插件配置，需要会话列表和消息的读取权限。它按最近更新时间遍历所有收件箱，再按消息时间截取最近 30 天，包含更早创建但近期仍有消息的会话。只在终端输出汇总，不下载附件、不保存聊天正文、不标记已读，也不调用 Telegram、模型或业务数据库。全量读取会消耗 Crisp API 配额。分页中断时会以非零状态退出。

“规则命中”表示单条客户文字能匹配到本地规则。它不包含会话上下文、套餐核验、人工接手、限频及模型兜底，不能据此判断实际解决率。

“按时间顺序模拟”会在内存中按会话整理历史消息，模拟人工暂停、同类回复限频和上文对分类的影响。它不读取套餐状态，也不尝试还原模型回复。“单句未匹配”不计入有意静默的确认或致谢。可先看“未匹配首问”和“客户文字全部未匹配的会话”，再看“暂停期外仍未匹配”，排除已交人工或可由上文补足的短句。

### 维护补充问答

将 `support_faq.yml` 和 `support.py` 放在同一目录，随程序一起更新。服务启动时会加载并校验文件，修改后请运行测试并重启服务。补充问答按文件顺序匹配第一条，默认在原有业务规则和站点关键词都未命中时使用。保留“到期争议”和“邀请链接”主题名，前者也用于处理与续费提示相矛盾的反馈，后者在询问邀请链接用法时优先于通用安装教程。

- 每个主题使用唯一名称。`pattern` 是 Python 正则，匹配前会统一全半角、转小写、去空白。建议用单引号，缩小匹配范围并测试相似问法。
- `reply` 只支持纯文字。需要人工核实的主题可设 `handoff: true`，机器人会在 Telegram 提示工作人员，暂停后续自动回复 10 分钟。此文件不能触发账号发放或续费检查。
- 在 `tests/test_faq.py` 增加对应的示例与易混淆的反例，使用虚构信息。运行 `python3 -m unittest discover -q` 检查规则、消息投递和复盘统计。

### 在线接待

- `support.py` 先识别人工需求、登录提醒、账号入口和订单等具体问题，再匹配 `config.yml` 中的普通关键词。追问参考最近 10 分钟的回复主题。图片转发后 3 分钟内，客户追问“这是怎么了”时会提示人工看图，机器人不会猜测截图内容。
- 在 Telegram 会话信息下可点 **人工接手 10 分钟** 或 **恢复自动回复**。无需模型密钥。已配置且能连接模型时，另有独立的 AI 兜底开关。可使用 `openai.model` 指定模型。确认、致谢和包含邮箱、网址等特征的未匹配消息会跳过模型。
- 询问苹果账号时，客服提示客户付费后登录原网站，进入「使用教程」里的 iOS 教程并刷新页面。教程中的账号每 30 分钟自动更新一次。机器人仅发送文字指引，不访问旧分享页，也不在 Crisp 或 Telegram 自动发送账号密码。说明文案由 `apple_accounts.py` 维护，更新周期由网站管理。旧配置中的账号分享规则会被忽略，升级时可直接删除。
- 仅在相关文字问题中检查续费条件。会话邮箱须与一个站点的数据库记录精确匹配。图片、资料刷新、转人工和苹果账号指引不会触发续费提醒。
- 连续命中同类普通话术时，120 秒内不重发。客户要求人工、明确反馈排查失败或客服从 Crisp、Telegram 接手后，暂停该会话自动回复 10 分钟，消息继续转给 Telegram。暂停自然结束后 1 小时内，客户追问“还是不行”可再次转人工。手动恢复会清除暂停标记。计时状态保存在内存中，服务重启会清空。
- 上下文判断只记录最近一次人工回复的主题和时间。人工要求换站注册后，72 小时内收到“注册了”可提醒工作人员核实迁移进度。一般人工排查主题有效期为 24 小时，自动排查后的失败追问可识别 1 小时。上述时限不延长 10 分钟的人工暂停期。后续人工消息更新主题，手动恢复自动回复会清除人工主题。机器人不执行套餐迁移或修改账号。
- 单独提交的邮箱、网址等资料会继续转给工作人员，不向客户重复回复。识别为疑似密码或验证码的消息会在 Telegram 消息通知中隐藏正文，并跳过模型。规则无法识别所有敏感内容，请勿要求客户提供密码和验证码。
- 会话内按顺序处理，单个进程最多记住每个会话最近 64 次带时间戳和指纹的事件状态。若客户已收到回复但 Telegram 通知失败，重放同一事件时只补发通知。人工暂停期间不会主动标记已读。

## 计划功能

- 回复图片功能（需要Crisp订阅）

## 常规使用

```bash
# 安装系统依赖
apt update
apt install -y git python3 python3-pip python3-venv python3-full

# 拉取项目
git clone git@github.com:awkys/Crisp-Telegram-Bot.git

cd Crisp-Telegram-Bot

# Debian/Ubuntu 新版本不建议直接 pip3 install 到系统环境，使用虚拟环境部署
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt

cp config.yml.example config.yml
nano config.yml

# 根据注释修改 Telegram、Crisp、OpenAI 等配置后，先前台测试
python3 bot.py
```

如果执行 `pip3 install -r requirements.txt` 出现 `externally-managed-environment`，说明当前系统启用了 PEP 668 保护。请使用上面的 `.venv` 虚拟环境方式安装，不建议使用 `--break-system-packages`。

## systemd 常驻运行

假设项目路径为 `/var/www/Crisp-Telegram-Bot`，并且已经按上方步骤创建 `.venv`、安装依赖、配置好 `config.yml`，可以创建 systemd 服务：

```bash
cat > /etc/systemd/system/crisp-bot.service <<'EOF'
[Unit]
Description=Crisp Telegram Bot
After=network.target

[Service]
Type=simple
WorkingDirectory=/var/www/Crisp-Telegram-Bot
ExecStart=/var/www/Crisp-Telegram-Bot/.venv/bin/python /var/www/Crisp-Telegram-Bot/bot.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now crisp-bot.service
systemctl status crisp-bot.service
```

查看日志：

```bash
journalctl -u crisp-bot.service -f
```

常用命令：

```bash
systemctl restart crisp-bot.service
systemctl stop crisp-bot.service
systemctl start crisp-bot.service
systemctl status crisp-bot.service
```

## 申请 Telegram Bot Token

1. 私聊 [https://t.me/BotFather](https://https://t.me/BotFather)
2. 输入 `/newbot`，并为你的bot起一个**响亮**的名字
3. 接着为你的bot设置一个username，但是一定要以bot结尾，例如：`v2board_bot`
4. 最后你就能得到bot的token了，看起来应该像这样：`123456789:gaefadklwdqojdoiqwjdiwqdo`

## 创建 Telegram Topic 群

1. 创建一个群聊，并将申请的 Bot 拉进去
2. 在管理群中，打开话题 (Topic)，并将 Bot 设为管理员
3. 将 # 的话题设为置顶 (Pin)

## 申请 Crisp 以及 MarketPlace 插件

1. 注册 [https://app.crisp.chat/initiate/signup](https://app.crisp.chat/initiate/signup)
2. 完成注册后，网站ID在浏览器中即可找到，看起来应该像这样：`https://app.crisp.chat/settings/website/12345678-1234-1234-1234-1234567890ab/`
3. 其中 `12345678-1234-1234-1234-1234567890ab` 就是网站ID
4. 前往 MarketPlace， 需要重新注册账号 [https://marketplace.crisp.chat/](https://marketplace.crisp.chat/)
5. 点击 New Plugin，选择 Private，输入名字以及描述。会获得开发者ID和Key，可能会不够用。
6. 需要Production Key，点击 Ask a production token，再点击Add a Scope。
7. 需要 2 条read和write权限：`website:conversation:sessions` 和 `website:conversation:messages`
8. 保存后即可获得ID和Key，此时点击右上角 Install Plugin on Website 即可。
