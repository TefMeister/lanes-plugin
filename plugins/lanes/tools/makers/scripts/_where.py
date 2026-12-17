"""Where the free local AI makers live on this PC (Lanes 0.136.0, docs/PROTOCOL.md section 56).

These scripts are copied into <makers_dir>/scripts by tools/makers.py, so every path is found from that folder:
  <makers_dir>/models/checkpoints, models/text_encoders   joined into ComfyUI's own model folders as "LanesMakers"
  <makers_dir>/trellis2                                    TRELLIS.2's own Python and code
  <makers_dir>/voices                                      Kokoro and Chatterbox's own Python
ComfyUI's address: LANES_COMFY_URL, else the first of 127.0.0.1:8188 / :8000 that answers.
"""
import json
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


_LISTED = {}   # (node, input) -> the model names ComfyUI lists, asked once per run


def _listed(node, key):
    """The names ComfyUI offers for one loader's input (GET /object_info/<node>), or [] when it does not answer."""
    if (node, key) not in _LISTED:
        names = []
        try:
            url = os.environ.get("LANES_COMFY_URL", "").rstrip("/") or comfy_url()
            with urllib.request.urlopen(f"{url}/object_info/{node}", timeout=5) as r:
                info = json.loads(r.read().decode("utf-8"))
            first = info.get(node, {}).get("input", {}).get("required", {}).get(key, [[]])[0]
            names = [n for n in first if isinstance(n, str)]
        except (OSError, ValueError, SystemExit, AttributeError, IndexError):
            names = []
        _LISTED[(node, key)] = names
    return _LISTED[(node, key)]


def model(name, node="CheckpointLoaderSimple", key="ckpt_name"):
    """A model file as ComfyUI names it. 0.137.2 (F-470): ComfyUI is asked where it lists the file: inside the joined
    LanesMakers folder first, else any listed path ending in the file name (a PC whose models sit under an older
    link, or straight in checkpoints); not listed, or no answer: the LanesMakers name as before."""
    want = LINK + "\\" + name
    names = _listed(node, key)
    if want in names or LINK + "/" + name in names:
        return want if want in names else LINK + "/" + name
    for n in names:
        if n.replace("/", "\\").split("\\")[-1] == name:
            return n
    return want
