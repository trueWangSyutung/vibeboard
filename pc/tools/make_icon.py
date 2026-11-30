# -*- coding: utf-8 -*-
"""生成程序图标：assets/app.ico / assets/app.png

风格跟界面一致：圆角方块 + 一块小屏。
"""

from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "assets"
S = 1024          # 先大图再缩小，边缘更干净


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def build():
    top, bottom = (0x2B, 0x8C, 0xE8), (0x0B, 0x4F, 0x9B)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # 竖向渐变底
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        c = lerp(top, bottom, y / (S - 1))
        gd.line([(0, y), (S, y)], fill=c + (255,))

    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.235),
                                           fill=255)
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)

    # 屏幕外框
    x0, y0, x1, y1 = int(S * 0.20), int(S * 0.245), int(S * 0.80), int(S * 0.695)
    d.rounded_rectangle([x0, y0, x1, y1], radius=int(S * 0.075),
                        outline=(255, 255, 255, 255), width=int(S * 0.038))

    # 屏内三条状态条：一是实心，二是半透明，三最暗
    bar_h = int(S * 0.052)
    pad = int(S * 0.052)
    widths = (0.62, 0.44, 0.30)
    alphas = (255, 180, 110)
    ty = y0 + int((y1 - y0 - bar_h * 3 - pad * 2) / 2)
    for w, a in zip(widths, alphas):
        d.rounded_rectangle([x0 + pad, ty, x0 + pad + int((x1 - x0 - pad * 2) * w),
                             ty + bar_h], radius=bar_h // 2,
                            fill=(255, 255, 255, a))
        ty += bar_h + pad // 2

    # 底座
    d.rounded_rectangle([int(S * 0.30), int(S * 0.755), int(S * 0.70), int(S * 0.80)],
                        radius=int(S * 0.024), fill=(255, 255, 255, 235))

    return img


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    big = build()
    big.resize((256, 256), Image.LANCZOS).save(OUT / "app.png")
    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
    big.save(OUT / "app.ico", sizes=sizes)
    print("图标已生成：", OUT / "app.ico")


if __name__ == "__main__":
    main()
