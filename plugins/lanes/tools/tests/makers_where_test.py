"""makers_where_test.py - the makers find a model wherever ComfyUI lists it (0.137.2, F-470).

2026-12-17, Build PC: make_pictures.py / comfy_gen.py failed every picture: they asked ComfyUI for
"LanesMakers\\flux1-schnell-fp8.safetensors" while this PC's ComfyUI lists the model at the top of its checkpoints
folder (an older link). A pretend ComfyUI answers /object_info with a model list; checks: the name ComfyUI lists is
used (LanesMakers first when it is there, else any listed path ending in the file name), and with no answer the old
LanesMakers name is kept. Exit 0 = pass."""
import http.server
import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "makers", "scripts"))
import _where  # noqa: E402

fails = 0
LISTS = {"CheckpointLoaderSimple": ["flux1-schnell-fp8.safetensors", "other\\x.safetensors"],
         "CLIPLoader": ["LanesMakers\\t5gemma_b_b_ul2.safetensors", "t5gemma_b_b_ul2.safetensors"]}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        node = self.path.rsplit("/", 1)[-1]
        if node in LISTS:
            key = "ckpt_name" if node == "CheckpointLoaderSimple" else "clip_name"
            body = {node: {"input": {"required": {key: [LISTS[node]]}}}}
        else:
            body = {}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def check(ok, what):
    global fails
    print(("PASS " if ok else "FAIL ") + what)
    fails += 0 if ok else 1


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["LANES_COMFY_URL"] = "http://127.0.0.1:%d" % srv.server_address[1]
got = _where.model("flux1-schnell-fp8.safetensors")
check(got == "flux1-schnell-fp8.safetensors", "a checkpoint listed outside LanesMakers is found there (%s)" % got)
got = _where.model("t5gemma_b_b_ul2.safetensors", "CLIPLoader", "clip_name")
check(got == "LanesMakers\\t5gemma_b_b_ul2.safetensors", "LanesMakers wins when both are listed (%s)" % got)
got = _where.model("nowhere.safetensors")
check(got == "LanesMakers\\nowhere.safetensors", "a model ComfyUI does not list keeps the LanesMakers name (%s)" % got)
srv.shutdown()
os.environ["LANES_COMFY_URL"] = "http://127.0.0.1:9"
_where._LISTED.clear()
got = _where.model("flux1-schnell-fp8.safetensors")
check(got == "LanesMakers\\flux1-schnell-fp8.safetensors", "no ComfyUI answer: the LanesMakers name as before (%s)" % got)
print("%d failure(s)" % fails)
sys.exit(1 if fails else 0)
