"""Generate the Windows icon and splash/logo PNG from the Medicare logo.   python tools/make_assets.py"""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "static", "images", "logo2.jpg")
OUT = os.path.join(ROOT, "medicare_windows", "assets")
os.makedirs(OUT, exist_ok=True)

img = Image.open(SRC).convert("RGBA")
side = min(img.size)
img = img.crop(((img.width - side) // 2, (img.height - side) // 2, (img.width + side) // 2, (img.height + side) // 2)).resize((512, 512), Image.LANCZOS)
mask = Image.new("L", (512, 512), 0)
ImageDraw.Draw(mask).ellipse((0, 0, 511, 511), fill=255)         # the logo is a circle on a square JPEG: cut the corners
img.putalpha(mask)
img.save(os.path.join(OUT, "medicare-logo.png"))
img.save(os.path.join(OUT, "medicare.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("wrote", os.listdir(OUT))
