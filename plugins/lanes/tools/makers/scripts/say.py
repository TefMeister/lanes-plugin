"""Text -> speech, locally.
  Kokoro (fast, clear, many stock voices):   python say.py kokoro "<text>" <out.wav> [voice=am_michael]
  Chatterbox (copies a voice from a short sample, emotion dial):
                                             python say.py chatterbox "<text>" <out.wav> [sample.wav] [exaggeration=0.5]
Run with the voices folder's own Python: <makers_dir>/voices/venv/Scripts/python.exe (Lanes 0.136.0).
Kokoro: Apache-2.0 (hexgrad). Chatterbox: MIT (Resemble AI); its voices carry an inaudible watermark."""
import sys, soundfile as sf

engine, text, out = sys.argv[1], sys.argv[2], sys.argv[3]
if engine == "kokoro":
    from kokoro import KPipeline
    import numpy as np
    voice = sys.argv[4] if len(sys.argv) > 4 else "am_michael"
    pipe = KPipeline(lang_code="a" if voice[0] == "a" else "b")
    audio = np.concatenate([a for _, _, a in pipe(text, voice=voice)])
    sf.write(out, audio, 24000)
elif engine == "chatterbox":
    from chatterbox.tts import ChatterboxTTS
    import torchaudio
    model = ChatterboxTTS.from_pretrained(device="cuda")
    sample = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] != "-" else None
    exag = float(sys.argv[5]) if len(sys.argv) > 5 else 0.5
    wav = model.generate(text, audio_prompt_path=sample, exaggeration=exag)
    torchaudio.save(out, wav, model.sr)
print("SAVED", out)
