import os
from PIL import Image, ImageDraw, ImageOps

LANCZOS = getattr(Image, "Resampling", Image).LANCZOS

src = next((f for f in ("icon.jpg", "icon.jpeg", "icon.png") if os.path.exists(f)), None)
if not src:
    raise FileNotFoundError("Положи картинку с именем icon.jpg рядом с make_icon.py!")

img = ImageOps.fit(Image.open(src).convert("RGBA"), (512, 512), method=LANCZOS)
mask = Image.new("L", (512, 512), 0)
ImageDraw.Draw(mask).rounded_rectangle((0, 0, 511, 511), radius=105, fill=255)
img.putalpha(mask)

img.save(
    "icon.ico",
    format="ICO",
    sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
)
print(f"Готово! {src} -> icon.ico")