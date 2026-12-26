"""Scoring.

match       how closely a listing is the piece you asked for:
            text search  -> 0.75 * keyword relevance + 0.25 * visual agreement
                            (listing photo vs. the photos of the best keyword matches)
            photo search -> 0.80 * CLIP similarity to your photo + 0.20 * keyword relevance
confidence  "most likely exact authentic match": 0.8 * match + 0.2 * platform authentication
            (stores that authenticate their own stock score highest, then platforms with an
            authentication programme; this is a confidence signal, not an authentication).
"""
import concurrent.futures as cf, re, threading, time, urllib.request
from collections import OrderedDict
import numpy as np

import clipmodel
import sources
from brands import norm, CURATED

SYN = {"gat": ["german army trainer", "gats", "replica"], "gats": ["gat", "german army trainer", "replica"],
       "tabi": ["split toe", "split-toe"], "tee": ["t-shirt", "t shirt"], "t-shirt": ["tee"],
       "sneakers": ["sneaker", "trainer", "trainers"], "sneaker": ["sneakers", "trainer"],
       "splatter": ["paint"], "paint": ["splatter"],
       "jacket": ["blazer", "bomber"], "trousers": ["pants"], "pants": ["trousers"], "bag": ["tote", "handbag"]}
STOP = {"the", "a", "an", "and", "of", "with", "in", "for", "by", "size", "mens", "men", "womens", "women"}

_emb_cache = OrderedDict()
_emb_lock = threading.Lock()
_tags = None


def text_relevance(query_rest, item):
    toks = [t for t in norm(query_rest).split() if t not in STOP and len(t) > 1]
    if not toks:
        return 0.5
    title = " " + norm(item["title"]) + " "
    hay = " " + norm(" ".join([item["title"], item.get("desc", ""), item.get("extra", "")])) + " "
    score = 0.0
    for t in toks:
        alts = [t] + SYN.get(t, [])
        if any(re.search(r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z0-9])", title) for a in alts):
            score += 1.0
        elif any(a in hay for a in alts):
            score += 0.6
        elif any(len(w) >= 5 and len(a) > len(w) and a.startswith(w) for a in alts
                 for w in re.findall(r"[a-z0-9]+", title)):
            score += 0.9  # truncated titles, e.g. "paint splat"
    return score / len(toks)


def _get_img(url):
    req = urllib.request.Request(url, headers={"User-Agent": sources.UA})
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.read(3_000_000)


def _interleave(items):
    """Round-robin across platforms so no source is left without visual scores."""
    groups = OrderedDict()
    for it in items:
        groups.setdefault(it["platform"], []).append(it)
    out = []
    while any(groups.values()):
        for g in groups.values():
            if g:
                out.append(g.pop(0))
    return out


def image_embeddings(items, budget_s=18.0, max_n=110):
    """Embed listing thumbnails (cached by URL) within a time budget."""
    t0 = time.time()
    todo, have = [], {}
    for it in _interleave(items)[:max_n]:
        u = it.get("thumb") or it.get("image")
        if not u:
            continue
        with _emb_lock:
            e = _emb_cache.get(u)
        if e is not None:
            have[it["id"]] = e
        else:
            todo.append((it["id"], u))
    if todo:
        ex = cf.ThreadPoolExecutor(8)
        futs = {ex.submit(_get_img, u): (i, u) for i, u in todo}
        imgs = []
        try:
            for f in cf.as_completed(futs, timeout=max(1.0, min(9.0, budget_s / 2))):
                try:
                    imgs.append((futs[f], f.result()))
                except Exception:
                    pass
        except cf.TimeoutError:
            pass
        ex.shutdown(wait=False, cancel_futures=True)
        for k in range(0, len(imgs), 8):
            if time.time() - t0 > budget_s:
                break
            for (iid, u), b in imgs[k:k + 8]:
                try:
                    e = clipmodel.embed_images([b])[0]
                except Exception:
                    continue
                have[iid] = e
                with _emb_lock:
                    _emb_cache[u] = e
                    while len(_emb_cache) > 2500:
                        _emb_cache.popitem(last=False)
    return have


def _scale(x, lo, hi):
    return float(np.clip((x - lo) / (hi - lo), 0, 1))


