# 实习签到提醒助手（Internship Sign-in Reminder）

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen)](#)

> 实习每天要签到两次，下午一次、晚上一次——**天天忘**。
> 这个小工具到点通过终端、邮件、企业微信/钉钉/飞书机器人多渠道喊你，
> 你本人打开学习通/实习系统签完，回来记一笔打卡，它帮你统计连续天数，漏签还会补提醒。

## ⚠️ 边界先说清：只提醒，不代签

- ✅ 本工具只做**提醒**和**记录**，签到动作必须你本人在官方 App 里完成。
- ❌ 不代签、不自动提交考勤、不虚拟定位、不模拟任何签到请求。
- 实习结束日期一到，提醒自动停止，不会无限骚扰你。

## 功能

- ⏰ **每日多个提醒时段**：默认 13:50、20:00，可自由增删改名
- 📣 **多渠道通知**：终端铃声、邮件（SMTP）、企业微信 / 钉钉 / 飞书群机器人 Webhook、通用 Webhook
- ⚠️ **漏签检测**：超过宽限时间（默认 30 分钟）还没打卡，自动补发一次提醒
- 📅 **实习日期范围**：设置起止日期，范围外不提醒，结束自动停
- 🔥 **打卡记录与统计**：今日状态、完整打卡率、当前/最长连续天数
- 🪶 **零第三方依赖**：纯 Python 3.10+ 标准库，`pip install` 即用，也能直接跑源码
- 🔒 **密码不落盘**：SMTP 密码/授权码从环境变量读取，不写进配置文件

## 快速开始

```bash
# 方式一：pip 安装（发布后）
pip install internship-signin-reminder

# 方式二：直接用源码
git clone https://github.com/leijiji/internship-signin-reminder.git
cd internship-signin-reminder
python3 -m signin_reminder --help
```

```bash
# 1. 生成配置文件（默认 ~/.signin-reminder/config.json）
signin-reminder init

# 2. 编辑配置：实习起止日期、提醒时间、通知渠道（见下方示例）

# 3. 测试通知渠道是否通
signin-reminder test

# 4. 常驻运行，到点提醒
signin-reminder run

# 签完到后记一笔（自动匹配离现在最近的时段）
signin-reminder checkin

# 查看今日状态和连续统计
signin-reminder status
```

不想常驻进程？用 cron 每分钟检查一次也可以：

```cron
* * * * * /usr/bin/signin-reminder run --once
```

## 配置示例

完整示例见 [`examples/config.example.json`](examples/config.example.json)：

```json
{
  "internship": { "start_date": "2026-12-18", "end_date": "2027-05-20" },
  "reminders": [
    { "time": "13:50", "label": "下午签到" },
    { "time": "20:00", "label": "晚上签到" }
  ],
  "grace_minutes": 30,
  "channels": {
    "terminal": { "enabled": true },
    "email": {
      "enabled": true,
      "smtp_host": "smtp.qq.com",
      "smtp_port": 465,
      "use_ssl": true,
      "username": "your-qq@qq.com",
      "password_env": "SIGNIN_SMTP_PASSWORD",
      "to_addrs": ["your-qq@qq.com"]
    },
    "webhook": {
      "enabled": true,
      "type": "wecom",
      "url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=YOUR_KEY"
    }
  }
}
```

### 渠道说明

| 渠道 | 怎么配 |
| --- | --- |
| 终端 | 默认开启，响铃 + 打印。适合电脑常开时用 |
| 邮件 | QQ 邮箱：设置 → 账户 → 开启 SMTP，生成**授权码**（不是登录密码）；`export SIGNIN_SMTP_PASSWORD=授权码` 后运行。163 邮箱同理（`smtp.163.com`） |
| 企业微信 | 群聊 → 添加群机器人 → 复制 Webhook 地址，`type` 填 `wecom` |
| 钉钉 | 群设置 → 智能群助手 → 添加机器人（自定义，安全设置选「自定义关键词」填「签到」），`type` 填 `dingtalk` |
| 飞书 | 群设置 → 群机器人 → 添加自定义机器人，`type` 填 `feishu` |
| 通用 Webhook | `type` 填 `generic`，发送 `{"title": ..., "message": ...}` JSON，可接自己的服务 |

## 命令一览

| 命令 | 说明 |
| --- | --- |
| `signin-reminder init [--force]` | 生成默认配置文件 |
| `signin-reminder run [--once] [--interval 秒]` | 常驻提醒 / 单次检查（cron 用） |
| `signin-reminder checkin [--slot HH:MM] [--note 备注]` | 记录一次打卡 |
| `signin-reminder status` | 今日状态 + 完整率 + 连续天数 |
| `signin-reminder test` | 向已启用渠道发测试通知 |
| `-c/--config 路径` | 指定配置文件（全局参数，放在子命令前） |

打卡记录保存在配置文件同目录的 `checkins.json`，是明文 JSON，随时可查看、备份、迁移。

## FAQ

**Q：它能帮我自动签到吗？**
不能，也不会。代签和虚拟定位违反学校/实习单位规定，这个工具的定位就是「靠谱的闹钟 + 打卡本」，签到必须本人确认。

**Q：电脑关机时能提醒吗？**
本工具跑在你的电脑/服务器上，关机就发不出来。建议放在常开的机器、云服务器、树莓派上，或配合 cron；邮件和群机器人渠道即使你不在电脑前也能收到。

**Q：一天要签三次怎么办？**
在 `reminders` 里加一条即可，时段数量不限，统计会按「全部时段都打卡」算完整一天。

**Q：实习提前结束/延期了？**
改配置里的 `end_date` 就行，到期后自动静默。

**Q：QQ 邮箱发信失败？**
多半是没开 SMTP 或用了登录密码。QQ/163 必须用授权码，并通过环境变量 `SIGNIN_SMTP_PASSWORD` 传入。

## 开发

```bash
python3 -m unittest discover -s tests -v   # 18 个单元测试，零依赖
```

项目结构：

```
signin_reminder/
├── config.py     # 配置加载与校验
├── store.py      # 打卡记录存储（JSON，原子写入）
├── notify.py     # 终端 / 邮件 / Webhook 通知渠道
├── scheduler.py  # 到期提醒、漏签检测、连续统计
└── cli.py        # init / run / checkin / status / test
```

## License

[MIT](LICENSE) © leijiji

---

如果这个小工具帮你少漏签了一次，点个 ⭐ Star 就是最大的鼓励，也欢迎提 Issue 和 PR。
