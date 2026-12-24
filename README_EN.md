# PhoneToPC · 手机传电脑

简体中文 | English

Source mirrors: [GitHub](https://github.com/fishfei/PhoneToPC) · [Gitee](https://gitee.com/QingClound/PhoneToPC)

**Send photos, videos and files from your phone to your Windows or macOS computer over the same Wi-Fi.**

A single-window desktop app: choose a destination folder, scan the QR code (or open the LAN address in your phone browser), and upload. **100% local LAN, no cloud, no ads, no accounts, no telemetry.** Open source (MIT) so you can audit every line.

## Privacy & Security

- **No outbound internet traffic.** The app only listens on `0.0.0.0:8899` (configurable) on your machine; no external servers, CDNs, analytics or update checks.
- Uploads are written **only** to the folder you choose; downloads expose **only** the designated "Download folder" and its subfolders — no access to other locations on your computer.
- The phone page is a self-contained static HTML/JS file served locally — no remote scripts or fonts.
- Use on a **trusted LAN**: any device on the same Wi-Fi can reach the upload page.
- Windows Firewall may prompt on first launch — choose **Allow access** so your phone can connect.
- **Heads-up:** HEIC → JPG conversion **deletes the original `.heic` file after a successful conversion** (failed files are kept). Back up originals first if you need them.

## Features

- Minimal single window: destination folder picker + Open Folder, port setting, LAN address & crisp QR code (click to enlarge), copy address, start/stop service, live transfer log. Config is saved automatically and restored on launch.
- Multi-select photos, videos and any files; **no concurrency limit** — photos and videos upload at the same time.
- Reliable large-file transfer: 2 MB chunks, up to 6 retries per chunk, size verification, auto-numbered duplicates, cancel/retry, per-file and total progress with speed.
- Screen-off protection: Wake Lock + heartbeat; fallback guidance and an embedded muted looping video for browsers without Wake Lock; auto-retry of interrupted files when you return to the page.
- **Download from PC to phone**: pick a "Download folder" on the desktop, then switch the phone page to "Download to phone" to browse that folder (and subfolders) and stream videos or any files to your phone. Each download shows a live progress bar, percentage, transferred size and speed in the page, with cancel/retry; large files stream directly to the browser download manager without filling phone memory, and HTTP Range resumes are supported.
- One-click HEIC → JPG (EXIF orientation, quality 92) for editors like CapCut/Jianying.
- Cross-platform source with one-click build scripts for Windows and macOS.

## Downloads

- **Windows**: `PhoneToPC-Windows.exe` — standalone exe, no Python required.
  - GitHub: [v1.1.0 installer](https://github.com/fishfei/PhoneToPC/releases/download/v1.1.0/PhoneToPC-Windows.exe)
  - Gitee: [v1.1.0 installer](https://gitee.com/QingClound/PhoneToPC/releases/download/v1.1.0/PhoneToPC-Windows.exe)
- **macOS**: build with the script below, or download the automatically built `PhoneToPC-macOS.dmg` from GitHub Actions / Releases.

## Build from Source

Requires **Python 3.9+** with `tkinter` (official python.org installers include it on Windows and macOS).

```bash
# Windows: double-click scripts\build_windows.bat
# macOS:
bash scripts/build_mac.sh

# Or manually:
python -m venv .venv
# Windows: .venv\Scripts\activate   macOS: source .venv/bin/activate
python -m pip install -r requirements-build.txt
python -m app              # run from source
python scripts/build.py    # build for current OS
```

Outputs: `releases/PhoneToPC-Windows.exe` (Windows), `releases/PhoneToPC.app` + `releases/PhoneToPC-macOS.dmg` (macOS). GitHub Actions (`.github/workflows/build.yml`) builds both platforms automatically.

## License

[MIT](LICENSE) © 2026 PhoneToPC Contributors
