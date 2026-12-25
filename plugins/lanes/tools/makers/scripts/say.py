"""Text -> speech, locally.
  Kokoro (fast, clear, many stock voices):   python say.py kokoro "<text>" <out.wav> [voice=am_michael]
  Chatterbox (copies a voice from a short sample, emotion dial):
                                             python say.py chatterbox "<text>" <out.wav> [sample.wav] [exaggeration=0.5]
Run with the voices folder's own Python: <makers_dir>/voices/venv/Scripts/python.exe (Lanes 0.136.0).
The models lie in <makers_dir>/voices/models: `makers.py get voices` fetches them, at exactly the versions on Lanes' list and
looked into. This script fetches nothing (0.141.0: before, it used whatever its makers had online at the first use).
Kokoro: Apache-2.0 (hexgrad). Chatterbox: MIT (Resemble AI); its voices carry an inaudible watermark."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _where  # noqa: E402
os.environ["HF_HUB_OFFLINE"] = "1"
import soundfile as sf  # noqa: E402

engine, text, out = sys.argv[1], sys.argv[2], sys.argv[3]
MODELS = os.environ.get("LANES_VOICE_MODELS") or os.path.join(_where.VOICES, "models")


def here(*parts):
    p = os.path.join(MODELS, *parts)
    if not os.path.isfile(p):
        sys.exit("%s is not here: run Lanes' tools/makers.py get voices" % os.path.basename(p))
    return p


if engine == "kokoro":
    from kokoro import KModel, KPipeline
    import numpy as np
    import torch
    voice = sys.argv[4] if len(sys.argv) > 4 else "am_michael"
    repo = "hexgrad/Kokoro-82M"
    model = KModel(repo_id=repo, config=here("kokoro", "config.json"), model=here("kokoro", "kokoro-v1_0.pth"))
    model = model.to("cuda" if torch.cuda.is_available() else "cpu").eval()
    pipe = KPipeline(lang_code="a" if voice[0] == "a" else "b", repo_id=repo, model=model)
    audio = np.concatenate([a for _, _, a in pipe(text, voice=here("kokoro", "voices", voice + ".pt"))])
    sf.write(out, audio, 24000)
elif engine == "chatterbox":
    from chatterbox.tts import ChatterboxTTS
    import torchaudio
    model = ChatterboxTTS.from_local(os.path.dirname(here("chatterbox", "conds.pt")), "cuda")
    sample = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] != "-" else None
    exag = float(sys.argv[5]) if len(sys.argv) > 5 else 0.5
    wav = model.generate(text, audio_prompt_path=sample, exaggeration=exag)
    torchaudio.save(out, wav, model.sr)
print("SAVED", out)
