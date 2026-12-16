"""Paint junk out of a picture before it goes to 3D (Lanes 0.137.0, skills/game-assets): a loose
tube, an extra sight or a floating bit would otherwise be built into the model faithfully.
Usage: python erase_parts.py <in.png> <out.png> [--keep-largest] [--box x1,y1,x2,y2 ...] [--poly x,y x,y x,y ... --end]
  --keep-largest  keep only the biggest piece of the object, everything separate goes to the background colour
  --box           paint a rectangle in the background colour (picture pixels, top-left origin); repeatable
  --poly ... --end paint a polygon in the background colour; repeatable
Prints how many pixels were painted. Look at the result before using it."""
import sys
import numpy as np
import cv2
from PIL import Image, ImageDraw

src, dst = sys.argv[1], sys.argv[2]
args = sys.argv[3:]
im = Image.open(src).convert("RGB")
a0 = np.asarray(im).copy()
# fill with the picture's own background (the median of its border), not pure white: an off-white backdrop would
# otherwise show the painted patches, and the 3D step's white cut would treat them differently from the rest
BG = tuple(int(v) for v in np.median(np.concatenate([a0[0], a0[-1], a0[:, 0], a0[:, -1]]), axis=0))
d = ImageDraw.Draw(im)
i = 0
while i < len(args):
    if args[i] == "--box":
        x1, y1, x2, y2 = map(int, args[i + 1].split(","))
        d.rectangle([x1, y1, x2, y2], fill=BG); i += 2
    elif args[i] == "--poly":
        pts = []
        i += 1
        while args[i] != "--end":
            pts.append(tuple(map(int, args[i].split(",")))); i += 1
        d.polygon(pts, fill=BG); i += 1
    else:
        i += 1
a = np.asarray(im).copy()
if "--keep-largest" in args:
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]).astype(int)
    m = (np.abs(a.astype(int) - np.median(border, axis=0)).max(axis=2) > 45).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    if n > 2:
        big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        a[(lab != big) & (lab != 0)] = BG
Image.fromarray(a).save(dst)
print("ERASED", int((np.abs(a.astype(int) - a0.astype(int)).sum(axis=2) > 0).sum()), "pixels ->", dst)
