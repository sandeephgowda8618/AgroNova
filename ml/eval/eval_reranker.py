"""Compare reranker candidates for MDL-03 (RC-014): ranking quality (Recall@1, MRR over the whole passage pool),
support discrimination (AUC, accuracy at the best threshold, scores at 0.5), with sigmoid-normalised scores."""
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import torch
from rerank_set import SUPPORT, TOPICS
from transformers import AutoModelForSequenceClassification, AutoTokenizer

CANDIDATES = {
    "bge-reranker-v2-m3": ("BAAI/bge-reranker-v2-m3", "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e", False),
    "gte-multilingual-reranker-base": ("Alibaba-NLP/gte-multilingual-reranker-base",
                                       "9ba3cad4568fc0c9299265c963d1eb11df23840d", True),
    "mmarco-mMiniLMv2-L12": ("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1", "1427fd652930e4ba29e8149678df786c240d8825", False),
}


def scorer(repo, rev, remote):
    tok = AutoTokenizer.from_pretrained(repo, revision=rev)
    model = AutoModelForSequenceClassification.from_pretrained(repo, revision=rev, trust_remote_code=remote,
                                                               dtype=torch.float32).eval()

    def score(pairs, batch=32):
        out = []
        with torch.no_grad():
            for i in range(0, len(pairs), batch):
                q, p = zip(*pairs[i:i + batch], strict=True)
                enc = tok(list(q), list(p), padding=True, truncation=True, max_length=512, return_tensors="pt")
                logits = model(**enc).logits.view(-1).float().numpy()
                out += [1 / (1 + math.exp(-x)) for x in logits]
        return np.array(out)
    n = sum(p.numel() for p in model.parameters())
    return score, n


def auc(scores, labels):
    pos, neg = scores[labels == 1], scores[labels == 0]
    return float(np.mean([(p > n) + 0.5 * (p == n) for p in pos for n in neg]))


def main(names):
    pool = [t[1] for t in TOPICS]
    pool += [t[2] for t in TOPICS if t[2] not in pool]
    for name in names:
        repo, rev, remote = CANDIDATES[name]
        score, n = scorer(repo, rev, remote)
        t0 = time.perf_counter()
        ranks = []
        for q, rel, _ in TOPICS:
            s = score([(q, p) for p in pool])
            order = np.argsort(-s)
            ranks.append(int(np.where(np.array(pool)[order] == rel)[0][0]) + 1)
        ranks = np.array(ranks)
        sup = score([(s, TOPICS[i][1]) for s, i, _ in SUPPORT])
        lab = np.array([y for _, _, y in SUPPORT])
        best = max(((((sup >= t) == lab).mean()), t) for t in np.unique(sup))
        print(f"{name}: params {n/1e6:.0f}M | Recall@1 {np.mean(ranks == 1):.3f} MRR {np.mean(1 / ranks):.3f} "
              f"(pool {len(pool)}) | support AUC {auc(sup, lab):.3f} acc@0.5 {((sup >= 0.5) == lab).mean():.3f} "
              f"best acc {best[0]:.3f} at {best[1]:.3f} | supported min {sup[lab == 1].min():.3f} "
              f"unsupported max {sup[lab == 0].max():.3f} | {time.perf_counter() - t0:.0f}s", flush=True)
        misses = [(TOPICS[i][0], int(r)) for i, r in enumerate(ranks) if r > 1]
        if misses:
            print("   misses:", misses)
        indic = json.load(open(Path(__file__).with_name("rerank_set_indic.json")))
        for lang, d in indic.items():
            same = d["passages"] + [n for n in d["negatives"] if n not in d["passages"]]
            r_same, r_cross = [], []
            for k, q in enumerate(d["queries"]):
                for pool_, rel, acc in ((same, d["passages"][k], r_same), (pool, TOPICS[k][1], r_cross)):
                    s_ = score([(q, p) for p in pool_])
                    acc.append(int(np.where(np.array(pool_)[np.argsort(-s_)] == rel)[0][0]) + 1)
            r_same, r_cross = np.array(r_same), np.array(r_cross)
            print(f"   {lang}: same-language R@1 {np.mean(r_same == 1):.3f} MRR {np.mean(1 / r_same):.3f} | "
                  f"{lang}-query vs English R@1 {np.mean(r_cross == 1):.3f} MRR {np.mean(1 / r_cross):.3f}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or list(CANDIDATES))
