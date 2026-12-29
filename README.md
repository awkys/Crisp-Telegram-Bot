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

在项目根目录使用已配置的 Python 环境。前两条命令任选一条，只读取 Crisp。最后一条用模拟服务测试。

```bash
python3 audit_conversations.py --days 30
python3 audit_conversations.py --months 3 --end 2026-12-29T07:15:35+08:00
python3 -m unittest discover -v
```

复盘脚本使用 `config.yml` 中的 Crisp 插件配置，需要会话列表和消息的读取权限。它按最近更新时间遍历所有收件箱，再按消息时间截取范围，包含更早创建但近期仍有消息的会话。默认最近 30 天，`--days` 和 `--months` 二选一。后者按北京时间从截止时刻回推指定月份，遇到不存在的日期取月末。时间范围含起点、不含终点。省略 `--end` 表示截至当前时刻。只在终端输出汇总，不下载附件、不保存聊天正文、不标记已读，也不调用 Telegram、模型或业务数据库。全量读取会消耗 Crisp API 配额。分页中断时会以非零状态退出。

若历史正文只剩小写 `x` 和空白，脚本会统计“客户文字占位”和“客服文字占位”。这些消息保留在记录总数中。计算单句命中率时，用“规则命中”除以“可分析客户文字”，首问取每个会话第一条可分析客户文字。占位消息不作为未匹配问题。该判断也可能排除客户实际输入的单独一个 `x`。

“规则命中”表示单条客户文字能匹配到本地规则。它不包含会话上下文、套餐核验、人工接手、限频及模型兜底，不能据此判断实际解决率。

“按时间顺序模拟”逐条检查多轮记忆、人工暂停和相同答复限频。“单句未匹配”不计入有意静默的确认或致谢。可先看“未匹配首问”和“客户文字全部未匹配的会话”，再看“暂停期外仍未匹配”。

“按会话合并回放”在同一次读取中，用消息时间估算服务收到消息的间隔，按下方合并配置运行 `replay.py`。回放忽略历史机器人答复，保留人工接手、图片上下文、限频和连续未答后的提醒。它统计各批次拟发答复、转人工和待处理情况，单列 10 分钟内再次拟发送相同内容、被限频且含有失败或催办字样的复核线索。两类线索都需要结合实际上下文判断。模拟假设 AI 关闭，不查询套餐或模拟传输延迟，不向客户试发。消息时间和服务接收时间可能有偏差。

“历史答复待复核线索”单独检查客户文字和紧接着的智能客服文字，两条消息间隔最多 3 分钟。脚本按历史话术筛查账号问题或已付费反馈后收到续费提醒、迁移后故障收到申请说明、较长问题只收到通用问候等情况。后续 24 小时内出现人工文字的线索单列为其中一项，不重复相加。只统计窗口内可读且具名的客服消息。连续追问、历史版本差异和人工补充都可能产生误判，不能直接据此计算错答率。

若另有 Telegram Desktop 导出的单个客服群 JSON，可离线复盘转发过的客户文字。把原始导出放在项目目录之外，避免随部署文件上传。

```bash
python3 audit_telegram.py /path/to/result.json --months 3 --end 2026-12-29T07:15:35+08:00
```

脚本核对本地配置的群号和机器人身份，按时间过滤并去重，只解析机器人“消息推送”中的“消息内容”。它不请求 Telegram，不输出对话或标识。合并推送按一次计数，隐藏正文和没有标题的超长消息续段不计入。此结果只衡量每次推送的文字匹配情况。两个来源会重叠，不能直接相加。

### 维护补充问答

将 `support_faq.yml` 和 `support.py` 放在同一目录，随程序一起更新。服务启动时会加载并校验文件，修改后请运行测试并重启服务。补充问答默认在业务规则和站点关键词未命中时按文件顺序匹配。保留“到期争议”和“邀请链接”主题名，前者用于处理与续费提示相矛盾的反馈，后者在询问邀请链接用法时优先于通用安装教程。`account_or_service_reply` 中指定的应用访问、套餐对比、升级、网络和原套餐问题优先于通用关键词。

- 每个主题使用唯一名称。`pattern` 是 Python 正则，匹配前会统一全半角、转小写、去空白。建议用单引号，缩小匹配范围并测试相似问法。
- `reply` 只支持纯文字。需要人工核实的主题可设 `handoff: true`，机器人会在 Telegram 提示工作人员，暂停后续自动回复 10 分钟。此文件不能触发账号发放或续费检查。
- 在 `tests/test_faq.py` 增加对应的示例与易混淆的反例，使用虚构信息。运行 `python3 -m unittest discover -q` 检查规则、消息投递和复盘统计。

