"""Model download job (AGN-DOC-13 §5): read ml/models.yaml → fetch the pinned revision → verify SHA-256 →
convert → smoke test → install under ml/models/<id>/<short-sha>/ → point `current` at it.

The model store is written only by this job. The committed manifest (ml/manifests/<id>.json) records
the SHA-256 of every downloaded file the first time; later downloads must match it.

    .venv/bin/python tools/download_models.py                 # every non-gated model
    .venv/bin/python tools/download_models.py bge-m3 ...      # selected models
    .venv/bin/python tools/download_models.py --gated         # also gated ones (needs `hf auth login`)
"""
import argparse
import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml
from agn_common import model_integrity

ROOT = Path(__file__).resolve().parents[1]
STORE = Path(os.environ.get("AGN_MODEL_STORE", ROOT / "ml" / "models"))
MANIFESTS = ROOT / "ml" / "manifests"

# AGN-DOC-16 §7 leaf-gate prompts (the five diagnosable crops of AGN-DOC-02 §4.2).
GATE_CROPS = ["tomato", "potato", "maize", "rice", "wheat"]
GATE_LEAF = [f"a close-up photo of a {c} leaf" for c in GATE_CROPS] + ["a photo of a diseased plant leaf",
                                                                      "a photo of a green leaf"]
GATE_OTHER = ["a photo of a person", "a photo of an animal", "a photo of a document or screen",
              "a photo of a whole field", "a photo of fruit or vegetables", "a photo of soil", "a photo of a room",
              "a photo of a vehicle"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def log(msg: str) -> None:
    print(f"[models] {msg}", flush=True)


# ------------------------------------------------------------------ conversions (each writes into `out`)
def convert_none(src: Path, out: Path, spec: dict) -> None:
    for p in src.rglob("*"):
        if p.is_file() and ".cache" not in p.parts:
            dst = out / p.relative_to(src)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)


