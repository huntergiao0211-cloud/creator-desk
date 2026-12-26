# 创作看板 Creator Desk

在一个 Windows 窗口里查看自己在小红书、抖音、小黑盒和米游社的粉丝、观看、获赞与作品数据，并在本机记录变化趋势。

*Creator Desk is a local-first Windows dashboard for Chinese content creators. You sign in on each platform's official site inside WebView2, and it reads the metrics shown on your own creator pages. A separate FastAPI web dashboard covers the official TikTok API and CSV imports.*

![创作看板界面，图中均为模拟数据](docs/images/desktop.png)

> 图中账号、作品和数字均为模拟数据。

## 两个部分

| | Windows 桌面版 | 网页版 |
|---|---|---|
| 位置 | `desktop/` | `app/`、`static/`、`templates/`、`scripts/` |
| 平台 | 小红书、抖音、小黑盒、米游社 | TikTok；视频号和小红书 CSV |
| 数据来源 | 你登录后，官网页面上显示的数字 | TikTok 官方接口、你上传的 CSV |
| 适合 | 个人查看自己的账号 | 需要多用户、角色和审计的小团队 |

两部分相互独立，数据不互通。网页版的安装和使用见 [docs/web-dashboard.md](docs/web-dashboard.md)。

## 安装桌面版

适用于 64 位 Windows 10 和 11。

1. 在 [Releases](https://github.com/huntergiao0211-cloud/creator-desk/releases/latest) 下载 `CreatorDesk-版本号-win-x64.zip`。
2. 完整解压到一个固定的文件夹，不要直接在压缩包里运行。
3. 双击 `CreatorDesk.exe`。

程序没有代码签名，Windows 可能提示「已保护你的电脑」。请先确认文件来自本仓库，并与发布页的 SHA-256 核对，再决定是否运行。也可以自行从源码构建。

启动时提示缺少运行时，请安装微软的 [Edge WebView2 运行时](https://developer.microsoft.com/microsoft-edge/webview2/)。Windows 11 通常已自带。

### 从源码构建

需要 .NET Framework 4.8。在项目目录运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\desktop\build.ps1 -Shortcut
```

脚本会从 NuGet 下载固定版本的 WebView2 SDK、核对 SHA-256、编译程序，并在桌面创建快捷方式。不需要快捷方式时去掉 `-Shortcut`。从源码运行时请保留整个 `desktop` 目录。

## 使用

1. 点平台卡片上的「登录官网」，在官方页面完成登录。每个平台使用一个自己的账号。
2. 进入本人的账号概览或作品列表，等数字显示后点「读取此页并返回」。账号和作品分处两页时可分别读取。
3. 某个数字没有识别时，点「标记字段」，选择指标后点页面上的对应数字，再重新读取。

之后每次启动会先显示本机记录，再尝试更新已连接的平台。

### 数字口径

- 优先显示官网给出的账号累计值；官网没有时，按已读到的作品合计，并标注「全部」或「已读」。
- 横线表示没有读到，`0` 表示真实的零。
- 小红书的「获赞与收藏」不算作点赞，抖音「粉丝指数」不算作粉丝数。
- 趋势只比较同一平台、同一口径的本机记录，最多保留近 30 天的 720 次。关闭程序期间不会采集。

## 数据与隐私

- 登录资料和趋势记录保存在本机的 `%LOCALAPPDATA%\CreatorDesk\Browser`。
- 本项目没有服务器，桌面版不会上传你的数据。官网页面本身仍会照常与各平台通信。
- 密码只在平台官方页面输入，程序关闭了 WebView2 的密码保存和自动填充。

### 可选：导出给其他本机工具

默认不导出。设置环境变量 `CREATORDESK_SNAPSHOT_PATH` 为一个 JSON 文件的完整路径，再重新启动程序，每次更新后就会写入账号字段和作品明细：

```powershell
setx CREATORDESK_SNAPSHOT_PATH "D:\data\latest_metrics.json"
```

导出内容不含 Cookie 和页面链接，但包含账号昵称与作品标题。

## 已知限制

- 桌面版依赖官网页面结构。平台改版后可能需要重新标记字段或更新读取脚本。
- 每个平台一个账号，每次最多读取 150 条作品。
- 小黑盒和米游社未提供的指标会留空。
- 网页版没有定时同步，TikTok 数据需手动刷新，且需要自行申请 TikTok 开发者应用。

## 使用边界

这是非官方工具，与小红书、抖音、小黑盒、米游社、TikTok 及微信均无隶属或合作关系，相关名称归各自权利人所有。请只读取本人账号的数据，并自行确认使用方式符合各平台的服务条款。

## 开发

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
powershell -NoProfile -ExecutionPolicy Bypass -File .\desktop\build.ps1
python -m pytest -q tests desktop
```

测试使用模拟页面和模拟接口，不访问真实账号。生成下载包使用 `desktop\package.ps1 -Version 0.1.0`，结果在 `desktop\dist`。提交问题或代码前请看 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 许可证

[MIT](LICENSE)。构建时下载的 Microsoft WebView2 SDK 使用其自己的许可证，不包含在本仓库中。