### 在线接待

升级时保留自己的 `config.yml`，一并更新 `bot.py`、`handler.py`、`batching.py`、`dialogue.py`、`turns.py`、`support.py`、`support_faq.yml`、`install_followup.py`、`network_followup.py` 和 `apple_accounts.py`，然后重启服务。使用复盘时还需更新 `replay.py` 和两份 `audit_*.py`。多轮规则和人工接手无需模型密钥。

#### 等待和合并

同一 Crisp 会话收到普通文字后，默认等 2 秒。期间有新文字就重新计时，最迟从首条起 6 秒或累计 8 条结束等待。每批按顺序推送到同一个 Telegram 话题，最多自动回复一次。明确要求人工、误登系统账号和附件不等待合并，仍按会话顺序处理。人工接手会取消尚未发出的自动回复，马上恢复也不会补发旧答复。

要调整空闲等待时间，可在 `config.yml` 顶层添加以下可选配置。单位为秒，设为 0 可关闭合并。这个时间不包含排队、查询和网络耗时。

```yaml
conversation:
  mergeDelaySeconds: 2
```

#### 多轮记忆和人工接手

- 同一批消息里先确认解决、再提出新问题时，只用新问题判断回复、限频和排查摘要。隐私检查和消息去重仍覆盖整批。客户在收到首条回复前连续改写同一问题时，按一次咨询处理。明确要求人工或提供了实际排查失败的结果时，优先判断是否需要接手。
- 问题澄清或确认下载障碍后，若客户在 120 秒内分两轮催问，且已收到一次问候答复，第二轮改请工作人员跟进。单纯问候、同一批连发、问题已解决或过期的上下文不会触发此规则。
- 已识别为旧客服模板的独立引用会保留给人工查看，不作为客户已付款或再次排查失败的证据。同批有新问题时优先处理新问题。客户引用后自行补写的文字仍按正常消息处理。
- Crisp 人工客服发图片也会取消排队中的自动回复并暂停 10 分钟。客户图片只提供近期有图的线索，不推断截图内容。回放与在线处理共用人工消息和图片识别规则。
- 同时检测到敏感资料和明确的人工请求时，只给工作人员发送遮蔽后的接手提示，保留未读并暂停自动回复 10 分钟。离线审计的“静默转人工”计入转人工总数，不计入拟发送答复。
- 规则先识别人工需求、登录提醒、账号入口和订单等具体问题，再匹配站点关键词。会话分别记住最近 10 分钟内的排查步骤、设备、运营商、故障现象、已尝试的操作和新站状态。问候、致谢不覆盖排查进度。明确解决时清除旧问题和限频，已付费标记仍按原时间到期。排查记忆只使用预设类别和时间，不保存历史消息正文。
- 120 秒内比较最近 8 条普通回复的内容摘要，避免同一话术在问候或其他短暂插话后再次发出。明确转人工的提示不受此限制。计时、去重和排查记忆只保存在当前进程，重启会清空。
- 遇到没有可靠答案、模型出错或重复生成旧答案时，在 Telegram 标出 **待人工处理** 和已有排查进度，保留 Crisp 未读。普通咨询在 120 秒内连续两轮没有可靠答案，或客户未获回答后追问“在吗”，机器人只发送一次跟进提示，并暂停 10 分钟。单独资料、敏感信息和缺少上文的短句不累计为两次咨询。
- 客户要求人工、明确反馈排查失败或客服通过 Crisp、Telegram 接手后，暂停该会话自动回复 10 分钟，消息继续转给 Telegram。工作人员可点 **人工接手 10 分钟** 或 **恢复自动回复**。暂停自然结束后 1 小时内，客户追问“还是不行”可以再次转人工。
- 人工指令只记录类别和时间。人工要求换站注册后，72 小时内收到“注册了”可提醒工作人员核实迁移进度。一般人工排查主题有效期为 24 小时。人工简短回复“好的”会沿用尚有效的指令，按最后一次人工回复重新计时。手动恢复会清除人工主题。机器人不执行套餐迁移或修改账号。
- 配置且能连接模型时，可在 Telegram 单独开关 AI 兜底，使用 `openai.model` 指定模型。启用后，未匹配且通过筛查的当前一批文字会连同固定类别的排查摘要发给模型。模型不接收此前的聊天原文。包含邮箱、私密链接或明显凭据的内容会跳过模型。请勿要求客户提供密码、验证码或完整订阅链接。
- Telegram 通知成功后，仅对已答复、明确确认或致谢、已限频的普通回复尝试标记已读。附件、资料补充、人工跟进和未确认送达的答复保留未读。每个会话暂存最近 64 次带时间戳和指纹的事件状态。通知失败后重放同一事件时，只补发通知。

