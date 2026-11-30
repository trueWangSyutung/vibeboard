# Hook 配置速查

四个平台都把事件指向同一个地址：`http://127.0.0.1:8737/event`。
下面的配置文件里写的是本机绝对路径 `C:\Users\syutung\Desktop\s3\vibeboard\pc\vibe-hook.cmd`，
**把目录换掉的话记得同步改这些文件**。

`vibe-hook.cmd` 的职责：读 stdin → POST 给聚合器 → 永远返回 0。
所以不用写 curl、不用装 jq、也不会因为聚合器没开而卡住 Agent。

---

## Trae（个人版）

| 类型 | 路径 |
|---|---|
| 全局 | `%userprofile%\.trae-cn\hooks.json` |
| 项目 | `<项目>/.trae/hooks.json` |

1. 把 `trae-hooks.json` 整个复制成上面的路径。
2. Trae → 设置 → Hooks，确认 Hook 运行环境是**本地自动运行**（不是沙箱/容器），
   否则访问不到 `127.0.0.1:8737`。
3. `Notification` 是 NEEDS YOU 的主入口，务必保留。

## 通义灵码 / Qwen Code

把 `qwen-hooks.json` 的内容合并进 Qwen 的 hooks 配置（项目级或用户级）。
它用的是原生 `type: "http"`，不需要包装脚本；`?platform=qwen` 是为了让聚合器知道来源。

如果你的 Qwen 版本不支持 http 类型，把每条改成：

```json
{
  "type": "command",
  "command": "C:\\Users\\syutung\\Desktop\\s3\\vibeboard\\pc\\vibe-hook.cmd --platform qwen",
  "timeout": 5
}
```

## Qoder CN

把 `qoder-hooks.json` 合并进 Qoder 的 hooks 配置（Claude Code 同款结构）。
`PostToolUseFailure → error`、`Stop` 被阻断时配合 `Notification → needs_you`。

## Kimi Code

把 `kimi-config.toml` 里的 `[[hooks]]` 段追加到 `~/.kimi-code/config.toml`。
Kimi 是 TOML，用单引号字面量避免反斜杠转义问题。如果报 `matcher` 不合法，删掉那两行即可。

---

## 不想用包装脚本？直接用 curl

Windows 的 `curl.exe` 也能跑，注意在 JSON 里把双引号转义：

```json
"command": "curl.exe -s -X POST http://127.0.0.1:8737/event?platform=trae -H \"Content-Type: application/json\" -d @-"
```

macOS / Linux：

```json
"command": "curl -s -X POST 'http://127.0.0.1:8737/event?platform=trae' -H 'Content-Type: application/json' -d @-"
```

`-d @-` 会把平台传进来的 stdin 原样转发，不需要解析字段。

---

## 验证 Hook 是否真的到达

```bash
# 另一个窗口看实时事件
curl http://127.0.0.1:8737/state
```

或者启动聚合器时加 `--log-raw`，所有原始 payload 会落到 `pc/logs/events.jsonl`，
发现某个平台状态不准时把这个文件里的对应记录贴出来，映射规则就能收紧。
