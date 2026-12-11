# -*- coding: utf-8 -*-
"""生成多分辨率 Windows 托盘与 EXE 图标（desktop/icon.ico）。"""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def build_icon(out_path: Path) -> None:
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 圆角渐变深蓝背景
    for y in range(size):
        ratio = y / float(size - 1)
        r = int(26 * (1 - ratio) + 15 * ratio)
        g = int(86 * (1 - ratio) + 58 * ratio)
        b = int(219 * (1 - ratio) + 138 * ratio)
        draw.line([(0, y), (size, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([8, 8, size - 9, size - 9], radius=52, fill=255)
    img.putalpha(mask)

    draw = ImageDraw.Draw(img)
    font = None
    for fpath in (
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
    ):
        if Path(fpath).exists():
            font = ImageFont.truetype(fpath, 140)
            break
    if font is None:
        font = ImageFont.load_default()

    text = "恩"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (size - tw) / 2 - bbox[0]
    ty = (size - th) / 2 - bbox[1] - 4
    draw.text((tx, ty), text, fill=(255, 255, 255, 255), font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(
        str(out_path),
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )


if __name__ == "__main__":
    dest = Path(__file__).resolve().parent / "icon.ico"
    build_icon(dest)
    print("ICON_OK:", dest)
