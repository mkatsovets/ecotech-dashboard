"""One-off generator of app/static/logo.png (512x512 square logo, for AdSense/consent messages etc.).
Needs Pillow; the result is committed, Pillow is not a runtime dependency."""
from pathlib import Path
from PIL import Image, ImageDraw

S = 512
img = Image.new("RGB", (S, S), "#0f3d2e")
d = ImageDraw.Draw(img)
for i in range(S):                                    # soft vertical gradient, same as the social card
    k = i / S
    d.line([(0, i), (S, i)], fill=(int(15 + 10 * k), int(61 + 30 * k), int(46 + 20 * k)))
heights = [110, 170, 150, 230, 290, 255, 340]
w, gap, base = 40, 14, 400
x0 = (S - (len(heights) * w + (len(heights) - 1) * gap)) // 2
for i, h in enumerate(heights):
    x = x0 + i * (w + gap)
    d.rounded_rectangle([x, base - h, x + w, base], radius=9, fill="#4fd1a0" if i < 5 else "#a8e8d0")
d.line([(x0 - 12, base + 8), (S - x0 + 12, base + 8)], fill="#7fbfa6", width=5)
img.save(Path(__file__).resolve().parent.parent / "app" / "static" / "logo.png", optimize=True)
