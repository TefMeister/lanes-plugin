"""Picture -> square picture with a SEE-THROUGH background, for the 3D step (2026-12-16 learning run): white, silver
and chrome things are pictured on a dark backdrop (on white they have no edge), and turning that backdrop white, as
prep_square.py does, would let trellis2_batch.py's white cut eat into a white mug again. A see-through picture is used
by trellis2_batch.py as it is.
Usage: python prep_alpha.py <in.png> <out.png> [tolerance=28] [size=1024] [--no-enclosed]
The background is flooded from the border (each start point's own colour, within the tolerance, like prep_square.py),
the object cropped, padded to a square with a margin; the background becomes transparent (white underneath)."""
import sys
import numpy as np
import cv2
from PIL import Image

ENCLOSED = "--no-enclosed" not in sys.argv      # chrome and silver mirror the dark backdrop: their reflections look
argv = [x for x in sys.argv if x != "--no-enclosed"]   # like trapped background and were cut out as holes (a paint can)
src, dst = argv[1], argv[2]
tol = int(argv[3]) if len(argv) > 3 else 28
size = int(argv[4]) if len(argv) > 4 else 1024
a = np.asarray(Image.open(src).convert("RGB"))
h, w = a.shape[:2]
flood = np.zeros((h + 2, w + 2), np.uint8)
flags = 4 | cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE | (255 << 8)
blur = cv2.GaussianBlur(a, (5, 5), 0)
for x in list(range(0, w, max(1, w // 60))) + [w - 1]:
    for y in (0, h - 1):
        if not flood[y + 1, x + 1]:
            cv2.floodFill(blur, flood, (x, y), 0, (tol,) * 3, (tol,) * 3, flags)
for y in list(range(0, h, max(1, h // 60))) + [h - 1]:
    for x in (0, w - 1):
        if not flood[y + 1, x + 1]:
            cv2.floodFill(blur, flood, (x, y), 0, (tol,) * 3, (tol,) * 3, flags)
bgmask = flood[1:-1, 1:-1] > 0
# background trapped inside a handle or a loop (the flood from the border cannot get in): every enclosed patch close
# to the backdrop's own colour, and not tiny, is background too (2026-12-16: the mug's handle hole stayed dark)
bgcol = np.median(a[bgmask], axis=0) if bgmask.any() else np.array([255, 255, 255])
near = (np.abs(a.astype(int) - bgcol).max(axis=2) <= tol).astype(np.uint8) & (~bgmask).astype(np.uint8)
n, lab, st, _ = cv2.connectedComponentsWithStats(near, connectivity=4)
for i in range(1, n if ENCLOSED else 1):
    if st[i, cv2.CC_STAT_AREA] >= 0.0005 * h * w:
        bgmask |= lab == i
obj = (~bgmask).astype(np.uint8)
# the floor shadow (2026-12-16: a white mug and a silver can on a dark backdrop got a dark floor disc in 3D): in the
# bottom third of the object, grey pixels no brighter than the backdrop (+ the tolerance) are shadow, not object;
# only the bottom third, so dark reflections up on a chrome body stay
ys, xs = np.nonzero(obj)
if len(ys):
    top, bot = ys.min(), ys.max()
    floor_from = int(top + (bot - top) * 0.66)
    luma = a.astype(int).mean(axis=2)
    grey = (a.max(axis=2).astype(int) - a.min(axis=2)) < 30
    shadow = (luma <= np.median(luma[bgmask]) + tol) & grey
    shadow[:floor_from] = False
    obj[shadow] = 0
obj = cv2.morphologyEx(obj, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
n, lab, st, _ = cv2.connectedComponentsWithStats(obj, connectivity=8)
if n > 1:     # the object = its big pieces only (10 % of the largest and up): shadow blobs and specks go
    big = st[1:, cv2.CC_STAT_AREA].max()
    keep = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 0.10 * big]
    obj = np.isin(lab, keep).astype(np.uint8)
ys, xs = np.nonzero(obj)
y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
rgb = a.copy()
rgb[obj == 0] = 255
rgba = np.dstack([rgb, obj * 255]).astype(np.uint8)[y0:y1, x0:x1]
side = int(max(rgba.shape[:2]) * 1.12)
out = Image.new("RGBA", (side, side), (255, 255, 255, 0))
out.paste(Image.fromarray(rgba, "RGBA"), ((side - rgba.shape[1]) // 2, (side - rgba.shape[0]) // 2))
out.resize((size, size), Image.LANCZOS).save(dst)
print("OK", (x0, y0, x1, y1), f"object {obj.sum() / obj.size:.0%} of the picture ->", dst)