TYPE_WORDS = {
    "sneakers": ["sneaker", "trainer", "gat", "runner", "low-top", "high-top", "dunk", "shoe"],
    "boots": ["boot"], "loafers": ["loafer", "mule", "slipper"], "sandals": ["sandal", "slide", "flip"],
    "heels": ["heel", "pump", "mule"],
    "coat": ["coat", "parka", "trench", "overcoat"], "leather jacket": ["leather jacket", "jacket"],
    "jacket": ["jacket", "bomber", "blouson"], "puffer jacket": ["puffer", "down", "jacket"],
    "blazer": ["blazer", "jacket"], "suit": ["suit"], "shirt": ["shirt"], "t-shirt": ["tee", "t-shirt", "t shirt"],
    "sweater": ["sweater", "knit", "jumper", "pullover"], "hoodie": ["hoodie", "sweatshirt"],
    "cardigan": ["cardigan"], "jeans": ["jean", "denim"], "trousers": ["trouser", "pant", "slack"],
    "shorts": ["short"], "dress": ["dress", "gown"], "skirt": ["skirt"],
    "handbag": ["bag", "handbag", "purse", "clutch"], "tote bag": ["tote", "bag"], "backpack": ["backpack", "bag"],
    "wallet": ["wallet", "card holder", "cardholder", "purse"], "belt": ["belt"], "scarf": ["scarf", "stole"],
    "hat": ["hat", "cap", "beanie"], "sunglasses": ["sunglasses", "glasses"], "ring": ["ring"],
    "necklace": ["necklace", "pendant", "chain"], "watch": ["watch"],
}


def type_factor(photo_type, item):
    words = TYPE_WORDS.get(photo_type)
    if not words:
        return 1.0
    t = " " + norm(item["title"] + " " + item.get("extra", "")) + " "
    if any(w in t for w in words):
        return 1.0
    # A different, recognisable garment type in the title: penalise.
    for other, ow in TYPE_WORDS.items():
        if other != photo_type and any(" " + w in t for w in ow):
            return 0.7
    return 0.9


def score(items, query_rest, photo_emb=None, budget_s=18.0, photo_type=None):
    for it in items:
        it["text_score"] = round(text_relevance(query_rest, it), 3)
    items.sort(key=lambda it: -it["text_score"])
    vis, mode = {}, None
    if clipmodel.available() and items:
        try:
            embs = image_embeddings(items, budget_s=budget_s)
            if embs and photo_emb is not None:
                mode = "photo"
                for iid, e in embs.items():
                    vis[iid] = _scale(float(e @ photo_emb), 0.55, 0.92)
            elif embs:
                # Reference = average photo of the listings whose titles best match the words.
                anchors = [embs[it["id"]] for it in items[:12]
                           if it["id"] in embs and it["text_score"] >= 0.99][:6]
                if len(anchors) >= 2:
                    mode = "anchor"
                    ref = np.mean(anchors, 0)
                    ref /= np.linalg.norm(ref) + 1e-8
                    for iid, e in embs.items():
                        vis[iid] = _scale(float(e @ ref), 0.55, 0.95)
        except Exception as ex:  # model problems never break search
            print("visual scoring failed:", ex, flush=True)
    for it in items:
        v = vis.get(it["id"])
        it["visual_score"] = None if v is None else round(v, 3)
        t = it["text_score"]
        if mode == "photo":
            m = 0.8 * v + 0.2 * t if v is not None else 0.5 * t
        elif mode == "anchor":
            m = 0.75 * t + 0.25 * v if v is not None else 0.75 * t + 0.1
        else:
            m = t
        if mode == "photo" and photo_type:
            m *= type_factor(photo_type, it)
        a, label, why = sources.AUTH.get(it["auth"], (0.4, "", ""))
        it["match"] = round(float(m), 3)
        it["auth_score"] = a
        it["auth_label"] = label
        it["auth_why"] = why
        it["confidence"] = round(0.8 * float(m) + 0.2 * a, 3)
    return items, mode


# ---------- photo -> text query (zero-shot CLIP with precomputed text vectors) ----------
def _load_tags():
    global _tags
    if _tags is None:
        import os
        z = np.load(os.path.join(os.path.dirname(__file__), "assets", "clip_text.npz"))
        _tags = (z["groups"].astype(str), z["labels"].astype(str), z["vecs"].astype(np.float32))
    return _tags


def describe_photo(emb):
    groups, labels, vecs = _load_tags()

    def top(group, k=3):
        idx = np.where(groups == group)[0]
        logits = 100 * (vecs[idx] @ emb)
        p = np.exp(logits - logits.max())
        p /= p.sum()
        order = np.argsort(-p)[:k]
        return [(labels[idx[i]], round(float(p[i]), 3)) for i in order]

    b, t, c = top("brand"), top("type"), top("color")
    brand = b[0][0] if b[0][1] >= 0.35 else ""
    parts = [brand, c[0][0] if c[0][1] >= 0.3 else "", t[0][0]]
    return {"brand": b, "type": t, "color": c, "query": " ".join(p for p in parts if p).strip()}
