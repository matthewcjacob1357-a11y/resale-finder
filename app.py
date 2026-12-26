#!/usr/bin/env python3
"""Authentic designer resale finder.

Searches public resale listings of authentic designer pieces (Grailed, Poshmark,
2nd STREET USA, VSP Consignment; eBay via the official Browse API once free keys
are added) by text or photo, and ranks them by price or by match + authentication
confidence. Sources that block automated access are linked, never worked around.
"""
import base64, ctypes, ctypes.util, gc, io, json, os, re, threading, time, urllib.parse
import concurrent.futures as cf

from flask import Flask, jsonify, request, send_from_directory, Response

import brands, clipmodel, ranking, sources

ROOT = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=os.path.join(ROOT, "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024

# glibc: keep freed memory from piling up in per-thread arenas (512 MB instance).
try:
    _libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
    _libc.mallopt(-8, 2)
except Exception:
    _libc = None


def trim():
    gc.collect()
    try:
        if _libc:
            _libc.malloc_trim(0)
    except Exception:
        pass


_search_gate = threading.BoundedSemaphore(2)
_rate, _rate_lock = {}, threading.Lock()
RATE_PER_MIN = int(os.environ.get("RATE_PER_MIN", "20"))


def _client_ok():
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0].strip()
    now = time.time()
    with _rate_lock:
        hits = [t for t in _rate.get(ip, []) if now - t < 60]
        if len(hits) >= RATE_PER_MIN:
            _rate[ip] = hits
            return False
        hits.append(now)
        _rate[ip] = hits
        if len(_rate) > 5000:
            _rate.clear()
    return True


GRAILED_CAT = {"footwear": "footwear", "outerwear": "outerwear", "tops": "tops", "bottoms": "bottoms",
               "accessories": "accessories"}
TYPE_CAT = {"sneakers": "footwear", "boots": "footwear", "loafers": "footwear", "sandals": "footwear",
            "heels": "footwear", "coat": "outerwear", "leather jacket": "outerwear", "jacket": "outerwear",
            "puffer jacket": "outerwear", "blazer": "outerwear", "suit": "tailoring", "shirt": "tops",
            "t-shirt": "tops", "sweater": "tops", "hoodie": "tops", "cardigan": "tops", "jeans": "bottoms",
            "trousers": "bottoms", "shorts": "bottoms", "dress": "dresses", "skirt": "bottoms",
            "handbag": "accessories", "tote bag": "accessories", "backpack": "accessories", "wallet": "accessories",
            "belt": "accessories", "scarf": "accessories", "hat": "accessories", "sunglasses": "accessories"}


SOURCE_INFO = [
    ("grailed", "Grailed", "live", "Designer and designer/category pages (robots-allowed). Grailed's /search is robots-disallowed, so keywords are matched locally."),
    ("poshmark", "Poshmark", "live", "Brand pages with ?query= (robots-allowed). /search is robots-disallowed."),
    ("secondstreet", "2nd Street USA", "live", "Shopify store search (robots-allowed). Graded, authenticated used designer from the Japanese chain's US stores."),
    ("vsp", "VSP Consignment", "live", "Shopify store search (robots-allowed). Authenticated luxury consignment (Canada); prices converted to USD."),
    ("ebay", "eBay", "pending", "Official Browse API (free developer keys, 5,000 calls/day). eBay's HTML search is robots-disallowed."),
    ("therealreal", "The RealReal", "blocked", "Bot protection returns a captcha (HTTP 403) to automated requests."),
    ("vestiaire", "Vestiaire Collective", "blocked", "/search and /api are robots-disallowed; brand pages load listings client-side."),
    ("depop", "Depop", "blocked", "Returns HTTP 403 to automated requests."),
]


