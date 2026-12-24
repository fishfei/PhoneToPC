# 手机传电脑 · PhoneToPC

[English](README_EN.md) | 简体中文

源码镜像：[GitHub](https://github.com/fishfei/PhoneToPC) · [Gitee](https://gitee.com/QingClound/PhoneToPC)

**把手机里的照片、视频和文件，通过同一个 Wi-Fi 直接传到 Windows / macOS 电脑上。**

电脑端打开后只有一个精简窗口：选好保存文件夹，手机扫二维码或用浏览器打开局域网地址即可上传。纯本地局域网运行，**不联网、不上传云端、无广告、无账号、无遥测**，代码完全开源可审计。

> **为什么做这个工具？**
> 常见「手机传电脑」类软件往往强制登录、走云服务器、夹带广告或后台上报，拍摄的私人照片存在泄露风险。PhoneToPC 只在你自己的局域网里传文件，所有数据只经过「手机 → 电脑」这一条本地链路。

---

## 隐私与安全声明（重要）

| 项目 | 说明 |
| --- | --- |
| 联网行为 | **零外网请求**。程序只监听本机 `0.0.0.0:8899`（端口可改），不连接任何外部服务器或 CDN |
| 文件去向 | 上传仅保存到你在界面中指定的文件夹；下载仅开放你指定的「手机可下载」目录及其子文件夹，不复制、不缓存到任何第三方位置 |
| 广告 / 遥测 | **无广告、无统计、无埋点、无账号体系、无自动更新检查** |
| 手机页面 | 纯静态 HTML/JS，内嵌在程序里由本机 HTTP 服务提供，不从互联网加载任何脚本或字体 |
| 开源协议 | MIT，可自行审查全部源码后编译使用 |
| 使用前提 | 仅建议在**可信的家用 / 办公局域网**使用；同一 Wi-Fi 下的设备都能访问上传页 |

首次运行时 Windows 防火墙可能弹窗，请点「允许访问」，否则手机无法连接。

**注意**：「HEIC 转 JPG」功能在成功生成 JPG 后会**删除原 `.heic` 文件**（转换失败则保留原文件）。如需保留原始 HEIC，请先备份，或使用 `app/heic_tool.py --keep`。

---

## 功能特性

- **单窗口精简界面**：保存文件夹选择 / 打开文件夹、端口设置、局域网地址与高清二维码（点击可放大）、复制地址、启动/停止服务、实时传输记录。配置自动保存，下次打开自动恢复并启动服务。
- **照片 / 视频 / 任意文件**：手机浏览器一次多选，照片和视频可一起传，**不限制同时传输的文件数量**（全部立即并发上传，无排队上限）。
- **可靠的大文件传输**：2 MB 分片上传、逐片重试（最多 6 次）、合并后大小校验、同名自动编号不覆盖、支持取消与重试、实时显示每个文件进度/速度与总进度。
- **防熄屏**：传输时自动申请屏幕常亮（Wake Lock）+ 心跳续期；不支持时常亮按钮提示并以内嵌微型静音循环视频兜底；回到页面自动重试因熄屏中断的文件。
- **电脑文件下载到手机**：在电脑端指定「手机可下载」目录后，手机页面可切到「下载到手机」，浏览该目录及子文件夹，点选剪辑好的视频或任意文件直接下载；页面内实时显示每个下载任务的进度条、百分比、已传大小与速度，支持取消与重试。大文件由浏览器流式传输、支持 Range 断点续传，不占手机内存。仅限访问该目录以内，无法浏览电脑其他位置。
- **HEIC → JPG 一键转换**：递归转换配置文件夹（含子目录）中的 iPhone `.heic` / `.heif`，自动校正 EXIF 方向、透明填白、JPEG 质量 92，方便剪映等软件导入；成功后删除原 HEIC。
- **跨平台**：Windows 与 macOS 同源，提供一键打包脚本与 GitHub Actions 自动构建。

---

## 下载与安装

### 编译好的成品（下载即用，无需安装 Python）

- **Windows**：下载最新版单文件 `PhoneToPC-Windows.exe`（双击运行）
  - GitHub：[v1.1.0 安装包](https://github.com/fishfei/PhoneToPC/releases/download/v1.1.0/PhoneToPC-Windows.exe)
  - Gitee：[v1.1.0 安装包](https://gitee.com/QingClound/PhoneToPC/releases/download/v1.1.0/PhoneToPC-Windows.exe)
  - 也可到任一平台的 Releases 页面下载历史版本（`PhoneToPC-Windows.exe` / `PhoneToPC-macOS.dmg`）。
- **macOS**：本仓库暂未附带预编译 `.app`，可用下面的脚本 1 分钟自行打包，或到 GitHub Actions / Releases 下载自动构建的 `PhoneToPC-macOS.dmg`。首次打开若被 Gatekeeper 拦截，请在「系统设置 → 隐私与安全性」点「仍要打开」，或用 `xattr -dr com.apple.quarantine PhoneToPC.app`。

### 使用步骤

1. 在电脑上双击打开程序（Windows 首次运行允许防火墙访问）。
2. 选择文件保存文件夹（默认 `桌面/手机传来的文件`），配置自动保存；点「打开文件夹」可直接用资源管理器 / Finder 打开。
3. 手机和电脑连接**同一个 Wi-Fi**，用手机浏览器扫描窗口中的二维码，或输入显示的局域网地址（如 `http://192.168.1.20:8899`）。
4. 点「照片 / 视频」或「其他文件」多选上传；传输时保持手机页面在前台，程序会自动请求屏幕常亮。
5. 如需导入剪映，点窗口顶部「HEIC 转 JPG」一键转换并清理原 HEIC。
6. **把电脑上的视频下载到手机**：在电脑端「手机可下载」选择剪辑输出目录（或点「同保存目录」），手机页面切换到「下载到手机」，进入文件夹点「下载」；页面上方会实时显示下载进度与速度，完成后在手机的「文件 / 下载」中点「分享 / 存储」即可存入相册或视频。

> 若更换 Wi-Fi，窗口里的局域网地址会自动更新；端口被占用会自动顺延，也可手动修改端口并保存。

---

## 从源码构建 / 运行

要求：**Python 3.9+**，且需带 `tkinter`（[python.org 官方安装包](https://www.python.org/downloads/)在 Windows 与 macOS 均自带；macOS 若用 Homebrew Python 需另行安装 `python-tk`）。

### 方式一：一键脚本

```bash
# Windows：双击 scripts\build_windows.bat，或在终端执行
scripts\build_windows.bat

# macOS / Linux：
bash scripts/build_mac.sh
```

脚本会自动创建 `.venv`、安装依赖并打包，产物输出到 `releases/`：
- Windows → `releases/PhoneToPC-Windows.exe`
- macOS → `releases/PhoneToPC.app` 与 `releases/PhoneToPC-macOS.dmg`

### 方式二：手动命令

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements-build.txt

python -m app                    # 直接以源码方式运行
python scripts/build.py          # 按当前系统打包
python scripts/build.py --selftest-heic   # 仅验证 HEIC 解码链路
```

### 自动化构建

`.github/workflows/build.yml` 会在每次推送及打 `v*` 标签时，于 `windows-latest` 与 `macos-latest` 上自动构建，并把 `PhoneToPC-Windows.exe`、`PhoneToPC.app`、`PhoneToPC-macOS.dmg` 上传为 Artifacts；打标签时同时发布为 GitHub Release 附件。

---

## 目录结构

```text
PhoneToPC/
├── app/                      # 源码
│   ├── app.py                # 桌面 GUI（Windows / macOS 通用）
│   ├── server.py             # 纯标准库 HTTP 分片上传服务
│   ├── heic_convert.py       # HEIC -> JPG 批量转换与删除原文件
│   ├── heic_tool.py          # 兼容旧 Python 构建的独立转换辅助程序
│   ├── web/index.html        # 手机浏览器上传页面（内嵌，无外部资源）
│   ├── __init__.py
│   └── __main__.py           # python -m app 入口
├── scripts/
│   ├── build.py              # 跨平台打包入口（PyInstaller）
│   ├── make_icon.py          # 生成 ico / icns 图标
│   ├── build_windows.bat     # Windows 一键打包
│   └── build_mac.sh          # macOS 一键打包
├── assets/                   # 程序图标
├── releases/                 # 编译产物（下载即用）
├── tests/                    # 自测脚本
├── .github/workflows/        # GitHub Actions 自动构建
├── requirements.txt          # 运行依赖
├── requirements-build.txt    # 打包依赖
├── CHANGELOG.md
└── LICENSE                   # MIT
```

## 常见问题

- **手机打不开地址？** 确认手机与电脑在同一 Wi-Fi（勿连访客网络 / 开启 AP 隔离）；Windows 首次弹防火墙请选择「允许访问」；电脑窗口会列出所有可用局域网地址，可逐个尝试。
- **扫不出来二维码？** 点击窗口中的二维码可弹出大图；若仍不清晰，直接手动输入地址即可。
- **HEIC 转换失败？** 需新版 libheif（`pillow-heif>=0.16`），源码安装会自动带上；失败的文件会保留原 HEIC 并提示原因。
- **想改端口 / 保存目录？** 直接在窗口修改，配置立刻保存并生效，保存在 `%APPDATA%\PhoneToPC\config.json`（Windows）或 `~/Library/Application Support/PhoneToPC/config.json`（macOS）。

## 参与贡献

欢迎提交 Issue 与 Pull Request。提交前建议运行：

```bash
python -m unittest discover -s tests -v
```

## 许可证

[MIT](LICENSE) © 2026 PhoneToPC Contributors
