# -*- coding: utf-8 -*-
"""跨平台打包脚本：Windows 生成单文件 exe，macOS 生成 .app（可选 .dmg）。

用法（在仓库根目录执行）：
    python scripts/build.py                 # 自动根据当前系统打包
    python scripts/build.py --selftest-heic # 仅验证 HEIC 解码链路

需要 Python 3.9+（含 tkinter）与依赖：
    pip install -r requirements-build.txt
"""
import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT, "app")
ASSETS = os.path.join(ROOT, "assets")
RELEASES = os.path.join(ROOT, "releases")
WORK = os.path.join(ROOT, ".build")


def check_deps():
    missing = []
    for module, pkg in [("PIL", "Pillow"), ("qrcode", "qrcode"),
                        ("pillow_heif", "pillow-heif"), ("PyInstaller", "PyInstaller")]:
        try:
            __import__(module)
        except ImportError:
            missing.append(pkg)
    if missing:
        print("缺少依赖：%s" % ", ".join(missing))
        print("请先运行： pip install -r requirements-build.txt")
        sys.exit(1)
    try:
        import tkinter  # noqa: F401
    except ImportError:
        print("当前 Python 缺少 tkinter，请安装官方 python.org 版本（Windows/macOS 均自带）。")
        sys.exit(1)


def ensure_icons():
    ico = os.path.join(ASSETS, "icon.ico")
    icns = os.path.join(ASSETS, "icon.icns")
    if os.path.isfile(ico) and os.path.isfile(icns):
        return ico, icns
    script = os.path.join(ROOT, "scripts", "make_icon.py")
    subprocess.check_call([sys.executable, script])
    return ico, icns


def build(dist_dir=None):
    check_deps()
    releases = os.path.abspath(dist_dir) if dist_dir else RELEASES
    os.makedirs(releases, exist_ok=True)
    os.makedirs(WORK, exist_ok=True)
    ico, icns = ensure_icons()
    is_win = sys.platform.startswith("win")
    is_mac = sys.platform == "darwin"
    if not (is_win or is_mac):
        print("提示：当前为 Linux，脚本可尝试打包，但正式支持的是 Windows 与 macOS。")

    from PyInstaller.__main__ import run
    sep = os.pathsep
    html = os.path.join(APP_DIR, "web", "index.html")
    args = [
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name", "PhoneToPC",
        "--distpath", releases,
        "--workpath", WORK,
        "--specpath", WORK,
        "--add-data", html + sep + "web",
        "--paths", APP_DIR,
        "--hidden-import", "qrcode",
        "--hidden-import", "qrcode.image.pil",
        "--hidden-import", "PIL.Image",
        "--hidden-import", "PIL.ImageDraw",
        "--hidden-import", "PIL.ImageOps",
        "--hidden-import", "PIL.ImageTk",
        "--hidden-import", "pillow_heif",
        "--hidden-import", "pillow_heif.HeifImagePlugin",
        "--hidden-import", "_pillow_heif",
        "--collect-binaries", "pillow_heif",
    ]
    if is_win:
        args += ["--onefile", "--icon", ico]
    elif is_mac:
        # macOS 用 onedir 生成标准 .app，启动更快且签名/公证更方便
        args += ["--onedir", "--icon", icns]
    else:
        args += ["--onefile"]

    # 兼容旧 Python 3.7 构建的辅助转换程序（存在则随包附带）
    helper = os.path.join(APP_DIR, "heic_tool.exe")
    if os.path.isfile(helper):
        args += ["--add-binary", helper + sep + "."]

    args.append(os.path.join(APP_DIR, "app.py"))
    print("PyInstaller args:", " ".join(args))
    run(args)

    if is_win:
        exe = os.path.join(releases, "PhoneToPC.exe")
        if not os.path.isfile(exe):
            print("BUILD FAILED: 未找到 PhoneToPC.exe")
            sys.exit(1)
        target = os.path.join(releases, "PhoneToPC-Windows.exe")
        shutil.copyfile(exe, target)
        os.remove(exe)
        print("BUILD OK:", target)
    elif is_mac:
        app = os.path.join(releases, "PhoneToPC.app")
        if not os.path.isdir(app):
            print("BUILD FAILED: 未找到 PhoneToPC.app")
            sys.exit(1)
        dmg = os.path.join(releases, "PhoneToPC-macOS.dmg")
        if shutil.which("hdiutil"):
            if os.path.isfile(dmg):
                os.remove(dmg)
            subprocess.call(["hdiutil", "create", "-volname", "PhoneToPC",
                             "-srcfolder", app, "-ov", "-format", "UDZO", dmg])
            if os.path.isfile(dmg):
                print("BUILD OK:", dmg)
        print("BUILD OK:", app)
    else:
        print("BUILD OK:", os.path.join(RELEASES, "PhoneToPC"))


def selftest_heic():
    sys.path.insert(0, APP_DIR)
    import heic_convert
    ok = heic_convert.selftest()
    print("HEIC SELFTEST:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PhoneToPC 跨平台打包脚本")
    parser.add_argument("--selftest-heic", action="store_true", help="仅验证 HEIC 解码链路")
    parser.add_argument("--distpath", help="自定义产物输出目录")
    opts = parser.parse_args()
    if opts.selftest_heic:
        selftest_heic()
    else:
        build(dist_dir=opts.distpath)
