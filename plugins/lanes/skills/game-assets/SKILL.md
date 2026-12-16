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
- **Name the parts in order, with counts** (left to right for guns, top to bottom for people): *"a wooden stock,
  then the receiver with one pistol grip and one trigger guard below it, one straight magazine in front of the
  trigger guard, a wooden handguard, the long barrel, one front sight, a flash hider at the end"*. Picture makers
  follow a layout they are given far better than a list of things to leave out: with the parts named, 10 rifle
  pictures out of 10 came out as clean side views with almost no invented parts.
- **Ask for one connected thing:** "one single ..., one solid connected object, every part firmly attached to the
  body" (make_pictures.py adds it). Say where a part SITS when it matters: "directly in front of the trigger guard,
  touching it".
- **Ask for one thing:** "one single ...". Picture makers that ignore "no ..." (FLUX schnell does) need it said as
  what IS there, not what is not.
- **Wide pictures for long things** (1344x768): a square one makes the maker crop or angle a rifle.
- **People and creatures:** straight from the front, A-pose, whole figure in frame, white background.
- **Make many, keep few:** pictures take seconds, so make 8 to 12 per item (`make_pictures.py` builds the prompt
  from what / parts in order / materials, makes them, runs pic_check and shows only what passed).
- **Paint out a junk part** before the 3D step when the rest of the picture is right: `erase_parts.py` (boxes or
  polygons in the picture's own background colour, or keep only the biggest piece). Look at the result: a careless
  box nicks the part next to it.
- **Pick the plain picture over the pretty one.** A flat, slightly boring side view beats a dramatic angle every time.
  Look at every candidate for parts that make no sense before picking: no check can see those yet.
- **Start from a flat picture you already have** when there is one (a game's own pickup sprite, a sketch):
  `flat_start.py` makes a clean start picture, `comfy_img2img.py` redraws it at about 0.85 strength. Lower strengths
  only recolour the blurred start; it keeps the layout loosely, so it is a second route, not a replacement.

## What a 30-item learning run taught (2026-12-16)

- **The background:** "plain white background, soft even lighting" gives a light grey backdrop that changes per
  picture; "high key product photo on a seamless pure white background" or "isolated on white" gives white every time.
- **White, silver, chrome, white labels:** no edge on white (a white mug came out of the 3D maker in shreds; a bucket,
  a paint can, a wrench washed out and holed). Give them a clearly dark backdrop; "medium grey" came out light grey.
- **Clear glass:** ask for frosted or coloured glass; the 3D maker makes glass solid anyway.
- **Cords, drips, puddles** become loose bits: say where they end ("its cable coiled on the base", "drips ending on
  the can").
- **A small part by name draws the whole thing** ("revolver hammer" gave whole revolvers, 12 of 12); describe the
  shape only ("a small flat machined steel lever, a mechanical spare part": 12 of 12 lone parts).
- **Parts that touch, hang or nest** (a key on a rope, shells in a box, a gun's moving parts): picture them apart, side
  by side with gaps, in ONE picture so the sizes match; split the model per part; fit them together in Blender. Split
  what moves, what is a different material and what nests or hangs; keep small fixed things on; 5-8 parts a picture.
  Add one picture of the whole thing assembled as the fit reference.
- **Comes out well:** dark, colourful or matte things. **Comes out badly:** pale things on white (above), the hidden
  back of box-shaped things seen from the front (picture them 3/4 from above), round parts seen at an angle.
- **Lighting words** ("studio", "softbox") made no visible difference in the models. Ask for pure pictures: "flat
  even lighting, no shadows, no reflections, matte": glare bakes into the colours, shadows become floor slabs.
- **The cut-out decides everything, not the background colour:** `cutout_birefnet.py` (BiRefNet, a real cut-out
  model, MIT) cut a white mug out of a WHITE background, silver cans with their reflections, a bucket with its thin
  wire handle; the same pictures that came out of the 3D maker shredded and holed with a colour cut came out whole.
  Use it before every 3D step (TRELLIS.2's own hook for it is off in this build; a see-through picture is used as it
  is). The colour cuts below are the fallback.
- **Pale things on a dark backdrop, then a see-through cut-out** (`prep_alpha.py`: clears backdrop trapped in handles,
  drops the floor shadow, keeps the big pieces; the 3D maker uses a see-through picture as it is): a white mug went
  from shreds to a clean mug. Chrome and silver mirror any backdrop: a colour cut-out cannot tell their reflections
  from background (use `--no-enclosed`, or a real cut-out model).
- **Parts apart, proven:** a key and rope, a shell box and shells, a car wheel (tyre, rim, hub cap: exactly 3 parts)
  come out apart and to scale; `split_glb.py` writes one file per part. Exploded GUNS fail in the picture (the fast
  picture maker adds whole guns among the parts every time): gun parts one shape-described part per picture.
- **TRELLIS.2 settings:** keep 1024_cascade (512 and 1024 are a third faster but lose colour and grow films across
  openings); 100,000 faces looks the same as 200,000; memory is the same in every setting.
- **Memory (TRELLIS.2):** one model in a FRESH process uses about 13 GB of RAM and gives it back when the process
  ends; one process kept for many models built up and was stopped for low memory after 6 models, twice. On a 32 GB PC:
  a fresh process per model, nothing else heavy beside it (the picture maker closed: it holds 17 GB).

- **A paid maker (Meshy), measured on 3 items:** its value is the SHAPE all round (a TV's hidden back came out a
  clean slotted back where the free route gave mush), not the paint: retexturing a free-route model kept its faults.
  So the free route for most things, the paid maker's full image-to-3D for boxy things with a hidden back and hero
  assets; ask it for standard resolution (its Ultra default gave 94-110 MB files). It refuses gun parts.

- **Repainting without losing the shape:** Meshy's repaint (retexture) rescales and recentres the model (a chopper
  came back 5 % bigger, 26 triangles fewer) but, with "keep original UV", its paint pictures still fit the original's
  wrapping layout: `swap_paint.py` puts them onto the untouched original mesh (Blender, headless), so the shape stays
  exactly the same. Check the result by eye; if the paint lands wrong, bake instead.

- **Make the master at the highest useful detail, slim a game copy after.** TRELLIS.2 has 1536, 2048 and 4096
  cascade modes beside 1024: on a revolver frame (one test) 1536_cascade with 1,000,000 faces and 4096 paint was
  clearly sharper than 1024 (pins, wood, lettering) at the same ~13 GB of memory (6.6 GB graphics, 130 s); 2048 was
  sharper still but filled an empty opening with a white film. Keep the master untouched; `slim_game.py` makes the
  game copy (Decimate to --faces, the fine bumps baked into a new normal map on the graphics card): a 2.7-million
  -triangle chopper at 100,000 looked almost the same.

## The two checks (in the makers' scripts, PROTOCOL section 56)

Run both with the trellis2 Python (`<makers_dir>/trellis2/venv/Scripts/python.exe`):

- **`pic_check.py <kind> <pictures...>`** before a picture goes to ANY 3D maker, paid ones included: a picture that
  fails costs credits for nothing. Fails: cut (touches the edge), bits (separate pieces), soft (blurred), thick (a
  long gun seen from an angle). Make more pictures until one passes, then still look at it.
- **`model_check.py <kind> <model.glb...>`** on every model, from any maker, before cubes, rigging or the game: fails
  a gun thicker than 20 % of its length (a doubled gun) and a model in several sizeable pieces.
- **Two or three 3D tries per picture:** a 3D maker gives a slightly different model for each seed
  (`trellis2_make.py <picture> <out.glb> <seed>`); make seeds 1 to 3 and keep the one model_check likes best (in one
  piece, then the thinnest for its kind). About 2 minutes a try, no extra memory.
- **`clean_glb.py`** (Blender, headless) takes small loose bits off a model before it is shared, uploaded or built
  on: a stray dot by a rifle's grip came from the 3D maker, not the picture. It finds pieces by corners at the same
  place; Blender's own "separate by loose parts" sees a .glb's colour-map seams as cuts and would take 95 % away.
- **What no prompt fixes:** the hidden side. A one-picture 3D maker mirrors the side it sees (an ejection port on both
  sides); fix it by hand in Blender, or use a maker that guesses better.

## Keep the work light (a 32 GB PC runs out)

- **One heavy maker at a time.** Close the picture maker fully (its tray icon too) before a 3D job; free its memory
  between batches (`POST /free` to ComfyUI with `{"unload_models":true,"free_memory":true}`).
- **Watch free memory** beside every queue (a small loop that says when free memory drops under 4 GB).
- **Never load a whole high-detail model just to measure it**: sample points from its surface (model_check does).
- **Pictures are cheap, 3D is dear.** Make several pictures, check them, and send only the one that passed to the 3D
  maker. With a paid maker that is where the credits are saved: all pictures and checks on the PC, only checked
  pictures sent out, and simple props on the free local maker.
