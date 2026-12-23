"""LoRA fine-tune of Qwen3-1.7B (MDL-01) on the grounded set from tools/build_sft.py (RC-044).

An offline build step like the model conversions in tools/download_models.py: it produces weights, which are then
converted to GGUF and served by llm-runtime in Docker like the base model. Loss is on the answer tokens only; the
prompt is rendered with the production chat template and thinking disabled, exactly as llama-server renders it.

    .venv-train/bin/python tools/train_lora.py            # Apple GPU (MPS) when present, else CPU
"""
import argparse
import json
import math
import random
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "ml" / "models" / ".train" / "qwen3-1.7b-hf"
DATA = ROOT / "datasets" / "agri_llm_finetune" / "sft"
OUT = ROOT / "ml" / "models" / ".train"


def encode(tok, ex: dict, max_len: int) -> tuple[list[int], list[int]] | None:
    prompt = tok.apply_chat_template(ex["messages"][:2], tokenize=False, add_generation_prompt=True,
                                     enable_thinking=False)
    target = ex["messages"][2]["content"] + "<|im_end|>\n"
    p, t = tok(prompt, add_special_tokens=False)["input_ids"], tok(target, add_special_tokens=False)["input_ids"]
    if len(p) + len(t) > max_len:
        return None
    return p + t, [-100] * len(p) + t


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=float, default=1.0)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--accum", type=int, default=8)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--max-len", type=int, default=896)
    ap.add_argument("--limit", type=int, default=0, help="first N examples only (smoke runs)")
    ap.add_argument("--name", default="qwen3-1.7b-agronova-sft")
    args = ap.parse_args()
    torch.manual_seed(7)
    random.seed(7)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    dtype = torch.bfloat16 if device == "mps" else torch.float32
    tok = AutoTokenizer.from_pretrained(BASE)
    model = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=dtype).to(device)
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(r=args.rank, lora_alpha=2 * args.rank, lora_dropout=0.05, task_type="CAUSAL_LM",
                                             target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj",
                                                             "down_proj"]))
    model.print_trainable_parameters()
    rows = [json.loads(line) for line in (DATA / "train.jsonl").open(encoding="utf-8")]
    if args.limit:
        rows = rows[: args.limit]
    data = [e for e in (encode(tok, r, args.max_len) for r in rows) if e]
    steps = math.ceil(len(data) * args.epochs / args.accum)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr, weight_decay=0.0)
    warm = max(1, steps // 20)
    def lr_at(s: int) -> float:  # linear warm-up, cosine decay
        return min(1.0, (s + 1) / warm) * 0.5 * (1 + math.cos(math.pi * min(1.0, s / steps)))
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lr_at)
    print(f"device {device} examples {len(data)} optimiser steps {steps}", flush=True)
    model.train()
    order, step, seen, t0, run = [], 0, 0, time.time(), 0.0
    while step < steps:
        if not order:
            order = list(range(len(data)))
            random.shuffle(order)
        for _ in range(args.accum):
            if not order:
                break
            ids, labels = data[order.pop()]
            # pad to a multiple of 64: on MPS every new shape compiles and keeps its own kernels (memory grows)
            pad = -len(ids) % 64
            x = torch.tensor([ids + [tok.pad_token_id] * pad], device=device)
            y = torch.tensor([labels + [-100] * pad], device=device)
            m = torch.tensor([[1] * len(ids) + [0] * pad], device=device)
            loss = model(input_ids=x, attention_mask=m, labels=y).loss / args.accum
            loss.backward()
            run += loss.item()
            seen += 1
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        sched.step()
        opt.zero_grad(set_to_none=True)
        if device == "mps":  # variable-length examples fragment the MPS cache; the Docker VM shares this memory
            torch.mps.empty_cache()
        step += 1
        if step % 10 == 0 or step == steps:
            el = time.time() - t0
            print(f"step {step}/{steps} loss {run / 10:.4f} lr {sched.get_last_lr()[0]:.2e} "
                  f"{el / step:.1f}s/step eta {el / step * (steps - step) / 60:.0f} min", flush=True)
            run = 0.0
        if step % 100 == 0:
            model.save_pretrained(OUT / f"{args.name}-adapter")
    model.save_pretrained(OUT / f"{args.name}-adapter")
    merged = model.merge_and_unload()
    merged.save_pretrained(OUT / args.name, safe_serialization=True)
    tok.save_pretrained(OUT / args.name)
    info = {**vars(args), "examples": len(data), "steps": steps, "device": device, "base": "Qwen/Qwen3-1.7B",
            "base_revision": "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e", "minutes": round((time.time() - t0) / 60, 1)}
    (OUT / args.name / "TRAINING.json").write_text(json.dumps(info, indent=1))
    print("saved", OUT / args.name, flush=True)


if __name__ == "__main__":
    main()
