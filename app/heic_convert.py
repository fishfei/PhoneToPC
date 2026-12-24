# -*- coding: utf-8 -*-
"""批量把 HEIC/HEIF 图片转换为 JPG，方便剪映等软件导入。

优先调用随程序打包的 heic_tool.exe（新版 libheif，兼容 iPhone 实况/编辑照片），
转换成功后删除原 HEIC 文件；独立运行源码时回退到进程内解码。
"""
import json
import os
import subprocess
import sys

HEIC_EXTS = (".heic", ".heif", ".heics", ".heifs", ".hif")


def helper_path():
    """返回随程序打包的 heic_tool.exe 路径，不存在时返回 None。"""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(os.path.join(getattr(sys, "_MEIPASS", ""), "heic_tool.exe"))
        candidates.append(os.path.join(os.path.dirname(sys.executable), "heic_tool.exe"))
    else:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "heic_tool.exe"))
        candidates.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                       ".heic_helper_dist", "heic_tool.exe"))
    for p in candidates:
        if p and os.path.isfile(p):
            return p
    return None


def find_heic_files(folder, recursive=True):
    """查找目录下所有 HEIC/HEIF 文件（默认含子文件夹）。"""
    if not folder or not os.path.isdir(folder):
        return []
    found = []
    if recursive:
        for root, dirs, files in os.walk(folder):
            dirs.sort()
            for name in sorted(files):
                if os.path.splitext(name)[1].lower() in HEIC_EXTS:
                    found.append(os.path.join(root, name))
    else:
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and os.path.splitext(name)[1].lower() in HEIC_EXTS:
                found.append(path)
    return found


def _convert_via_helper(folder, progress=None, delete_source=True):
    """调用新版 libheif 辅助程序转换，返回 (总数, 成功数, 删除数, 失败列表)。"""
    cmd = [helper_path(), folder]
    if not delete_source:
        cmd.append("--keep")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=creationflags)
    total = 0
    converted = 0
    deleted = 0
    failures = []
    try:
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if data.get("event") == "item":
                idx = data.get("idx", 0)
                cnt = data.get("total", 0)
                status = data.get("status", "")
                name = data.get("name", "")
                total = cnt
                if progress:
                    progress(idx, cnt, status, name)
            elif data.get("event") == "done":
                total = data.get("total", total)
                converted = data.get("converted", 0)
                deleted = data.get("deleted", 0)
                failures = [tuple(x) for x in data.get("failures", [])]
        err = proc.stderr.read().decode("utf-8", "replace").strip()
        code = proc.wait()
        if code != 0 and not failures and converted == 0:
            failures.append(("转换进程异常退出", err or ("退出码 %s" % code)))
    finally:
        try:
            proc.stdout.close()
            proc.stderr.close()
        except OSError:
            pass
    return total, converted, deleted, failures


def _register_heif():
    """注册 pillow-heif 插件，兼容 0.x 与 1.x 版本。"""
    try:
        import pillow_heif
    except ImportError as e:
        raise RuntimeError("缺少 HEIC 解码库，请安装 pillow-heif：%s" % e)
    ver = tuple(int(x) for x in str(pillow_heif.__version__).split(".")[:2] if x.isdigit())
    if ver and ver[0] >= 1:
        pillow_heif.register_heif_opener()
    else:
        try:
            pillow_heif.register_heif_opener(allow_incorrect_headers=True)
        except TypeError:
            pillow_heif.register_heif_opener()
    return pillow_heif


def convert_one(src, dst, quality=92):
    """进程内单文件转换（macOS / 新版 libheif 默认路径）。"""
    from PIL import Image, ImageOps

    _register_heif()
    with Image.open(src) as im:
        im.load()
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            out = Image.new("RGB", rgba.size, (255, 255, 255))
            out.paste(rgba, mask=rgba.split()[3])
        else:
            out = im.convert("RGB")
        out.save(dst, format="JPEG", quality=quality, optimize=True)
    return dst


def convert_folder(folder, progress=None, recursive=True, quality=92, delete_source=True):
    """转换文件夹中全部 HEIC/HEIF；成功生成 JPG 后删除原文件。

    progress(index, total, status, name_or_path) 在每张处理后被调用。
    返回 (总数, 成功数, 已删除原文件数, 失败列表[(文件名, 原因)])。
    """
    if helper_path():
        return _convert_via_helper(folder, progress=progress, delete_source=delete_source)

    files = find_heic_files(folder, recursive)
    converted = 0
    deleted = 0
    failures = []
    total = len(files)
    for idx, src in enumerate(files, 1):
        jpg = os.path.splitext(src)[0] + ".jpg"
        tmp = jpg + ".tmp"
        try:
            convert_one(src, tmp, quality=quality)
            if not os.path.isfile(tmp) or os.path.getsize(tmp) < 100:
                raise ValueError("生成的 JPG 文件无效")
            os.replace(tmp, jpg)
            converted += 1
            if delete_source:
                os.remove(src)
                deleted += 1
            if progress:
                progress(idx, total,
                         "已转换并删除原文件" if delete_source else "已转换",
                         os.path.basename(src))
        except Exception as e:
            try:
                if os.path.isfile(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            failures.append((os.path.basename(src), str(e)))
            if progress:
                progress(idx, total, "失败：%s" % e, os.path.basename(src))
    return total, converted, deleted, failures


def selftest():
    """验证转换链路（优先使用随包辅助程序，否则进程内解码）。"""
    import shutil
    import tempfile
    from PIL import Image

    _register_heif()
    folder = tempfile.mkdtemp(prefix="heic_selftest_")
    try:
        src = os.path.join(folder, "t.heic")
        dst = os.path.join(folder, "t.jpg")
        Image.new("RGB", (32, 24), (123, 45, 67)).save(src, format="HEIF", quality=80)
        if helper_path():
            total, converted, deleted, failures = convert_folder(folder)
            assert total == 1 and converted == 1 and deleted == 1 and not failures, (
                total, converted, deleted, failures)
        else:
            convert_one(src, dst)
            os.remove(src)
        assert os.path.isfile(dst) and not os.path.isfile(src)
        with Image.open(dst) as im:
            assert im.format == "JPEG" and im.size == (32, 24)
        return True
    finally:
        shutil.rmtree(folder, ignore_errors=True)
