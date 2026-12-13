"""Make a picture ready for picture-to-3D: background (and soft shadows) to pure white by flood fill
from the edges, then padded to a square with a margin, so nothing is cropped.
Usage: python prep_square.py <in.png> <out.png> [tolerance=28] [size=1024]"""
import sys
from PIL import Image, ImageDraw, ImageFilter

src, dst = sys.argv[1], sys.argv[2]
tol = int(sys.argv[3]) if len(sys.argv) > 3 else 28
size = int(sys.argv[4]) if len(sys.argv) > 4 else 1024

im = Image.open(src).convert("RGB")
w, h = im.size
# flood fill from a grid of edge points with a marker colour
mark = (255, 0, 255)
for x in range(0, w, max(1, w // 40)):
    for y in (0, h - 1):
        if im.getpixel((x, y)) != mark:
            ImageDraw.floodfill(im, (x, y), mark, thresh=tol)
for y in range(0, h, max(1, h // 40)):
    for x in (0, w - 1):
        if im.getpixel((x, y)) != mark:
            ImageDraw.floodfill(im, (x, y), mark, thresh=tol)
px = im.load()
mask = Image.new("L", (w, h), 0)
mp = mask.load()
for y in range(h):
    for x in range(w):
        if px[x, y] == mark:
            px[x, y] = (255, 255, 255)
        else:
            mp[x, y] = 255
bbox = mask.getbbox()
obj = im.crop(bbox)
side = int(max(obj.size) * 1.12)
out = Image.new("RGB", (side, side), (255, 255, 255))
out.paste(obj, ((side - obj.width) // 2, (side - obj.height) // 2))
out.resize((size, size), Image.LANCZOS).save(dst)
print("OK", bbox, "->", dst)
