## 桌面端

| 系统 | 文件 | 说明 |
|---|---|---|
| Windows | `VibeBoard-*-win-x64.exe` | 单文件，双击即用 |
| macOS（Apple 芯片） | `VibeBoard-*-macos-arm64.dmg` | M1 及以后 |
| macOS（Intel） | `VibeBoard-*-macos-x64.dmg` | Intel 芯片 |
| Linux（Debian/Ubuntu） | `vibeboard_*_amd64.deb` | `sudo dpkg -i` 安装 |
| Linux（免安装） | `VibeBoard-*-linux-x64.tar.gz` | 解压即用 |

macOS 没有开发者签名，第一次打开要**右键 → 打开**；若提示「已损坏」：

```bash
xattr -dr com.apple.quarantine /Applications/VibeBoard.app
```

Linux 连小屏前先把自己加进 dialout 组：`sudo usermod -aG dialout $USER`，然后重新登录。

macOS / Linux 上读不到系统通知（Windows 独有的通知库），会话、天气、新闻、相册都正常。

## 固件

固件包按开发板型号区分，当前支持微雪 `ESP32-S3-Touch-LCD-3.5B`（480×320，16MB Flash + 8MB PSRAM）。
刷机：

```bash
esptool --chip esp32s3 -p /dev/ttyACM0 -b 921600 write-flash 0x0 VibeBoard-*-merged.bin
```

Windows 上端口换成 `COM4` 之类。升级过的设备也可以直接在面板「相册与固件」里推 `.bin`，走串口写另一块 OTA 分区。

## 源码

https://github.com/trueWangSyutung/vibeboard
