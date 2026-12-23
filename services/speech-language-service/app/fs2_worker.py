"""MDL-06 for Hindi, Kannada, Tamil and Telugu (RC-047): IIT Madras FastSpeech2-HS voices with a HiFi-GAN vocoder,
run in a worker process of its own.

The voices need the project's own text front-end (ml/models/fastspeech2-hs, installed and patched by
tools/download_models.py). That front-end reads and writes files relative to the working directory: it extends its
phone dictionaries with new words, writes temporary word lists, and the Tamil parser copies its folder and runs shell
commands. So it never runs in the service process: this worker changes into a private, writable copy of the
front-end, and only the weights are read from the read-only model store. One worker serves one sentence at a time.

Synthesis is the upstream inference.py, without espnet2's training-side loaders (they import librosa and pyworld
for feature extraction, which inference never uses): the phone string is split into characters, mapped through the
model's token list, run through FastSpeech2, de-normalised with the shipped statistics and vocoded. The output was
checked against espnet2's Text2Speech on the same input (largest difference 6e-7).
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

SAMPLE_RATE = 22050
VOCODER = "vocoder/female/aryan/hifigan"  # one vocoder for every voice (the "dravidian" copy is the same file)
MEL_SCALE = 2.3262  # applied to the de-normalised mel before vocoding, as the upstream inference.py does
_WEIGHTS = ("model.pth", "*.safetensors")  # read from the model store, never copied
# One short sentence per voice at load: the first sentence of each language pays for its dictionary load and first
# allocations (1.1-1.7 s against 0.8-1.0 s), so that is paid at start-up instead of by a farmer.
WARM_UP = {"hindi": "खेत में पानी दें।", "kannada": "ಹೊಲಕ್ಕೆ ನೀರು ಹಾಕಿ.", "tamil": "வயலுக்கு நீர் பாய்ச்சுங்கள்.",
           "telugu": "పొలానికి నీరు పెట్టండి."}

_state: dict = {}


def init(model_dir: str, languages: list[str], threads: int) -> None:
    import torch
    torch.set_num_threads(threads)
    src = Path(model_dir)
    work = Path(tempfile.mkdtemp(prefix="fs2hs-"))
    shutil.copytree(src, work, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*_WEIGHTS, "MANIFEST.json"))
    os.chdir(work)
    # The front-end prints every step, and its shell commands inherit the same stream: keep it out of the service's
    # structured log (errors still reach stderr).
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    parser = work / "Unified_parser" / "pypi_package" / "src"
    sys.path[:0] = [str(work), str(work / "hifigan"), str(parser), str(parser / "indic_unified_parser")]

    import yaml
    from env import AttrDict  # the vocoder's own modules, from the copy
    from espnet2.tts.fastspeech2 import FastSpeech2
    from models import Generator
    from safetensors.torch import load_file
    from text_preprocess_for_inference import TTSDurAlignPreprocessor

    h = AttrDict(json.loads((src / VOCODER / "config.json").read_text()))
    vocoder = Generator(h)
    vocoder.load_state_dict(load_file(src / VOCODER / "generator.safetensors"))
    vocoder.eval()
    vocoder.remove_weight_norm()

    voices = {}
    for lang in languages:
        d = src / lang / "female" / "model"
        cfg = yaml.safe_load((d / "config.yaml").read_text())
        tokens = cfg["token_list"]
        model = FastSpeech2(idim=len(tokens), odim=80, **cfg["tts_conf"]).eval()
        state = torch.load(d / "model.pth", map_location="cpu", weights_only=True)
        model.load_state_dict({k[4:]: v for k, v in state.items() if k.startswith("tts.")}, strict=True)
        stats = np.load(d / "feats_stats.npz")
        mean = stats["sum"] / stats["count"]
        std = np.sqrt(np.maximum(stats["sum_square"] / stats["count"] - mean ** 2, 1e-20))
        voices[lang] = (model, {t: i for i, t in enumerate(tokens)},
                        torch.from_numpy(mean).float(), torch.from_numpy(std).float())
    _state.update(vocoder=vocoder, voices=voices, pre=TTSDurAlignPreprocessor(), dictionary={})
    for lang in languages:
        if lang in WARM_UP:
            synthesize(WARM_UP[lang], lang)


def ready() -> list[str]:
    """Runs the initialiser (on the first task) and reports the voices it loaded."""
    return sorted(_state["voices"])


def synthesize(text: str, language: str) -> np.ndarray:
    import torch
    model, index, mean, std = _state["voices"][language]
    phones, _ = _state["pre"].preprocess(text, language, "female", _state["dictionary"])
    spoken = " ".join(p for p in phones if p.strip())
    ids = [index.get("<space>" if c == " " else c, index["<unk>"]) for c in spoken.strip()]
    if not ids:
        return np.zeros(SAMPLE_RATE // 4, dtype=np.float32)
    with torch.inference_mode():
        mel = model.inference(text=torch.tensor(ids))["feat_gen"] * std + mean
        audio = _state["vocoder"](mel.T.unsqueeze(0) * MEL_SCALE).squeeze()
    return np.clip(audio.numpy(), -1.0, 1.0).astype(np.float32)
