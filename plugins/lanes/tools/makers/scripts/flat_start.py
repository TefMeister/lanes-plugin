"""Make a start picture for comfy_img2img.py from a flat side view: a game's own sprite, a sketch, an outline (Lanes
0.137.0, the side-view rule, skills/game-assets). A pickup sprite is already a flat side view with the right parts.
Usage: python flat_start.py <sprite.png> <out.png> [width=1344] [height=768] [fill=0.86] [--flip]
A sprite stored blown up (8x on a reference sheet) is first brought back to its real pixel size; it is then softened
(its pixel steps would come back as blocks), scaled to fill `fill` of the width or height, centred on white.
--flip mirrors it."""
import sys
from PIL import Image, ImageFilter

src, dst = sys.argv[1], sys.argv[2]
rest = [a for a in sys.argv[3:] if not a.startswith("--")]
W = int(rest[0]) if len(rest) > 0 else 1344
H = int(rest[1]) if len(rest) > 1 else 768
FILL = float(rest[2]) if len(rest) > 2 else 0.86

im = Image.open(src).convert("RGBA")
box = im.getbbox()
im = im.crop(box)
if "--flip" in sys.argv:
    im = im.transpose(Image.FLIP_LEFT_RIGHT)
# reference sheets store sprites already blown up (8x): find the real pixel size first, so the softening matches it
for n in (8, 6, 4, 3, 2):
    if im.width % n == 0 and im.height % n == 0:
        small = im.resize((im.width // n, im.height // n), Image.NEAREST)
        if small.resize(im.size, Image.NEAREST).tobytes() == im.tobytes():
            im = small
            break
k = min(W * FILL / im.width, H * FILL / im.height)
big = im.resize((round(im.width * k), round(im.height * k)), Image.BICUBIC)
big = big.filter(ImageFilter.GaussianBlur(radius=k / 3))
out = Image.new("RGB", (W, H), (255, 255, 255))
out.paste(big, ((W - big.width) // 2, (H - big.height) // 2), big)
out.save(dst)
print("START", dst, out.size, "scale %.1f" % k)
