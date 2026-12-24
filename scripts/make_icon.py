# -*- coding: utf-8 -*-
"""生成程序图标：icon.png / icon.ico（Windows）/ icon.icns（macOS）。"""
import os
import sys

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")


def draw_icon():
    from PIL import Image, ImageDraw
    size = 1024
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((32, 32, size - 33, size - 33), radius=224, fill=(37, 99, 235, 255))
    # 白色上传箭头
    d.line((512, 736, 512, 320), fill=(255, 255, 255, 255), width=80)
    d.line((336, 496, 512, 320, 688, 496), fill=(255, 255, 255, 255), width=80, joint="curve")
    d.line((272, 752, 752, 752), fill=(255, 255, 255, 255), width=80)
    return img


def main():
    os.makedirs(ASSETS, exist_ok=True)
    img = draw_icon()
    png = os.path.join(ASSETS, "icon.png")
    ico = os.path.join(ASSETS, "icon.ico")
    icns = os.path.join(ASSETS, "icon.icns")
    img.save(png, format="PNG")
    from PIL import Image
    img.resize((256, 256), Image.LANCZOS).save(
        ico, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    try:
        img.save(icns, format="ICNS")
        print("ICON OK:", png, ico, icns)
    except Exception as e:
        print("ICON OK (ICNS skipped):", png, ico, "|", e)


if __name__ == "__main__":
    main()