def _run_sources(brand, rest, query, cat):
    jobs = {}
    full = (brand["name"] + " " + rest).strip() if brand else query
    with cf.ThreadPoolExecutor(4) as ex:
        if brand is None:
            jobs["Grailed"] = ex.submit(sources.grailed, None, GRAILED_CAT.get(cat or "", "footwear"))
            jobs["2nd Street USA"] = ex.submit(sources.secondstreet, None, query)
            jobs["VSP Consignment"] = ex.submit(sources.vsp, None, query)
        if brand:
            jobs["Grailed"] = ex.submit(sources.grailed, brand, cat)
            jobs["Poshmark"] = ex.submit(sources.poshmark, brand, rest)
            jobs["2nd Street USA"] = ex.submit(sources.secondstreet, brand, full)
            jobs["VSP Consignment"] = ex.submit(sources.vsp, brand, full)
        if sources.ebay_enabled():
            jobs["eBay"] = ex.submit(sources.ebay, full)
        items, status = [], {}
        for name, f in jobs.items():
            try:
                r = f.result(timeout=45)
                items += r
                status[name] = {"ok": True, "count": len(r)}
            except sources.Blocked as e:
                status[name] = {"ok": False, "count": 0, "note": f"unavailable ({e})"}
            except Exception as e:
                status[name] = {"ok": False, "count": 0, "note": f"unavailable ({type(e).__name__})"}
    if not sources.ebay_enabled():
        status["eBay"] = {"ok": False, "count": 0, "note": "waiting on free eBay API keys"}
    return items, status


def sources_is_designer(it):
    b = brands.norm(it.get("brand") or "")
    if not b:
        return False
    known = {brands.norm(n) for n in brands.all_brand_names()}
    return b in known or any(b in k or k in b for k in known if len(k) > 3) or b.replace(" ", "-") in brands._GRAILED


def _collapse_seller_duplicates(items):
    """One seller posting the same title many times (often different sizes) shows once, at its lowest price."""
    best, order = {}, []
    for it in items:
        seller = (it.get("seller") or "").lower()
        key = (it["platform"], seller, brands.norm(it["title"])) if seller else (it["id"],)
        if key not in best:
            best[key] = dict(it, duplicates=1)
            order.append(key)
        else:
            b = best[key]
            n = b["duplicates"] + 1
            if it["price"] < b["price"]:
                best[key] = dict(it, duplicates=n)
            else:
                b["duplicates"] = n
    return [best[k] for k in order]


KIND_WORDS = {
    "footwear": ["sneaker", "trainer", "gat", "boot", "loafer", "shoe", "sandal", "slide", "mule", "derby", "heel",
                 "pump", "tabi", "runner"],
    "outerwear": ["coat", "jacket", "parka", "bomber", "blazer", "puffer", "trench", "overcoat", "vest"],
    "tops": ["shirt", "tee", "t-shirt", "sweater", "knit", "hoodie", "cardigan", "sweatshirt", "polo", "top",
             "blouse", "turtleneck"],
    "bottoms": ["pant", "trouser", "jean", "denim", "short", "cargo", "skirt"],
    "accessories": ["bag", "wallet", "belt", "scarf", "hat", "cap", "ring", "necklace", "sunglasses", "tote",
                    "backpack", "bracelet", "card holder", "cardholder", "pouch", "keychain"],
}


def _other_kind(it, want):
    t = " " + brands.norm(it["title"]) + " "
    if any(w in t for w in KIND_WORDS.get(want, [])):
        return False
    return any(w in t for k, ws in KIND_WORDS.items() if k != want for w in ws)


def _dedupe_filter(items, brand):
    out, seen = [], set()
    bname = brand["name"] if brand else ""
    bkey = brands.norm(bname).split()[-1] if bname else ""
    for it in items:
        if it["id"] in seen or not it.get("url") or it.get("price", 0) <= 0:
            continue
        seen.add(it["id"])
        text = " ".join([it["title"], it.get("desc", "")])
        if sources.looks_counterfeit(text, bname):
            continue
        if it["platform"] == "Grailed" and not brand and not sources_is_designer(it):
            continue
        if it["platform"] == "Poshmark" and bkey and bkey not in brands.norm(it["title"] + " " + it.get("brand", "")):
            continue
        out.append(it)
    return out


