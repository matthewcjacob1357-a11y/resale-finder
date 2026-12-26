"""Offline (dev box only): embed the zero-shot photo-tagging prompts with CLIP's text
encoder and save prompt-averaged, L2-normalised vectors to assets/clip_text.npz (float16).

    python tools/build_text_embeddings.py --model models/text_model_quantized.onnx
"""
import argparse, os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brands  # noqa: E402

TYPES = {
    "sneakers": "sneakers", "boots": "boots", "loafers": "loafers", "sandals": "sandals", "heels": "high heels",
    "coat": "coat", "leather jacket": "leather jacket", "jacket": "jacket", "puffer jacket": "puffer jacket",
    "blazer": "blazer", "suit": "suit", "shirt": "button-up shirt", "t-shirt": "t-shirt", "sweater": "sweater",
    "hoodie": "hoodie", "cardigan": "cardigan", "jeans": "jeans", "trousers": "trousers", "shorts": "shorts",
    "dress": "dress", "skirt": "skirt", "handbag": "handbag", "tote bag": "tote bag", "backpack": "backpack",
    "wallet": "wallet", "belt": "belt", "scarf": "scarf", "hat": "hat", "sunglasses": "sunglasses",
    "ring": "ring", "necklace": "necklace", "watch": "wristwatch",
}
COLORS = ["black", "white", "grey", "navy", "blue", "light blue", "brown", "tan", "beige", "cream", "green",
          "olive", "red", "burgundy", "pink", "purple", "yellow", "orange", "silver", "gold", "multicolor"]
TEMPLATES = ["a photo of {}", "a product photo of {}", "{} on a white background", "a secondhand listing photo of {}"]


def prompts():
    out = []
    for name in brands.all_brand_names():
        out.append(("brand", name, [t.format(f"a {name} designer fashion item") for t in TEMPLATES]))
    out.append(("brand", "", [t.format("a plain unbranded clothing item") for t in TEMPLATES]))
    for label, phrase in TYPES.items():
        out.append(("type", label, [t.format(f"a pair of {phrase}" if label in ("sneakers", "boots", "loafers",
                    "sandals", "heels", "jeans", "trousers", "shorts", "sunglasses") else f"a {phrase}")
                    for t in TEMPLATES]))
    for c in COLORS:
        out.append(("color", c, [t.format(f"a {c} fashion item") for t in TEMPLATES]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="models/text_model_quantized.onnx")
    ap.add_argument("--tokenizer", default="models/tokenizer.json")
    ap.add_argument("--out", default="assets/clip_text.npz")
    a = ap.parse_args()
    import onnxruntime as ort
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(a.tokenizer)
    sess = ort.InferenceSession(a.model, providers=["CPUExecutionProvider"])

    def emb(text):
        ids = tok.encode(text).ids[:77]
        v = sess.run(None, {"input_ids": np.array([ids], dtype=np.int64)})[0][0]
        return v / np.linalg.norm(v)

    groups, labels, vecs = [], [], []
    for g, label, ps in prompts():
        v = np.mean([emb(p) for p in ps], 0)
        groups.append(g); labels.append(label); vecs.append(v / np.linalg.norm(v))
    np.savez_compressed(a.out, groups=np.array(groups), labels=np.array(labels),
                        vecs=np.array(vecs, dtype=np.float16))
    print(a.out, len(labels), "labels")


if __name__ == "__main__":
    main()
