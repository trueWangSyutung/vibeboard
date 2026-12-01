# VibeBoard · AI 状态小屏

把本机所有 AI 编程助手的状态，投到桌面上的一块 3.5 英寸小屏上。
抬眼就知道：**谁在干活、谁在等你确认、谁挂了、谁刚做完**。

[在线主页](https://truewangsyutung.github.io/vibeboard/) · [下载 Windows 版](https://github.com/trueWangSyutung/VibeBoard-Release/releases/latest/download/VibeBoard.exe) · [技术文档](docs/技术文档.md) · [源码](https://github.com/trueWangSyutung/vibeboard)

```
┌──────────────────────────────────────────────────────────────┐
│  Codex / Claude Code / Kimi / 通义灵码 / Trae / Qoder / Cursor │
│                     本地会话文件（*.jsonl）                    │
└───────────────────────────┬──────────────────────────────────┘
                            │ 增量读取，不装插件、不改配置
┌───────────────────────────▼──────────────────────────────────┐
│ VibeBoard 后台服务（常驻，托盘图标）                            │
│   agent_hub  ──►  Store 状态机  ──►  DeviceLink               │
│        │                                    │ 每秒一帧 JSON Lines
│        └──► 127.0.0.1:8788 ◄── VibeBoard 面板（可选）          │
└────────────────────────────────────────────┼─────────────────┘
                                             │ USB CDC
                              ┌──────────────▼──────────────┐
                              │ ESP32-S3 + 480×320 触摸屏    │
                              └─────────────────────────────┘
```

- **电脑端**只做三件事：读会话文件、归状态、发快照。
- **设备端**只认 `status` 字段，不认识任何 AI 工具。
- **协议**就一句话：UTF-8 单行 JSON + `\n`，每秒一条完整快照。

---

## 功能

**设备端**

- 480×320 横屏，五个页面用顶部 Tab 切换：**看板 / 时钟 / 通知 / 新闻 / 设置**
- 看板：左侧 12 个智能体卡片（状态色条 + 名称 + 项目），右侧固定显示当前焦点详情
- 时钟：96px 大时间（板上 RTC 走时，跟 PC 对时）、日期、实时天气、今日用量
- 通知：Windows 通知滚动列表，未读橙色高亮 + Tab 角标，可一键全部已读
- 新闻：RSS 资讯列表，点进去看正文（正文按需从电脑端取，不占常规帧）
- 设置：屏幕亮度、新通知高亮、SD 卡 / USB 状态、固件版本、序列号、当前分区、重启设备
- **时钟页可以放照片**：电脑把照片裁成 480×294、转 16 位色推过来，时间与天气压在蒙版上
- **双 OTA 分区**：面板里选一个 `.bin` 就能升级，写完自动重启切到新分区，失败仍从旧分区启动
- **唯一序列号**：由无线 MAC 派生 `VB-XXXX-XXXX`，每 30 秒随身份一起上报给电脑端
- **有人等你时全屏橙色告警**，点一下屏幕消警并回执电脑端
- 顶部状态栏：USB 在线点、RTC 时间、电量（AXP2101）
- 3 秒收不到快照 → 切到「链路断开」页，并显示触摸自检提示
- 全 GB2312 中文字库（12/16/24px，bpp4），中文名称/项目名不会变方块

**电脑端**

- 零配置：自动发现本机装了哪些 AI 工具，直接读它们的会话文件，**不需要 hook / 插件**
- 系统通知同步：Windows 读通知库（不装 MSIX、不签证书）、macOS 读通知中心、Linux 旁听 D-Bus
- 常驻后台服务 + 系统托盘：关掉窗口、甚至不打开面板，小屏照样刷新
- 可添加任意自定义智能体（选类型 + 指目录）
- Fluent 风格面板，浅色 / 深色 / 跟随系统，设备图里叠加**实时屏幕镜像**
- 相册：选一个文件夹按 5~180 分钟轮播，或直接「选一张照片…」立刻上屏；
  照片在电脑上裁成 480×294、压成 16 位色，**副本存在 `%APPDATA%\VibeBoard\album`**，
  预览和小屏都读这份副本（原图动辄 4000×3000，每次现解会把界面卡住）
- 面板里可远程让小屏翻到任意一页，也可就地推固件升级
- 单文件可执行程序，自带 Python 运行时，目标机器不用装任何环境
  （Windows `exe` / macOS `dmg` / Linux `deb`，见 [跨平台构建](docs/跨平台构建.md)）

---

## 快速开始

### 方式一：直接用打包好的程序（推荐）

双击 `pc\dist\VibeBoard.exe`（或从 [Release](https://github.com/trueWangSyutung/VibeBoard-Release/releases/latest) 下载）：

1. 面板打开，右下角出现托盘图标；
2. 插上小屏（USB 接 ESP32-S3 原生 USB 口），侧栏灯变绿即连上；
3. 在任意 AI 工具里开始对话，屏幕上自动出现卡片。

想让它在开机后自己跑起来：`VibeBoard.exe --install`，或在「设置 · 后台服务」打开「开机自动启动」。

**macOS / Linux** 的用户拿到的不是 exe：

- macOS：`.dmg` 里拖出 `VibeBoard.app`。没有开发者签名，**第一次要右键 → 打开**；
  若提示「已损坏」，执行 `xattr -dr com.apple.quarantine /Applications/VibeBoard.app`。
- Linux：`sudo dpkg -i vibeboard_1.6.0_amd64.deb`，然后 `vibeboard`；
  串口要先 `sudo usermod -aG dialout $USER` 再重新登录，否则连不上小屏。
- 通知也能读：macOS 要给它「完全磁盘访问权限」，Linux 走 D-Bus 旁听（只收登录之后收到的）。

打这两个包的方式见 [docs/跨平台构建.md](docs/跨平台构建.md)。

### 方式二：从源码运行（开发）

```powershell
cd pc
python -m pip install pystray pillow pyserial     # 任意 3.9+ 且带 tkinter 的 Python
python vibe_launcher.py                           # 打开面板（会同时拉起后台服务）
python vibe_service.py --service                  # 只要后台服务
```

`pc\console.cmd` 会自动找一个带 tkinter 的 Python（有 exe 时优先用 exe）。

### 烧固件（已烧过可跳过）

```powershell
. C:\Espressif\tools\Microsoft.v6.0.3_PowerShell_profile.ps1
cd vibeboard\firmware
idf.py build
idf.py -p COM4 flash
```

或者整片烧合并包（bootloader + 分区表 + app 合成一个文件，换机器刷机最省事）：

```powershell
cd vibeboard\firmware
esptool --chip esp32s3 merge_bin -o build\vibeboard_merged.bin ^
  --flash_mode dio --flash_freq 80m --flash_size 16MB ^
  0x0 build\bootloader\bootloader.bin ^
  0x8000 build\partition_table\partition-table.bin ^
  0xf000 build\ota_data_initial.bin ^
  0x20000 build\vibeboard.bin
esptool --chip esp32s3 -p COM4 -b 921600 write-flash 0x0 build\vibeboard_merged.bin
```

> 分区表在 1.6.0 改成了双 OTA（`ota_0` / `ota_1` 各 6MB），app 从 `0x10000` 挪到了 `0x20000`，
> 从旧版本升级要整片刷一次；之后就能在面板里推 `.bin` 升级，不用再连线。

> 改了固件就要重新 merge 一次；merge 包里是生成那一刻的 app。

> 数据走 ESP32-S3 原生 USB-Serial-JTAG；日志走 UART0。两者互不干扰，
> 但同一个原生 USB 口不能同时被 `idf.py monitor` 和电脑端占用。

---

## 面板导览

| 页面 | 内容 |
|---|---|
| **概览** | 运行中 / 等待你 / 本次完成 三个统计，会话列表，最近动态，右侧设备实时镜像 |
| **智能体** | 已监听的工具清单：运行状态、会话数、最后活跃时间；开关、删除、重新扫描、添加 |
| **设备** | 放大的屏幕镜像、连接状态、序列号/固件/分区、让小屏翻页、重新检测设备 |
| **资讯** | 新闻源、刷新节奏、天气位置 |
| **相册** | 轮播开关与间隔、照片目录、副本缓存、单张推送、固件升级 |
| **设置** | 外观（浅色/深色/跟随系统）、后台服务（运行状态、开机自启、重启/停止/查看日志）、数据来源、关于 |

**添加智能体**：右上角「添加智能体」→ 选类型（Codex / Claude Code / Kimi / 通义灵码 / Trae / Qoder / Cursor / 自定义）→ 需要时指定会话目录。

## 托盘与后台服务

托盘图标属于后台服务，不属于面板——所以关掉面板后它仍然在。

- **左键**：打开面板（已打开就切到前台）
- **右键菜单**：状态摘要、重新检测设备、开机自动启动、查看日志、退出 VibeBoard
- 图标右下角的小圆点：绿=设备已连接，橙=有人在等你，灰=没连设备，红=串口异常

命令行管理服务：

```powershell
VibeBoard.exe --status      # 看是否在跑
VibeBoard.exe --install     # 写开机自启 + 启动
VibeBoard.exe --stop        # 停止
VibeBoard.exe --uninstall   # 取消开机自启 + 停止
```

---

## 支持的 AI 工具

| 平台 | 读取位置（默认） | 解析方式 |
|---|---|---|
| Codex | `~/.codex/sessions/**/rollout-*.jsonl` | 专用（session_meta / event_msg / response_item） |
| Claude Code | `~/.claude/projects/**/*.jsonl` | 专用（user / assistant / tool_use / stop_reason） |
| Kimi Code | `~/.kimi-code/sessions` | 通用 JSONL |
| 通义灵码 | `~/.qwen/sessions`、`~/.lingma/sessions`、`%LOCALAPPDATA%\Lingma\sessions` | 通用 JSONL |
| Trae | `~/.trae-cn/hub_event_cache/TraeCode/**/*.jsonl`（实时）+ `~/.trae-cn/memory/projects/**/session_memory_*.jsonl`（兜底） | 专用（metadata / plan_item / 会话摘要） |
| Qoder | `~/.qoder/sessions` | 通用 JSONL |
| Cursor | `~/.cursor/sessions` | 通用 JSONL |
| 自定义 | 任意目录 | 通用 JSONL |

「通用 JSONL」= 尽量从字段里认出：用户提问、助手回复、工具调用、权限请求、报错、结束。
认不出的字段会被忽略，不会崩。

---

## 状态与颜色

| 状态 | 颜色 | 设备上长什么样 | 触发 |
|---|---|---|---|
| `working` | 蓝 | 卡片蓝条 + 「运行中」 | 收到提问、调用工具 |
| `needs_you` | 橙 | **整屏橙色告警** + 「等你确认」 | 权限请求、Ask 类工具、需要输入的提示 |
| `error` | 红 | 红条 + 失败原因 | 任务中断、工具失败、API 报错 |
| `done` | 绿 | 绿条 + 完成时间 | 一轮任务正常结束（8 秒后回落空闲） |
| `idle` | 灰 | 灰条 + 最后活跃 | 会话开始 / 结束 / 长时间无动作 |

几个故意的取舍：

- `needs_you` 不会被紧随其后的 `Stop` 立刻盖掉（4 秒保护窗口），避免告警闪一下就消失。
- 用户一有新动作（新提问 / 新工具调用），`needs_you` 自动回落到 `working`。
- `done` 只亮 8 秒，随后安静；`idle` 超过 6 小时自动回收，卡片不会越堆越多。
- 设备端最多 12 张卡片，按「等你 > 出错 > 运行中 > 完成 > 空闲」排序。

---

## 系统通知

三个平台拿通知的办法不一样，接口和显示是同一套：

- **Windows**：读 `%LOCALAPPDATA%\Microsoft\Windows\Notifications\wpndatabase.db`，
  把库连同 `-wal` 快照到临时目录，解析 `Notification` 表里的 toast XML；
- **macOS**：读通知中心的 `db2/db`（`~/Library/Group Containers/group.com.apple.usernoted/db2/db`，
  旧版本在 `/private/var/folders/...`），`record.data` 是 bplist，取 `req.tit` / `req.body`。
  需要在「系统设置 → 隐私与安全性 → 完全磁盘访问权限」里勾上 VibeBoard，改完要重开应用；
- **Linux**：用 `dbus-monitor` 旁听会话总线上 `org.freedesktop.Notifications.Notify` 的调用，
  只读，不替换 dunst / GNOME Shell 的通知守护进程。只能看到本次登录之后到达的通知。

- 不用 MSIX、不用测试证书、不用 `UserNotificationListener` 的授权弹窗——普通进程即可读取
- 每 2.5 秒检查一次，去重后保留最近 60 条；小屏只收最近 4 条
- 小屏通知页显示「标题 + 正文」两行，2 分钟内到达的条目带橙色高亮条，状态栏徽标变成「通知 19*」
- 应用名按 AUMID 映射成可读名（`OpenAI.Codex_2p2nqsd0c76g0!App` → `Codex`），自己发的通知会被过滤
- 接口：`GET /api/notifications?limit=30`、`POST /api/notifications/read`、`POST /api/notifications/clear`
- 面板「通知」里看完整列表，托盘菜单可一键标为已读
- 读取失败不影响主链路：小屏显示「通知同步未开启」，原因写在服务日志里

> 只读通知库，不改动系统数据；通知内容不会离开本机。

---

## 界面：五个页面

顶部一排 Tab，点一下就切；BOOT 键短按也能翻页，长按回到看板。

| 页面 | 内容 | 数据来源 |
|---|---|---|
| 看板 | 左侧 Agent 卡片（状态条 + 项目）、右侧焦点详情（状态/运行/操作/模型） | 本机会话日志 |
| 时钟 | 大号时间、日期、天气（温度/天气/城市/风向/湿度）、今日用量 | 板上 RTC + 电脑端天气 |
| 通知 | Windows 通知列表，可滚动，未读橙色高亮，右上「全部已读」 | 直读 `wpndatabase.db` |
| 新闻 | 资讯列表（分类/来源/时间），点进去看正文，右上「刷新」 | RSS + 按需取正文 |
| 设置 | 屏幕亮度、新通知高亮开关、SD 卡状态、USB 链路、固件版本、重启 | 设备本地 + NVS |

设备端一切内容都走 USB 串口，不连 WiFi、不装证书。

---

## 协议 v2

电脑端每秒推一行，设备端只看最后一帧；设备上的操作再通过同一个口回传。

```json
{"v":2,"ts":1735689600,
 "agents":[{"id":"codex:my-app:s-001","name":"Codex","project":"my-app","status":"needs_you","meta":"已等待 12s","action":"需要你的授权","model":"gpt-5-codex"}],
 "quota":{},"usage":{"date":"12-01","tokens":184320,"calls":96},
 "notifications":{"count":23,"unread":2,"items":[{"app":"Codex","title":"Diagnose touch controller errors","body":"固件已重新烧录，校验通过","ts":1735689501}]},
 "weather":{"temp":6,"desc":"晴","city":"北京","wind":"东风 1 级","hum":22},
 "news":{"count":24,"items":[{"id":7,"title":"ESP32-S3 生态迎来新工具链","cat":"科技","source":"IT之家","ts":1735689300}]}}
```

| 字段 | 说明 |
|---|---|
| `v` | 协议版本，目前 `2` |
| `ts` | Unix 秒 |
| `agents[]` | 最多 12 条，按优先级排好序；`status` 为 `idle`/`working`/`needs_you`/`error`/`done` |
| `usage` | 今日 Token 与工具调用次数，显示在时钟页与设置页 |
| `notifications` | `{count, unread, items[8]{app,title,body,ts}}`；没读到就不带这个字段 |
| `weather` | 温度、天气、城市、风向、湿度；没有就显示「天气获取中」 |
| `news` | `{count, items[10]{id,title,cat,source,ts}}`，正文按需取 |

超过 6KB 会自动先丢资讯、再丢通知、最后才丢 Agent 卡片，保证时间与状态一定送得到。

### 设备 → 电脑

设备上点按钮会回传一行 JSON，电脑端据此执行：

```json
{"ev":"ready","fw":"1.4.0"}                 上电握手
{"ev":"cmd","k":"notif.read"}               通知全部已读
{"ev":"cmd","k":"notif.clear"}              清空本地通知缓存
{"ev":"cmd","k":"news.refresh"}             重新抓取资讯
{"ev":"cmd","k":"news.open","id":7}         请求某条资讯正文
{"ev":"ack","id":"codex:my-app:s-001"}      消警回执
```

电脑端收到 `news.open` 后回一帧正文（同一行协议，`kind` 区分）：

```json
{"v":2,"kind":"news.detail","id":7,"title":"…","cat":"科技","source":"IT之家","ts":1735689300,"body":"正文，最多约 2.6KB"}
```

设备端 3 秒收不到合法帧就判链路断开。换 RP2040 / STM32 也一样，电脑端一行不用改。

---

## 目录结构

```
vibeboard/
├── README.md
├── docs/
│   ├── index.html             GitHub Pages 站点
│   └── 技术文档.md             内部实现、接口、打包、排错
├── firmware/                  ESP32-S3 固件（ESP-IDF v6 + LVGL 8.4）
│   ├── main/
│   │   ├── main.cpp           启动、LVGL 端口、触摸输入
│   │   ├── vibe_board.cpp     I2C / 屏 / 触摸 / RTC / 电源
│   │   ├── vibe_link.cpp      USB-Serial-JTAG 收行 + 3 秒判活
│   │   ├── vibe_model.cpp     JSON 解析、状态映射
│   │   └── vibe_ui.cpp        480×320 界面
│   ├── components/
│   │   ├── esp_bsp/           板级驱动（AXS15231B / PCF85063 / QMI8658 / AXP2101）
│   │   ├── esp_lv_port/       LVGL 移植层
│   │   └── vibe_fonts/        GB2312 字库
│   └── partitions.csv         nvs / phy / factory(6M)
└── pc/                        电脑端（Python）
    ├── vibe_launcher.py       统一入口：无参=面板，--service=后台服务
    ├── vibe_service.py        常驻服务 + 本地 HTTP 接口 + 托盘 + 开机自启
    ├── service_client.py      面板用的服务客户端（接口与 Store/Hub 对齐）
    ├── agent_hub.py           会话文件发现与解析
    ├── notify_center.py       Windows 通知读取（直读 wpndatabase.db）
    ├── feeds.py               资讯（RSS）与天气（open-meteo）
    ├── vibe_core.py           状态机 + 串口链路 + 协议组帧
    ├── vibe_gui.py            Fluent 面板（tkinter 自绘）
    ├── tray.py                系统托盘
    ├── ui_kit.py              控件库（卡片 / 开关 / 徽标 / 滚动区）
    ├── paths.py               资源目录与数据目录
    ├── build.cmd              打包单文件 exe
    ├── assets/                设备图、图标
    └── hooks/, vibe-aggregator.py, vibe_hook.py   ← 旧 hook 方案（可选，已不推荐）
```

## 文件都在哪

| 内容 | 位置 |
|---|---|
| 程序 | `pc\dist\VibeBoard.exe`（单文件，约 20 MB） |
| 已监听的智能体 | `%APPDATA%\VibeBoard\agents.json` |
| 界面偏好（主题/窗口位置） | `%APPDATA%\VibeBoard\app.json` |
| 通知已读位置 | `%APPDATA%\VibeBoard\notifications.json` |
| 服务端口与 PID | `%APPDATA%\VibeBoard\service.json` |
| 服务日志（2 MB 轮转 ×3） | `%APPDATA%\VibeBoard\logs\service.log` |
| 开机自启 | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\VibeBoard` |

## 重新打包

三个平台共用一个入口：

```bash
cd pc
./build.sh                  # macOS / Linux：自动建 venv、装依赖、出本机安装包
```

```bat
cd pc
py -3 tools\build_dist.py   :: Windows：出 dist\VibeBoard-<版本>-win-x64.exe
```

`build.cmd` 是旧的 Windows 快捷方式，内容等价。

- macOS 出 `.app` + `.dmg`（`hdiutil`），Linux 出 `.deb`（`dpkg-deb`）+ `.tar.gz`。
  **PyInstaller 不能交叉编译**，在哪个系统跑就只出那个系统的包。
- 推一个 `v*` tag，GitHub Actions 会在四台机器上并行出全部包，并统一发到
  [VibeBoard-Release](https://github.com/trueWangSyutung/VibeBoard-Release/releases)
  （`windows-latest` / `macos-14`(arm64) / `macos-13`(x64) / `ubuntu-22.04`）。
  跨仓库发布需要一个 `RELEASE_TOKEN` secret，见文档。
- 细节（签名、串口权限、平台差异表）见 [docs/跨平台构建.md](docs/跨平台构建.md)。

---

## 常见问题

| 现象 | 处理 |
|---|---|
| 屏幕一直「链路断开」 | 后台服务没跑（托盘图标在不在？），或 USB 线只供电不传数据 |
| 面板显示「后台服务未运行」 | 设置页点「重启服务」；仍不行看 `%APPDATA%\VibeBoard\logs\service.log` |
| 连上但屏幕不动 | 同一个 USB 口被串口助手 / `idf.py monitor` 占用，先关掉 |
| 某个工具没有卡片 | 智能体页看目录是否存在；「重新扫描」；或用「自定义」指到它写会话文件的目录 |
| 状态不准（一直是运行中） | 该工具的会话文件字段比较特殊，看原始 JSON 后调 `agent_hub.py` 的解析器 |
| 托盘图标找不到 | Windows 把它收进「^」里了，拖到任务栏即可固定 |
| 关掉面板后小屏停了 | 说明服务也被停了：托盘点「退出 VibeBoard」会一起停；正常关窗口不会 |

## 已知问题

- **触摸**：AXS15231B 在部分板子上 I2C 有应答但读回数据无效（`ESP_ERR_INVALID_RESPONSE`），
  已内置「触摸自检」页（断开链路时整屏可点，按下会显示坐标）用于判断是排线/复位还是映射问题。
  触摸不通不影响状态显示与自动告警。
- **额度 `quota`**：协议已预留，界面暂未展示。
- 面板镜像按 1 秒刷新，设备实际刷新约 200 ms 一次，拖窗口时会有轻微延迟。
- **macOS / Linux**：托盘图标在部分 Linux 桌面上需要 AppIndicator 才会出现，不出现不影响使用——
  面板照常能开，后台服务照常跑。macOS 的通知要先给「完全磁盘访问权限」，否则通知页会提示读不到。

## 许可

个人项目，未附许可证；转载代码请注明来源。
