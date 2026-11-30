# VibeBoard Windows 通知同步

主程序保持便携运行。通知同步单独使用带 Windows 包身份的监听组件，安装后仍需用户通过系统对话框授予通知访问权限。

## 本机测试

1. 在管理员 PowerShell 中，将本机构建的测试签名证书导入本机的「受信任人」存储。

   ```powershell
   Import-Certificate -FilePath .\dist\VibeBoardNotificationBridge-test.cer -CertStoreLocation Cert:\LocalMachine\TrustedPeople
   ```

2. 在自己的 Windows 账号下安装测试包。

   ```powershell
   Add-AppxPackage -Path .\dist\VibeBoardNotifications-test.msix
   ```

3. 从开始菜单打开「VibeBoard 通知同步」，点击「授权并开启」，再通过 Windows 对话框允许通知访问。窗口可以最小化。暂停或关闭窗口会停止同步。
4. 启动带通知支持的 VibeBoard PC 端，连接运行配套固件的设备，打开设备上的「通知」。设备显示通知中心的总数和最近四条。默认只显示来源，勾选「同时显示通知标题」后才同步标题。

通知摘要保存在 Windows 包的本地数据目录中，15 秒后过期。固件在保存 SD 快照前剔除通知字段。系统通知正文不会发送到设备。

## 构建

在 Python x64 环境安装 PyInstaller、Pillow 和 WinRT 投影。

```powershell
python -m pip install pyinstaller pillow winrt-Windows.ApplicationModel winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Storage winrt-Windows.UI.Notifications winrt-Windows.UI.Notifications.Management
.\notifications\build.ps1 -Python python -MakeAppx 'C:\path\to\makeappx.exe'
```

产物为 `dist/VibeBoardNotifications.msix`。用与 `AppxManifest.xml` 中 Publisher 一致的签名证书签署 MSIX。测试证书仅用于明确受信任的开发机，对外分发需使用受信任的发布签名。

[Microsoft 通知监听文档](https://learn.microsoft.com/en-us/windows/uwp/design/shell/tiles-and-notifications/notification-listener) · [MSIX 签名指南](https://learn.microsoft.com/en-us/windows/msix/package/sign-msix-package-guide)
