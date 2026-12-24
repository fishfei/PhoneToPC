# -*- coding: utf-8 -*-
"""HEIC -> JPG 批量转换辅助程序（Python 3.13 + 新版 libheif）。

由 Windows 主程序在后台调用，逐条输出 JSON 进度，最后输出汇总。
成功转换后删除原 HEIC 文件，不保留。
"""
import json
import os
import sys

HEIC_EXTS = (".heic", ".heif", ".heics", ".heifs", ".hif")


def find_heic_files(folder):
    found = []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        for name in sorted(files):
            if os.path.splitext(name)[1].lower() in HEIC_EXTS:
                found.append(os.path.join(root, name))
    return found


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def main():
    if len(sys.argv) < 2:
        emit({"event": "done", "error": "缺少目录参数"})
        return 1
    folder = os.path.normpath(sys.argv[1])
    keep = "--keep" in sys.argv
    try:
        import pillow_heif
        from PIL import Image, ImageOps
        pillow_heif.register_heif_opener()
    except Exception as e:
        emit({"event": "done", "error": "HEIC 解码库加载失败：%s" % e})
        return 1

    files = find_heic_files(folder)
    total = len(files)
    converted = 0
    deleted = 0
    failures = []
    for idx, src in enumerate(files, 1):
        name = os.path.basename(src)
        jpg = os.path.splitext(src)[0] + ".jpg"
        tmp = jpg + ".tmp"
        try:
            with Image.open(src) as im:
                im.load()
                im = ImageOps.exif_transpose(im)
                if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                    rgba = im.convert("RGBA")
                    out = Image.new("RGB", rgba.size, (255, 255, 255))
                    out.paste(rgba, mask=rgba.split()[3])
                else:
                    out = im.convert("RGB")
                out.save(tmp, format="JPEG", quality=92, optimize=True)
            if not os.path.isfile(tmp) or os.path.getsize(tmp) < 100:
                raise ValueError("生成的 JPG 文件无效")
            os.replace(tmp, jpg)
            converted += 1
            if not keep:
                try:
                    os.remove(src)
                    deleted += 1
                except OSError as e:
                    emit({"event": "item", "idx": idx, "total": total,
                          "name": name, "status": "已转换但原文件删除失败：%s" % e})
                    continue
            emit({"event": "item", "idx": idx, "total": total,
                  "name": name, "status": "已转换并删除原文件" if not keep else "已转换"})
        except Exception as e:
            try:
                if os.path.isfile(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            failures.append([name, str(e)])
            emit({"event": "item", "idx": idx, "total": total,
                  "name": name, "status": "失败：%s" % e})
    emit({"event": "done", "total": total, "converted": converted,
          "deleted": deleted, "failures": failures})
    return 0


if __name__ == "__main__":
    sys.exit(main())
