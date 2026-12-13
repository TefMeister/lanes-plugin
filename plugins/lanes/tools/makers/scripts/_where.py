"""Where the free local AI makers live on this PC (Lanes 0.136.0, docs/PROTOCOL.md section 56).

These scripts are copied into <makers_dir>/scripts by tools/makers.py, so every path is found from that folder:
  <makers_dir>/models/checkpoints, models/text_encoders   joined into ComfyUI's own model folders as "LanesMakers"
  <makers_dir>/trellis2                                    TRELLIS.2's own Python and code
  <makers_dir>/voices                                      Kokoro and Chatterbox's own Python
ComfyUI's address: LANES_COMFY_URL, else the first of 127.0.0.1:8188 / :8000 that answers.
"""
import os
import urllib.request

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
MAKERS = os.path.dirname(SCRIPTS)
LINK = "LanesMakers"            # the folder name ComfyUI sees inside its checkpoints and text_encoders folders
TRELLIS2 = os.path.join(MAKERS, "trellis2")
VOICES = os.path.join(MAKERS, "voices")


def comfy_url():
    url = os.environ.get("LANES_COMFY_URL")
    if url:
        return url.rstrip("/")
    for port in (8188, 8000):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/system_stats", timeout=2)
            return f"http://127.0.0.1:{port}"
        except OSError:
            continue
    raise SystemExit("ComfyUI is not running: open the ComfyUI app first (its window can stay in the background)")


def model(name):
    """A model file as ComfyUI names it (inside the joined LanesMakers folder)."""
    return LINK + "\\" + name
