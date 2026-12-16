---
name: game-assets
description: "Use before making a picture that will become a 3D game asset (a gun, a prop, a character), with ANY picture or 3D maker: ComfyUI/FLUX, Meshy, TRELLIS, an online generator. The side-view rule, the picture and model checks, and how to keep the work light on memory."
---

# Pictures that become good 3D models

A 3D maker builds whatever the picture shows, faithfully, including its mistakes. Two mistakes ruin most models:

1. **A turned camera.** A 3/4 view with perspective makes the near end bigger than the far end. The 3D maker reads
   that size difference as depth. Found 2026-12-16 on a rifle: from the front the model was one rifle, from above it
   was **two rifles side by side**. Props come out "welded together" at impossible angles the same way.
2. **Parts that make no sense.** Picture makers invent things: a grip stuck on sideways, a loose tube, two front
   sights. A paid maker (Meshy) quietly tidies some of that away; a local one (TRELLIS.2) builds it.

## The rule, whatever maker is used

- **Ask for a flat side view.** Guns and long things: *"seen exactly from the side, flat profile view, orthographic,
  the camera level with the weapon, the muzzle pointing right, the whole weapon visible with space around it, plain
  white background, even studio lighting"*. Describe the object first, then that line. With FLUX schnell this alone
  turned four angled pictures out of four into four side views.
- **Ask for one thing:** "one single ...". Picture makers that ignore "no ..." (FLUX schnell does) need it said as
  what IS there, not what is not.
- **Wide pictures for long things** (1344x768): a square one makes the maker crop or angle a rifle.
- **People and creatures:** straight from the front, A-pose, whole figure in frame, white background.
- **Pick the plain picture over the pretty one.** A flat, slightly boring side view beats a dramatic angle every time.
  Look at every candidate for parts that make no sense before picking: no check can see those yet.
- **Start from a flat picture you already have** when there is one (a game's own pickup sprite, a sketch):
  `flat_start.py` makes a clean start picture, `comfy_img2img.py` redraws it at about 0.85 strength. Lower strengths
  only recolour the blurred start; it keeps the layout loosely, so it is a second route, not a replacement.

## The two checks (in the makers' scripts, PROTOCOL section 56)

Run both with the trellis2 Python (`<makers_dir>/trellis2/venv/Scripts/python.exe`):

- **`pic_check.py <kind> <pictures...>`** before a picture goes to ANY 3D maker, paid ones included: a picture that
  fails costs credits for nothing. Fails: cut (touches the edge), bits (separate pieces), soft (blurred), thick (a
  long gun seen from an angle). Make more pictures until one passes, then still look at it.
- **`model_check.py <kind> <model.glb...>`** on every model, from any maker, before cubes, rigging or the game: fails
  a gun thicker than 20 % of its length (a doubled gun) and a model in several sizeable pieces.

## Keep the work light (a 32 GB PC runs out)

- **One heavy maker at a time.** Close the picture maker fully (its tray icon too) before a 3D job; free its memory
  between batches (`POST /free` to ComfyUI with `{"unload_models":true,"free_memory":true}`).
- **Watch free memory** beside every queue (a small loop that says when free memory drops under 4 GB).
- **Never load a whole high-detail model just to measure it**: sample points from its surface (model_check does).
- **Pictures are cheap, 3D is dear.** Make several pictures, check them, and send only the one that passed to the 3D
  maker. With a paid maker that is where the credits are saved: all pictures and checks on the PC, only checked
  pictures sent out, and simple props on the free local maker.
