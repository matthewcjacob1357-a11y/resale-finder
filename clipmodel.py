"""CLIP ViT-B/32 image encoder (int8-quantized ONNX, MIT-licensed Xenova export of
openai/clip-vit-base-patch32). Only the vision encoder is loaded at runtime (~90 MB);
text embeddings for zero-shot photo tagging are precomputed offline into
assets/clip_text.npz by tools/build_text_embeddings.py, so the 64 MB text model
never has to be loaded on the 512 MB Render instance."""
import io, os, threading
import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
MODEL = os.environ.get("CLIP_MODEL", os.path.join(ROOT, "models", "vision_model_quantized.onnx"))
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)

_lock = threading.Lock()
_vis = None


def available():
    return os.environ.get("DISABLE_CLIP") != "1" and os.path.exists(MODEL)


def rss_mb():
    try:
        for line in open("/proc/self/status"):
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return None


def _load():
    global _vis
    if _vis is None:
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        so.enable_cpu_mem_arena = False
        _vis = ort.InferenceSession(MODEL, so, providers=["CPUExecutionProvider"])


def _prep(img):
    img = img.convert("RGB")
    w, h = img.size
    s = 224 / min(w, h)
    img = img.resize((max(224, round(w * s)), max(224, round(h * s))), Image.BICUBIC)
    w, h = img.size
    l, t = (w - 224) // 2, (h - 224) // 2
    img = img.crop((l, t, l + 224, t + 224))
    a = (np.asarray(img, dtype=np.float32) / 255.0 - MEAN) / STD
    return a.transpose(2, 0, 1)


def open_image(data):
    im = Image.open(io.BytesIO(data))
    im.draft("RGB", (448, 448))
    im.load()
    return im


def embed_images(imgs):
    """list of PIL images or bytes -> (n, 512) unit float32 vectors."""
    arr = []
    for im in imgs:
        if isinstance(im, (bytes, bytearray)):
            im = open_image(im)
        arr.append(_prep(im))
    with _lock:
        _load()
        out = _vis.run(None, {"pixel_values": np.stack(arr).astype(np.float32)})[0]
    return out / (np.linalg.norm(out, axis=-1, keepdims=True) + 1e-8)
