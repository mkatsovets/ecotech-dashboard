"""One-off generator of app/static/og.png (1200x630 social card). Needs Pillow and a font with Cyrillic.
Run: python tools/make_og_image.py   (the result is committed; Pillow is not a runtime dependency)."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W, H = 1200, 630
FONT_DIR = Path("C:/Windows/Fonts")
bold = ImageFont.truetype(str(FONT_DIR / "arialbd.ttf"), 76)
reg = ImageFont.truetype(str(FONT_DIR / "arial.ttf"), 36)
small = ImageFont.truetype(str(FONT_DIR / "arial.ttf"), 30)

img = Image.new("RGB", (W, H), "#0f3d2e")
d = ImageDraw.Draw(img)
for i in range(H):                                    # soft vertical gradient
    k = i / H
    d.line([(0, i), (W, i)], fill=(int(15 + 10 * k), int(61 + 30 * k), int(46 + 20 * k)))
# bar chart motif on the right
bars = [150, 210, 190, 270, 330, 300, 380]
x0 = 850
for i, h in enumerate(bars):
    x = x0 + i * 42
    d.rounded_rectangle([x, 520 - h, x + 30, 520], radius=8, fill="#4fd1a0" if i < 5 else "#a8e8d0")
d.line([(x0 - 10, 524), (W - 50, 524)], fill="#7fbfa6", width=3)
d.text((70, 150), "Екотек Інвест", font=bold, fill="white")
d.text((70, 245), "Дашборд інвестора", font=bold, fill="#4fd1a0")
d.text((70, 360), "Виплати, дохідність, прогноз", font=reg, fill="#d6efe5")
d.text((70, 410), "наступного кварталу та розрахунок", font=reg, fill="#d6efe5")
d.text((70, 460), "для вашої частки", font=reg, fill="#d6efe5")
d.text((70, 560), "Накопичувачі енергії · Україна", font=small, fill="#8fc9b1")
img.save(Path(__file__).resolve().parent.parent / "app" / "static" / "og.png", optimize=True)