#### 常见场景

- 电脑和手机同时连不上时，先确认是否共用同一个网络。两种模式都试过仍然卡顿、配置导入和重启后仍无法连接，或反复无法弹出授权窗口时，提醒人工核实。
- 提交重置密码请求后仍打不开重置页、支付页面明确提示商户收款异常时，停止重复指引并转人工。若因忘记网站密码无法续费，先处理网站登录。
- 询问旧版是否仍可用时，先核对应用和版本。确认版本后仍打不开、安装的应用与教程不一致且无法导入时，请工作人员核实。商店登录过程中纠正问题对象或换设备时，先确认失败步骤和登录位置。共享账号被锁并要求重置密码、误登系统设置等风险优先处理。
- 已经下载却不能启动时，先核对系统版本和报错。手机可用、电脑打不开时单独排查电脑。切换节点或热点仍然失败时转人工。明确反馈试过仍然失败，且准备发送的内容和近期答复相同时，优先请人工核实。
- 客户明确申请退款、代重置流量、要求核实续费或再次追问开票时，提醒人工处理。询问如何自己操作时仍提供步骤。机器人不会执行退款、重置、迁移或开票。
- 询问苹果账号时，客服提示客户付费后登录原网站，进入「使用教程」里的 iOS 教程并刷新页面。教程中的账号每 30 分钟自动更新一次。机器人仅发送文字指引，不访问旧分享页，也不在 Crisp 或 Telegram 自动发送账号密码。说明文案由 `apple_accounts.py` 维护，更新周期由网站管理。旧配置中的账号分享规则会被忽略，升级时可直接删除。
- 仅在相关文字问题中检查续费条件。会话邮箱须与一个站点的数据库记录精确匹配。图片、资料刷新、转人工和苹果账号指引不会触发续费提醒。
- 已续费但流量未更新时，分别核对订单、到期日与流量重置日。明确反馈已扣款仍未到账、刷新后仍找不到苹果账号、多种网络都试过仍失败时，结合前文提示人工核实，避免重复原话术。
- 客户明确说明刚付款或套餐仍有效时，会话内只记录该次说明的时间，10 分钟内跳过续费提醒。普通追问不延长时限，人工接管会清除标记。此标记不用于确认订单或开通套餐。忘记购买网站时，先核对订单邮件、商户和打码后的订单尾号。
- 客户续费成功且已有客户端时，指引从原网站对应设备教程的最后一步重新导入订阅。客户分两条说明情况也能识别。后续可单独说明教程位置、导入步骤，尝试后仍失败则交给人工。若客户端已卸载，说明如何从原站恢复安装。
- 人工确认已迁移后，客户再说不能用时优先检查新站套餐和新订阅。点一键导入没反应会先确认客户端是否安装和能否启动。已成功导入时检查节点列表、测速和连接状态。客户表示没有其他网络时，先用当前网络排查。
- 教程下载账号与网站密码分开处理。共享账号密码错误时提示刷新 iOS 教程，连续失败或退出后仍有异常登录弹窗时请人工核实。账号类型不明时先询问报错页面。
- 微信内打开网站后无法登录、注册或下载时，指引核实域名后换用系统浏览器。微信支付失败仍按订单处理。明确说的是网站登录问题时，不沿用之前的应用商店答复。
- 截图追问会结合上文选择页面。排查连接问题时提示展示连接状态、节点列表和测试结果，提醒遮挡私密信息。只有检测到近期图片才会说已收到截图。机器人不识别图片内容。
- 图片抵达后 3 分钟内，客户追问“这是怎么了”时提示人工看图。机器人不会猜测截图内容。图片转发失败时提醒工作人员去 Crisp 查看原图。
- 单独提交的邮箱、网址等资料会继续转给工作人员。识别为疑似密码、验证码或带密钥的订阅链接时，Telegram 通知隐藏整批正文，单条重试也保持隐藏。规则无法识别所有敏感内容。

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