def do_search(query, photo_bytes=None, hint=""):
    t0 = time.time()
    photo_emb, photo_info = None, None
    if photo_bytes is not None:
        if not clipmodel.available():
            return {"error": "Photo search is unavailable: the image model isn't loaded."}, 503
        try:
            photo_emb = clipmodel.embed_images([photo_bytes])[0]
        except Exception:
            return {"error": "Couldn't read that image. Try a JPG, PNG or WebP photo."}, 400
        photo_info = ranking.describe_photo(photo_emb)
        if not query:
            query = (hint or photo_info["query"]).strip()
    query = (query or "").strip()[:120]
    if not query:
        return {"error": "Type a piece or upload a photo."}, 400
    brand, rest = brands.detect(query)
    if brand is None and photo_info and not hint:
        # Try the photo's best brand guess if the words don't name one.
        guess = photo_info["brand"][0]
        if guess[0] and guess[1] >= 0.25:
            brand, _ = brands.detect(guess[0])
            rest = query
    if brand is None and photo_emb is None:
        return {"error": "Include a designer brand in the search, e.g. \"Maison Margiela GAT\". "
                         "Grailed and Poshmark are read through their brand pages.",
                "query": query, "photo": photo_info}, 200
    cat = brands.category(rest or query)
    if brand is None and photo_info:
        cat = TYPE_CAT.get(photo_info["type"][0][0], cat)
    items, status = _run_sources(brand, rest, query, cat)
    items = _dedupe_filter(items, brand)
    want = brands.category(rest) if rest else None
    if want:
        # Drop pieces of a clearly different kind (a t-shirt in a sneaker search).
        items = [it for it in items if not _other_kind(it, want)]
    if rest and photo_emb is None:
        # Keyword searches: drop listings that match none of the words (other pieces by the brand).
        items = [it for it in items if ranking.text_relevance(rest, it) > 0]
    items = _collapse_seller_duplicates(items)
    ptype = photo_info["type"][0][0] if photo_info and photo_info["type"][0][1] >= 0.4 else None
    items, mode = ranking.score(items, rest, photo_emb=photo_emb, photo_type=ptype)
    keep = ("id", "platform", "title", "price", "price_native", "shipping", "size", "condition", "image", "thumb",
            "url", "match", "visual_score", "text_score", "confidence", "auth_label", "auth_why", "auth_score",
            "seller", "duplicates")
    res = [{k: it.get(k) for k in keep if it.get(k) is not None} for it in items]
    res.sort(key=lambda r: -r["confidence"])
    trim()
    return {
        "query": query, "brand": brand["name"] if brand else None, "keywords": rest, "visual_mode": mode,
        "photo": photo_info, "count": len(res), "results": res[:120], "sources": status,
        "links": sources.outbound_links(query), "elapsed": round(time.time() - t0, 2),
        "sizes": sorted({r.get("size", "") for r in res if r.get("size")}),
        "conditions": sorted({r.get("condition", "") for r in res if r.get("condition")}),
    }, 200


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/healthz")
def healthz():
    return jsonify(ok=True, clip=clipmodel.available(), rss_mb=clipmodel.rss_mb(), ebay=sources.ebay_enabled())


@app.get("/api/sources")
def api_sources():
    info = []
    for key, name, st, why in SOURCE_INFO:
        if key == "ebay" and sources.ebay_enabled():
            st, why = "live", "Official Browse API."
        info.append({"key": key, "name": name, "status": st, "why": why})
    return jsonify(info)


@app.get("/api/brands")
def api_brands():
    return jsonify(brands.all_brand_names())


@app.get("/api/search")
def api_search():
    if not _client_ok():
        return jsonify(error="Too many searches, wait a minute."), 429
    with _search_gate:
        body, code = do_search(request.args.get("q", ""))
    return jsonify(body), code


@app.post("/api/search/photo")
def api_photo():
    if not _client_ok():
        return jsonify(error="Too many searches, wait a minute."), 429
    data = None
    f = request.files.get("photo")
    if f:
        data = f.read()
    elif request.is_json and (request.json or {}).get("photo"):
        raw = request.json["photo"]
        raw = raw.split(",", 1)[1] if "," in raw else raw
        try:
            data = base64.b64decode(raw)
        except Exception:
            data = None
    if not data:
        return jsonify(error="No photo received."), 400
    q = (request.form.get("q") or (request.json or {}).get("q") if request.is_json else request.form.get("q")) or ""
    with _search_gate:
        body, code = do_search(q.strip(), photo_bytes=data, hint=q.strip())
    return jsonify(body), code


@app.errorhandler(413)
def too_big(e):
    return jsonify(error="That photo is too large (max 12 MB)."), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8790")), threaded=True)