def convert_llama_requantize(src: Path, out: Path, spec: dict) -> None:
    """RC-012: Qwen publishes Q8_0 only; Q4_K_M is produced with llama.cpp's own quantiser."""
    q8 = next(src.glob("*Q8_0.gguf"))
    tool = shutil.which("llama-quantize")
    if not tool:
        raise SystemExit("llama-quantize not found: brew install llama.cpp")
    subprocess.run([tool, "--allow-requantize", str(q8), str(out / "Qwen3-1.7B-Q4_K_M.gguf"), "Q4_K_M"], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for extra in ("LICENSE", "README.md"):
        if (src / extra).exists():
            shutil.copy2(src / extra, out / extra)


def _copy_tokenizer(src: Path, out: Path) -> None:
    for name in ("tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model",
                 "config.json"):
        for cand in (src / name, src / "onnx" / name):
            if cand.exists():
                shutil.copy2(cand, out / name)
                break


def convert_onnx_int8(src: Path, out: Path, spec: dict) -> None:
    """BGE-M3 and the mMiniLM ranker ship an fp32 ONNX graph; int8 dynamic quantisation per AGN-DOC-13 §3."""
    from onnxruntime.quantization import QuantType, quantize_dynamic
    quantize_dynamic(str(src / "onnx" / "model.onnx"), str(out / "model.onnx"), weight_type=QuantType.QInt8,
                     use_external_data_format=False)
    _copy_tokenizer(src, out)


def convert_optimum_onnx_int8_reranker(src: Path, out: Path, spec: dict) -> None:
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from optimum.onnxruntime import ORTModelForSequenceClassification
    tmp = out.parent / (out.name + ".fp32")
    ORTModelForSequenceClassification.from_pretrained(str(src), export=True).save_pretrained(tmp)
    quantize_dynamic(str(tmp / "model.onnx"), str(out / "model.onnx"), weight_type=QuantType.QInt8)
    _copy_tokenizer(src, out)
    shutil.rmtree(tmp, ignore_errors=True)


def convert_clip_leaf_gate(src: Path, out: Path, spec: dict) -> None:
    """AGN-DOC-16 §7: image and text encoders exported separately to ONNX."""
    import torch
    from transformers import CLIPModel

    model = CLIPModel.from_pretrained(str(src)).eval().requires_grad_(False)

    class Image(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.m = model

        def forward(self, pixel_values):
            return self.m.get_image_features(pixel_values=pixel_values)

    class Text(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.m = model

        def forward(self, input_ids, attention_mask):
            return self.m.get_text_features(input_ids=input_ids, attention_mask=attention_mask)

    with torch.no_grad():
        torch.onnx.export(Image(), (torch.zeros(1, 3, 224, 224),), str(out / "image_encoder.onnx"),
                          input_names=["pixel_values"], output_names=["image_embeds"],
                          dynamic_axes={"pixel_values": {0: "batch"}, "image_embeds": {0: "batch"}}, opset_version=17,
                          dynamo=False)
        ids = torch.ones(2, 16, dtype=torch.long)
        torch.onnx.export(Text(), (ids, ids), str(out / "text_encoder.onnx"),
                          input_names=["input_ids", "attention_mask"], output_names=["text_embeds"],
                          dynamic_axes={"input_ids": {0: "batch", 1: "seq"}, "attention_mask": {0: "batch", 1: "seq"},
                                        "text_embeds": {0: "batch"}}, opset_version=17, dynamo=False)
    for name in ("tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt", "special_tokens_map.json",
                 "preprocessor_config.json", "config.json"):
        if (src / name).exists():
            shutil.copy2(src / name, out / name)
    (out / "prompts.json").write_text(json.dumps({"leaf": GATE_LEAF, "other": GATE_OTHER, "logit_scale": 100.0,
                                                  "threshold": 0.5}, indent=2))


def convert_parler_codec_onnx(src: Path, out: Path, spec: dict) -> None:
    """RC-035: the DAC decoder of Indic Parler-TTS, exported to ONNX. In the Linux arm64 PyTorch build its transposed
    convolutions run through oneDNN about 7x slower than the reference kernels; ONNX Runtime decodes the same codes
    2.5x faster than PyTorch with oneDNN disabled. Installed only if it matches PyTorch."""
    import numpy as np
    import onnxruntime as ort
    import torch
    from parler_tts import ParlerTTSForConditionalGeneration

    full = ParlerTTSForConditionalGeneration.from_pretrained(str(src), low_cpu_mem_usage=True).eval()
    codec = full.audio_encoder.eval()
    config = {"sampling_rate": int(full.config.sampling_rate), "num_codebooks": int(full.decoder.num_codebooks),
              "codebook_size": int(codec.config.codebook_size)}
    del full

    class Decode(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.m = codec

        def forward(self, codes):  # (1, num_codebooks, frames) int64 -> (1, samples) float32
            return self.m.decode(audio_codes=codes).audio_values

    dec = Decode().eval()
    gen = torch.Generator().manual_seed(0)
    probe = torch.randint(0, config["codebook_size"], (1, config["num_codebooks"], 120), generator=gen)
    with torch.inference_mode():
        torch.onnx.export(dec, (probe,), str(out / "codec_decoder.onnx"), input_names=["codes"],
                          output_names=["audio"], dynamic_axes={"codes": {2: "frames"}, "audio": {1: "samples"}},
                          opset_version=17, dynamo=False)
        sess = ort.InferenceSession(str(out / "codec_decoder.onnx"), providers=["CPUExecutionProvider"])
        for frames in (30, 241):
            codes = torch.randint(0, config["codebook_size"], (1, config["num_codebooks"], frames), generator=gen)
            want = dec(codes).numpy()
            got = sess.run(None, {"codes": codes.numpy()})[0]
            diff = float(np.abs(got - want).max()) if got.shape == want.shape else float("inf")
            if diff > 1e-4:
                raise RuntimeError(f"codec ONNX differs from PyTorch at {frames} frames: {got.shape} vs "
                                   f"{want.shape}, max {diff:.2e}")
    (out / "config.json").write_text(json.dumps(config, indent=2))


def convert_conformer_int8(src: Path, out: Path, spec: dict) -> None:
    """RC-036: IndicConformer's encoder with its MatMul/Gemm weights in dynamic INT8 (per channel; convolutions stay
    FP32). On 160 FLEURS test sentences (hi/kn/te/ta) CER moved 3.49→3.58, 3.95→4.05, 5.10→5.12, 11.13→11.44 % and
    the encoder ran 2.2x faster; weights 2.4 GB → 0.84 GB. Only the CTC path this service uses is kept (RC-015)."""
    import onnx
    from onnxruntime.quantization import QuantType, quantize_dynamic
    assets = src / "assets"
    enc = onnx.load(str(assets / "encoder.onnx"), load_external_data=False)
    external = {e.value for t in enc.graph.initializer for e in t.external_data if e.key == "location"}
    rnnt = {"rnnt_decoder.onnx", "joint_enc.onnx", "joint_pred.onnx", "joint_pre_net.onnx"}
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if not p.is_file() or ".cache" in rel.parts:
            continue
        if rel.parent == Path("assets") and (rel.name in external or rel.name == "encoder.onnx" or rel.name in rnnt
                                              or rel.name.startswith("joint_post_net_")):
            continue
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, out / rel)
    quantize_dynamic(str(assets / "encoder.onnx"), str(out / "assets" / "encoder.onnx"), weight_type=QuantType.QInt8,
                     op_types_to_quantize=["MatMul", "Gemm"], per_channel=True, use_external_data_format=True,
                     extra_options={"MatMulConstBOnly": True})


def convert_clip_gate_int8(src: Path, out: Path, spec: dict) -> None:
    """RC-041: the leaf gate's image encoder with its MatMul/Gemm weights in dynamic INT8 (per channel); the text
    encoder, used once at start-up, stays FP32. On 300 test leaves and 60 non-leaf images every decision at 0.50 matched
    FP32 (mean |Δscore| 0.001 on leaves); 352 MB → 96 MB, same latency (~11 ms, 2 threads)."""
    from onnxruntime.quantization import QuantType, quantize_dynamic
    for p in sorted(src.iterdir()):
        if p.is_file() and p.name not in ("image_encoder.onnx", "MANIFEST.json"):
            shutil.copy2(p, out / p.name)
    quantize_dynamic(str(src / "image_encoder.onnx"), str(out / "image_encoder.onnx"), weight_type=QuantType.QInt8,
                     op_types_to_quantize=["MatMul", "Gemm"], per_channel=True, extra_options={"MatMulConstBOnly": True})


FS2_LANGUAGES = ("hindi", "kannada", "tamil", "telugu")
# RC-047 patches to the IIT Madras front-end, applied at install (the upstream files stay as published in the
# source hashes of the manifest). Each must match exactly once, so a new upstream revision cannot drift silently.
FS2_PATCHES = [
    # the Tamil parser runs a bundled x86-64 executable, which cannot run on arm64 hosts; the same program ships as
    # Python source next to it, with the same arguments
    ("ssn_parser_new/scripts/vul.py",
     'command = ["scripts/tamil_trans_py", "lists/tamil_map", sys.argv[1], "lists/trans_word"]',
     'command = [sys.executable, "scripts/tamil_trans_py.py", "lists/tamil_map", sys.argv[1], "lists/trans_word"]'),
    # g2p_en (English pronunciation, with NLTK data it downloads on import) is constructed as soon as the module is
    # imported, for every language. These voices never speak English text, so it is loaded only if it is used.
    ("text_preprocess_for_inference.py",
     "from g2p_en import G2p\n",
     "class G2p:  # AgroNova RC-047: g2p_en loads only if English is phonified\n"
     "    def __init__(self):\n        self._g2p = None\n\n"
     "    def __call__(self, *args, **kwargs):\n        if self._g2p is None:\n"
     "            from g2p_en import G2p as _G2p\n            self._g2p = _G2p()\n"
     "        return self._g2p(*args, **kwargs)\n"),
]


FS2_VOCODER = "vocoder/female/aryan/hifigan/generator"
# The vocoder is saved in PyTorch's pre-1.6 format, which torch 2.16 no longer reads with weights_only. It is read
# once here, with torch 2.9 from the speech runtime's environment (whose weights-only unpickler still accepts that
# format and executes nothing), and written as safetensors, so the service never unpickles it.
FS2_VOCODER_TO_SAFETENSORS = """
import sys, torch
from safetensors.torch import save_file
state = torch.load(sys.argv[1], map_location="cpu", weights_only=True)["generator"]
save_file({k: v.contiguous() for k, v in state.items()}, sys.argv[2])
"""


def convert_fastspeech2_hs(src: Path, out: Path, spec: dict) -> None:
    convert_none(src, out, spec)
    (out / "ssn_parser_new" / "scripts" / "tamil_trans_py").unlink(missing_ok=True)  # the x86-64 executable
    legacy = out / FS2_VOCODER
    speech_python = ROOT / ".venv-speech" / "bin" / "python"
    subprocess.run([str(speech_python), "-I", "-c", FS2_VOCODER_TO_SAFETENSORS, str(legacy),
                    str(legacy.with_suffix(".safetensors"))], check=True)
    legacy.unlink()
    for rel, old, new in FS2_PATCHES:
        f = out / rel
        text = f.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise SystemExit(f"{spec['id']}: patch for {rel} matches {text.count(old)} times, expected 1")
        f.write_text(text.replace(old, new), encoding="utf-8")


def fetch_files(spec: dict, src: Path) -> None:
    """Files the Hub serves but snapshot_download refuses (models.yaml `files`), fetched from the pinned revision's
    URL and checked against the SHA-256 pinned next to them before anything else sees them."""
    import urllib.request
    for f in spec.get("files", []):
        url = f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{f['path']}"
        dst = src / f["path"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        log(f"{spec['id']}: fetching {f['path']} by URL")
        req = urllib.request.Request(url, headers={"User-Agent": "model-download/1.0"})
        with urllib.request.urlopen(req, timeout=600) as r, dst.open("wb") as w:
            shutil.copyfileobj(r, w, 1 << 20)
        if (got := sha256(dst)) != f["sha256"]:
            dst.unlink()
            raise SystemExit(f"{spec['id']}: {f['path']} SHA-256 {got} is not the pinned {f['sha256']}")


CONVERTERS = {"none": convert_none, "fastspeech2_hs": convert_fastspeech2_hs,
              "llama_requantize": convert_llama_requantize, "onnx_int8": convert_onnx_int8,
              "optimum_onnx_int8_reranker": convert_optimum_onnx_int8_reranker, "clip_leaf_gate": convert_clip_leaf_gate,
              "parler_codec_onnx": convert_parler_codec_onnx, "conformer_int8": convert_conformer_int8,
              "clip_gate_int8": convert_clip_gate_int8}


# ------------------------------------------------------------------ smoke tests (fixed input → recorded output hash)
def _digest(values) -> str:
    import numpy as np
    return hashlib.sha256(np.round(np.asarray(values, dtype="float64"), 3).tobytes()).hexdigest()[:16]


def smoke(spec: dict, out: Path) -> str:
    kind = spec["id"]
    if kind.startswith("qwen3"):
        return f"gguf {(out / 'Qwen3-1.7B-Q4_K_M.gguf').stat().st_size}"
    if kind in ("bge-m3", "bge-reranker-v2-m3"):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        tok = Tokenizer.from_file(str(out / "tokenizer.json"))
        sess = ort.InferenceSession(str(out / "model.onnx"), providers=["CPUExecutionProvider"])
        pair = kind != "bge-m3"
        enc = tok.encode("tomato leaf curl", "whitefly spreads leaf curl virus") if pair else tok.encode("tomato leaf curl")
        names = {i.name for i in sess.get_inputs()}
        feed = {"input_ids": [enc.ids], "attention_mask": [enc.attention_mask]}
        import numpy as np
        res = sess.run(None, {k: np.array(v, dtype=np.int64) for k, v in feed.items() if k in names})
        return f"out {_digest(res[0].ravel()[:8])} shape {list(res[0].shape)}"
    if kind == "mmarco-mminilm-l12":  # the ranker must put the relevant passage first, in English and in Hindi
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        tok = Tokenizer.from_file(str(out / "tokenizer.json"))
        sess = ort.InferenceSession(str(out / "model.onnx"), providers=["CPUExecutionProvider"])
        names = {i.name for i in sess.get_inputs()}

        def logit(q: str, p: str) -> float:
            enc = tok.encode(q, p)
            feed = {"input_ids": [enc.ids], "attention_mask": [enc.attention_mask], "token_type_ids": [enc.type_ids]}
            return float(sess.run(None, {k: np.array(v, dtype=np.int64) for k, v in feed.items() if k in names})[0].ravel()[0])
        cases = [("what spreads tomato leaf curl", "Whiteflies spread the tomato leaf curl virus.",
                  "Irrigate wheat three weeks after sowing."),
                 ("टमाटर में पत्ती मोड़ने वाला रोग कौन फैलाता है", "सफेद मक्खी टमाटर में पत्ती मोड़ने वाला विषाणु फैलाती है।",
                  "गेहूं की बुवाई के तीन सप्ताह बाद सिंचाई करें।")]
        margins = [logit(q, good) - logit(q, bad) for q, good, bad in cases]
        if min(margins) <= 0:
            raise RuntimeError(f"ranker ordering failed: margins {margins}")
        return "margins " + ", ".join(f"{m:.2f}" for m in margins)
    if kind == "whisper-small-ct2":
        import numpy as np
        from faster_whisper import WhisperModel
        model = WhisperModel(str(out), device="cpu", compute_type="int8")
        segments, info = model.transcribe(np.zeros(16000, dtype=np.float32), language="en")
        list(segments)
        return f"loaded duration {info.duration}"
    if kind in ("clip-vit-b32", "clip-vit-b32-int8"):
        import numpy as np
        import onnxruntime as ort
        img = ort.InferenceSession(str(out / "image_encoder.onnx"), providers=["CPUExecutionProvider"])
        e = img.run(None, {"pixel_values": np.zeros((1, 3, 224, 224), dtype=np.float32)})[0]
        return f"image {_digest(e.ravel()[:8])} dim {e.shape[1]}"
    if kind == "chronos-bolt-small":
        import torch
        from chronos import BaseChronosPipeline
        pipe = BaseChronosPipeline.from_pretrained(str(out), device_map="cpu", torch_dtype=torch.float32)
        q, mean = pipe.predict_quantiles(torch.arange(60, dtype=torch.float32)[None], prediction_length=7,
                                         quantile_levels=[0.1, 0.5, 0.9])
        return f"median {_digest(mean[0].numpy())}"
    if kind.startswith("indictrans2"):  # load the tokenizer and model and translate one sentence
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        src, tgt = ("eng_Latn", "hin_Deva") if "en-indic" in kind else ("hin_Deva", "eng_Latn")
        text = "Water the field in the evening." if src == "eng_Latn" else "शाम को खेत में पानी दें।"
        tok = AutoTokenizer.from_pretrained(str(out), trust_remote_code=True)
        model = AutoModelForSeq2SeqLM.from_pretrained(str(out), trust_remote_code=True).eval()
        model._supports_default_dynamic_cache = lambda: False  # legacy KV cache, as in speech-language-service
        enc = tok([f"{src} {tgt} {text}"], return_tensors="pt")
        with torch.inference_mode():
            ids = model.generate(**enc, num_beams=1, max_length=64)
        with tok.as_target_tokenizer():
            res = tok.batch_decode(ids, skip_special_tokens=True)[0]
        if not res.strip():
            raise RuntimeError("empty translation")
        return f"translated {len(res)} chars"
    if kind == "indic-parler-tts":  # both tokenizers load offline and encode Indic text and an English description
        from tokenizers import Tokenizer
        prompt = Tokenizer.from_file(str(out / "tokenizer.json")).encode("शाम को खेत में पानी दें।")
        desc_path = out / "description_tokenizer" / "tokenizer.json"
        if not desc_path.exists():
            raise RuntimeError("description_tokenizer missing")
        desc = Tokenizer.from_file(str(desc_path)).encode("A clear, calm voice.")
        if len(prompt.ids) < 3 or len(desc.ids) < 3:
            raise RuntimeError("tokenizers produced no tokens")
        return f"prompt {len(prompt.ids)} tokens, description {len(desc.ids)} tokens"
    if kind == "indic-conformer-600m-int8":  # the encoder runs on fixed features and the CTC head on its output
        import numpy as np
        import onnxruntime as ort
        enc = ort.InferenceSession(str(out / "assets" / "encoder.onnx"), providers=["CPUExecutionProvider"])
        ctc = ort.InferenceSession(str(out / "assets" / "ctc_decoder.onnx"), providers=["CPUExecutionProvider"])
        feats = np.random.default_rng(7).standard_normal((1, 80, 300)).astype(np.float32)
        o, n = enc.run(["outputs", "encoded_lengths"], {"audio_signal": feats, "length": np.array([300], dtype=np.int64)})
        lp = ctc.run(["logprobs"], {"encoder_output": o})[0]
        return f"encoder {tuple(o.shape)} ctc {tuple(lp.shape)} frames {int(n[0])}"
    if kind == "indic-parler-tts-codec":  # fixed codes decode to a fixed waveform
        import numpy as np
        import onnxruntime as ort
        cfg = json.loads((out / "config.json").read_text())
        sess = ort.InferenceSession(str(out / "codec_decoder.onnx"), providers=["CPUExecutionProvider"])
        codes = np.random.default_rng(0).integers(0, cfg["codebook_size"], (1, cfg["num_codebooks"], 40))
        audio = sess.run(None, {"codes": codes.astype(np.int64)})[0]
        return f"audio {_digest(audio.ravel()[::997][:16])} samples {audio.shape[1]}"
    if kind == "fastspeech2-hs":  # every voice and the vocoder load as PyTorch weights; the patches are in place
        import torch
        from safetensors.torch import load_file
        voc = load_file(out / f"{FS2_VOCODER}.safetensors")
        sizes = []
        for lang in FS2_LANGUAGES:
            d = out / lang / "female" / "model"
            missing = [n for n in ("config.yaml", "model.pth", "feats_stats.npz") if not (d / n).exists()]
            if missing:
                raise RuntimeError(f"{lang}: missing {missing}")
            state = torch.load(d / "model.pth", map_location="cpu", weights_only=True)
            sizes.append(sum(v.numel() for k, v in state.items() if k.startswith("tts.")))
        if "sys.executable" not in (out / "ssn_parser_new/scripts/vul.py").read_text():
            raise RuntimeError("Tamil parser patch missing")
        vocoder = sum(v.numel() for v in voc.values())
        return f"voices {len(sizes)} x {min(sizes)}-{max(sizes)} params, vocoder {vocoder} params"
    if kind == "indic-conformer-600m":
        names = {p.name for p in out.iterdir()}
        if not names & {"model.onnx", "assets"} and not any(n.endswith(".onnx") for n in names):
            raise RuntimeError(f"no ONNX weights in {sorted(names)[:10]}")
        return f"{len(names)} files"
    return "files present"


# ------------------------------------------------------------------ job
def install(spec: dict) -> None:
    from huggingface_hub import snapshot_download

    short = spec["revision"][:7]
    dest = STORE / spec["id"] / short
    if dest.exists():
        missing = [e for e in spec.get("extras", []) if not (dest / e["into"]).exists()]
        if missing:  # an extra added to the registry after this revision was installed
            extras = _install_extras(spec, dest, missing)
            _record_extras(spec, dest, extras)
            log(f"{spec['id']}@{short}: added {[e['into'] for e in missing]} — smoke: {smoke(spec, dest)}")
        else:
            log(f"{spec['id']}@{short} already installed")
        _point_current(spec["id"], short)
        return
    staging = STORE / ".staging" / spec["id"]
    shutil.rmtree(staging, ignore_errors=True)
    if parent := spec.get("from_installed"):  # converted from a model already installed at the same revision
        src = STORE / parent / short
        if not src.exists():
            raise SystemExit(f"{spec['id']}: install {parent}@{short} first")
        log(f"{spec['id']}: from installed {parent}@{short}")
    else:
        log(f"{spec['id']}: fetching {spec['repo']}@{short}")
        src = Path(snapshot_download(spec["repo"], revision=spec["revision"], allow_patterns=spec["allow"],
                                     local_dir=staging / "src"))
        fetch_files(spec, src)

    files = {str(p.relative_to(src)): sha256(p) for p in sorted(src.rglob("*"))
             if p.is_file() and ".cache" not in p.parts
             and (not parent or any(fnmatch.fnmatch(str(p.relative_to(src)), pat) for pat in spec["allow"]))}
    manifest_path = MANIFESTS / f"{spec['id']}.json"
    recorded = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
    if recorded and recorded["source"]["revision"] == spec["revision"]:
        mismatch = {f for f, h in files.items() if recorded["sha256"].get(f) not in (None, h)}
        if mismatch:
            raise SystemExit(f"{spec['id']}: SHA-256 mismatch for {sorted(mismatch)}")

    out = staging / "out"
    out.mkdir(parents=True)
    log(f"{spec['id']}: converting ({spec['convert']})")
    CONVERTERS[spec["convert"]](src, out, spec)
    extras = _install_extras(spec, out, spec.get("extras", []))
    log(f"{spec['id']}: smoke test")
    result = smoke(spec, out)

    installed = {str(p.relative_to(out)): p.stat().st_size for p in sorted(out.rglob("*")) if p.is_file()}
    installed_sha256 = model_integrity.record(out)  # checked by every service before loading (AGN-DOC-20 §10)
    manifest = {"model_id": spec["id"], "version": spec["version"],
                "source": {"repo": spec["repo"], "revision": spec["revision"], "files": sorted(files)},
                "sha256": files, "installed": installed, "installed_sha256": installed_sha256,
                "licence": spec["licence"], "training_data_terms": "see model card", "gated": spec["gated"],
                "format": spec["format"], "quantisation": spec["quantisation"], "service": spec["service"],
                **({"extras": extras} if extras else {}), "smoke": result,
                "downloaded_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2))
    MANIFESTS.mkdir(parents=True, exist_ok=True)
    if not recorded or recorded["source"]["revision"] != spec["revision"]:
        manifest_path.write_text(json.dumps({k: v for k, v in manifest.items()
                                             if k not in ("downloaded_at", "installed_sha256")}, indent=2) + "\n")
    dest.parent.mkdir(parents=True, exist_ok=True)
    out.rename(dest)  # never overwrites an existing revision
    shutil.rmtree(staging, ignore_errors=True)
    _point_current(spec["id"], short)
    size = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file()) / 1e9
    log(f"{spec['id']}@{short} installed ({size:.2f} GB) — smoke: {result}")


def _install_extras(spec: dict, out: Path, extras: list[dict]) -> list[dict]:
    """Pinned companion files (e.g. a tokenizer the model's config names by Hub id) copied into out/<into>."""
    from huggingface_hub import snapshot_download
    done = []
    for e in extras:
        log(f"{spec['id']}: fetching extra {e['repo']}@{e['revision'][:7]} into {e['into']}/")
        tmp = STORE / ".staging" / f"{spec['id']}.{e['into']}"
        shutil.rmtree(tmp, ignore_errors=True)
        src = Path(snapshot_download(e["repo"], revision=e["revision"], allow_patterns=e["allow"], local_dir=tmp))
        target = out / e["into"]
        target.mkdir(parents=True, exist_ok=True)
        hashes = {}
        for p in sorted(src.rglob("*")):
            if p.is_file() and ".cache" not in p.parts:
                shutil.copy2(p, target / p.name)
                hashes[p.name] = sha256(p)
        shutil.rmtree(tmp, ignore_errors=True)
        done.append({"into": e["into"], "repo": e["repo"], "revision": e["revision"], "licence": e["licence"],
                     "sha256": hashes})
    return done


def _record_extras(spec: dict, dest: Path, extras: list[dict]) -> None:
    for path in (dest / "MANIFEST.json", MANIFESTS / f"{spec['id']}.json"):
        m = json.loads(path.read_text())
        known = {e["into"]: e for e in m.get("extras", [])}
        known.update({e["into"]: e for e in extras})
        m["extras"] = list(known.values())
        if path.parent == dest:  # the install gained files
            m["installed_sha256"] = model_integrity.record(dest)
        path.write_text(json.dumps(m, indent=2) + ("\n" if path.parent == MANIFESTS else ""))


def _point_current(model_id: str, short: str) -> None:
    link = STORE / model_id / "current"
    if link.is_symlink() and os.readlink(link) == short:
        return
    if link.is_symlink():
        prev = STORE / model_id / "previous"
        if prev.is_symlink():
            prev.unlink()
        prev.symlink_to(os.readlink(link))
        link.unlink()
    link.symlink_to(short)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--gated", action="store_true")
    ap.add_argument("--record-hashes", action="store_true",
                    help="write installed_sha256 into the MANIFEST.json of installs made before it was recorded")
    args = ap.parse_args()
    specs = yaml.safe_load((ROOT / "ml" / "models.yaml").read_text())["models"]
    if args.record_hashes:
        for spec in specs:
            dest = STORE / spec["id"] / "current"
            if (args.ids and spec["id"] not in args.ids) or not (dest / "MANIFEST.json").exists():
                continue
            m = json.loads((dest / "MANIFEST.json").read_text())
            if m.get("installed_sha256"):
                continue
            m["installed_sha256"] = model_integrity.record(dest.resolve())
            (dest / "MANIFEST.json").write_text(json.dumps(m, indent=2))
            log(f"{spec['id']}: recorded SHA-256 of {len(m['installed_sha256'])} installed files")
        return
    chosen = [s for s in specs if (s["id"] in args.ids if args.ids else (args.gated or not s["gated"]))]
    failed = []
    for spec in chosen:
        try:
            install(spec)
        except Exception as exc:  # keep going; report at the end
            failed.append(spec["id"])
            log(f"{spec['id']}: FAILED {repr(exc)[:300]}")
    if failed:
        log(f"failed: {failed}")
        sys.exit(1)


if __name__ == "__main__":
    main()
