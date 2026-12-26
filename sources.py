"""Listing sources. Only public pages that robots.txt allows (or official APIs),
one request per host every few seconds, results cached. Sites that block
automated access are not fetched; we link to their own search instead."""
import base64, gzip, html as htmlmod, json, os, re, threading, time, urllib.parse, urllib.request, urllib.robotparser
import urllib.error

UA = "ResaleFinder/0.1 (+https://github.com/matthewcjacob1357-a11y/resale-finder; authentic resale search)"
TTL = int(os.environ.get("CACHE_MIN", "30")) * 60
MIN_GAP = float(os.environ.get("HOST_GAP_SEC", "2"))

_cache, _cache_lock = {}, threading.Lock()
_host_last, _host_locks = {}, {}
_robots = {}
_meta_lock = threading.Lock()
_down = {}  # host -> time of last connection failure; skip it for DOWN_COOLDOWN seconds
DOWN_COOLDOWN = 600


class Blocked(Exception):
    pass


def _robot_ok(url):
    p = urllib.parse.urlsplit(url)
    base = f"{p.scheme}://{p.netloc}"
    with _meta_lock:
        rp = _robots.get(base)
    if rp is None or time.time() - rp[1] > 86400:
        r = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(base + "/robots.txt", headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                r.parse(raw.decode("utf-8", "ignore").splitlines())
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                r.disallow_all = True
            else:
                r.allow_all = True
        except Exception:
            r.allow_all = True
        rp = (r, time.time())
        with _meta_lock:
            _robots[base] = rp
    return rp[0].can_fetch(UA, url)


def fetch(url, headers=None, data=None, check_robots=True, ttl=TTL, timeout=25):
    key = (url, data)
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    host = urllib.parse.urlsplit(url).netloc
    if time.time() - _down.get(host, 0) < DOWN_COOLDOWN:
        raise Blocked("unreachable recently")
    if check_robots and not _robot_ok(url):
        raise Blocked("robots.txt disallows " + urllib.parse.urlsplit(url).path)
    with _meta_lock:
        lock = _host_locks.setdefault(host, threading.Lock())
    with lock:  # polite: one request at a time per host, spaced out
        wait = MIN_GAP - (time.time() - _host_last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.8", "Accept-Encoding": "gzip"}
        h.update(headers or {})
        req = urllib.request.Request(url, headers=h, data=data)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read(8_000_000)
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    body = gzip.decompress(body)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise Blocked(f"HTTP {e.code}")
            raise
        except (urllib.error.URLError, TimeoutError, OSError):
            _down[host] = time.time()
            raise
        finally:
            _host_last[host] = time.time()
    with _cache_lock:
        if len(_cache) > 400:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
                _cache.pop(k, None)
        _cache[key] = (time.time(), body)
    return body


# ---------- counterfeit guard ----------
_REP_WORDS = re.compile(r"(\brep\b|\breps\b|1:1|\bua\b|unauthori[sz]ed|\bdupe\b|\binspired\b|\bmirror\b|"
                        r"not authentic|\bfake\b|\bbootleg\b|\blookalike\b|\bcopy\b|\bbatch\b|"
                        # replica-agent / marketplace cues (list adapted from Deal Sniper's Authenticity Engine)
                        r"yupoo|weidian|taobao|\b1688\b|pandabuy|cssbuy|kakobuy|superbuy|sugargoo|cnfans|"
                        r"\bqc\b|qc pics|\bw2c\b|factory direct|wholesale|dropship)", re.I)


def looks_counterfeit(text, brand_name=""):
    if _REP_WORDS.search(text or ""):
        return True
    # "Replica" is a real Maison Margiela line; elsewhere it means counterfeit.
    if re.search(r"\breplica\b", text or "", re.I) and "margiela" not in (brand_name or "").lower() \
            and "margiela" not in (text or "").lower():
        return True
    return False


# ---------- Grailed (designer pages; /search is disallowed so we don't use it) ----------
_G_COND = {"is_new": "New", "is_gently_used": "Gently used", "is_used": "Used", "is_worn": "Worn",
           "is_not_specified": "Not specified"}


def grailed(brand, cat=None):
    if brand is None:  # photo search without a confident brand: category page
        paths = [f"/categories/{cat or 'footwear'}"]
    else:
        paths = [f"/designers/{brand['grailed']}"]
        if cat:
            paths.insert(0, f"/designers/{brand['grailed']}/{cat}")
    out, seen = [], set()
    for path in paths:
        html = fetch("https://www.grailed.com" + path).decode("utf-8", "ignore")
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
        if not m:
            continue
        d = json.loads(m.group(1))
        ir = d.get("props", {}).get("pageProps", {}).get("serverState", {}).get("initialResults", {})
        for r in ir.values():
            for h in (r.get("results") or [{}])[0].get("hits", []):
                if h.get("sold") or h.get("deleted") or h.get("id") in seen:
                    continue
                seen.add(h.get("id"))
                img = (h.get("cover_photo") or {}).get("url") or ""
                user = h.get("user") or {}
                ship = ((h.get("shipping") or {}).get("us") or {})
                out.append({
                    "platform": "Grailed",
                    "id": f"grailed-{h['id']}",
                    "title": h.get("title") or "",
                    "brand": h.get("designer_names") or (brand["name"] if brand else ""),
                    "desc": h.get("DZ_ASE_style_context") or "",
                    "extra": " ".join(h.get("DZ_ASE_search_synonyms") or []),
                    "price": float(h.get("price") or h.get("price_i") or 0),
                    "shipping": float(ship.get("amount") or 0) if ship.get("enabled") else None,
                    "currency": "USD",
                    "size": h.get("size") or "",
                    "condition": _G_COND.get(h.get("condition"), "Not specified"),
                    "image": img,
                    "thumb": img + ("?w=256" if img else ""),
                    "url": f"https://www.grailed.com/listings/{h['id']}",
                    "auth": "grailed_trusted" if user.get("trusted_seller") else "grailed",
                    "seller": user.get("username") or "",
                })
    return out


# ---------- Poshmark (brand pages with a keyword; /search is disallowed) ----------
_P_COND = {"nwt": "New with tags", "nwot": "New", "uln": "Like new", "ug": "Gently used", "ue": "Used",
           "uf": "Used (fair)", "ret": "New (boutique)"}


def poshmark(brand, rest):
    url = "https://poshmark.com/brand/" + urllib.parse.quote(brand["poshmark"], safe="_.()'&-")
    if rest:
        url += "?" + urllib.parse.urlencode({"query": rest})
    html = fetch(url, timeout=12).decode("utf-8", "ignore")
    i = html.find("window.__INITIAL_STATE__")
    if i < 0:
        return []
    s = html[i:]
    s = s[s.index("{"):]
    d, _ = json.JSONDecoder().raw_decode(s)
    data = ((d.get("$_brand") or {}).get("gridData") or {}).get("data") or []
    out = []
    for x in data:
        if (x.get("inventory") or {}).get("status") not in (None, "available"):
            continue
        price = float(((x.get("price_amount") or {}).get("val")) or 0)
        img = x.get("picture_url") or ""
        out.append({
            "platform": "Poshmark",
            "id": f"poshmark-{x.get('id')}",
            "title": x.get("title") or "",
            "brand": x.get("brand") or brand["name"],
            "desc": (x.get("description") or "")[:400],
            "extra": "",
            "price": price,
            "shipping": None,
            "currency": (x.get("price_amount") or {}).get("currency_code") or "USD",
            "size": x.get("size") or "",
            "condition": _P_COND.get(x.get("condition"), "Not specified"),
            "image": img,
            "thumb": img.replace("/m_", "/s_") if img else "",
            "url": f"https://poshmark.com/listing/{x.get('id')}",
            "auth": "posh_authenticate" if price >= 500 else "poshmark",
            "seller": x.get("creator_username") or "",
        })
    return out


# ---------- eBay (official Browse API; needs free developer keys) ----------
_ebay_tok = {"t": None, "exp": 0}


def ebay_enabled():
    return bool(os.environ.get("EBAY_CLIENT_ID") and os.environ.get("EBAY_CLIENT_SECRET"))


def _ebay_token():
    if _ebay_tok["t"] and time.time() < _ebay_tok["exp"] - 60:
        return _ebay_tok["t"]
    cred = base64.b64encode(f"{os.environ['EBAY_CLIENT_ID']}:{os.environ['EBAY_CLIENT_SECRET']}".encode()).decode()
    body = urllib.parse.urlencode({"grant_type": "client_credentials",
                                   "scope": "https://api.ebay.com/oauth/api_scope"}).encode()
    req = urllib.request.Request("https://api.ebay.com/identity/v1/oauth2/token", data=body, headers={
        "Authorization": "Basic " + cred, "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=20) as r:
        j = json.load(r)
    _ebay_tok.update(t=j["access_token"], exp=time.time() + int(j.get("expires_in", 7200)))
    return _ebay_tok["t"]


def ebay(query):
    if not ebay_enabled():
        return []
    url = "https://api.ebay.com/buy/browse/v1/item_summary/search?" + urllib.parse.urlencode(
        {"q": query, "limit": "60", "category_ids": "11450,281,169291",
         "filter": "buyingOptions:{FIXED_PRICE|BEST_OFFER|AUCTION}"})
    body = fetch(url, headers={"Authorization": "Bearer " + _ebay_token(),
                               "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"}, check_robots=False)
    out = []
    for it in json.loads(body).get("itemSummaries", []):
        progs = it.get("qualifiedPrograms") or []
        img = (it.get("image") or {}).get("imageUrl") or ""
        ship = (it.get("shippingOptions") or [{}])[0].get("shippingCost", {}).get("value")
        out.append({
            "platform": "eBay",
            "id": "ebay-" + it.get("itemId", ""),
            "title": it.get("title") or "",
            "brand": "",
            "desc": "", "extra": "",
            "price": float((it.get("price") or {}).get("value") or 0),
            "shipping": float(ship) if ship is not None else None,
            "currency": (it.get("price") or {}).get("currency") or "USD",
            "size": "",
            "condition": it.get("condition") or "Not specified",
            "image": img,
            "thumb": img.replace("s-l1600", "s-l225") if img else "",
            "url": it.get("itemWebUrl") or "",
            "auth": "ebay_ag" if "AUTHENTICITY_GUARANTEE" in progs else "ebay",
            "seller": (it.get("seller") or {}).get("username") or "",
        })
    return out


# ---------- Shopify storefront search: 2nd STREET USA and VSP Consignment ----------
# Public /search?q=&type=product pages (robots-allowed). Each page carries
# `var meta = {"products": [...]}`; the photo is the first product <img> after its link.
# Parsing adapted from Deal Sniper (github.com/matthewcjacob1357-a11y/deal-sniper).
_SHOP_IMG = re.compile(r'<img[^>]+?src="([^"\s]+)"[^>]*?alt="([^"]*)"|<img[^>]+?alt="([^"]*)"[^>]*?src="([^"\s]+)"', re.S)
_fx = {"CAD": (0.70, 0.0)}


def cad_usd():
    rate, ts = _fx["CAD"]
    if time.time() - ts > 86400:
        try:
            req = urllib.request.Request("https://api.frankfurter.dev/v1/latest?from=CAD&to=USD",
                                         headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=10) as r:
                rate = float(json.load(r)["rates"]["USD"])
            _fx["CAD"] = (rate, time.time())
        except Exception:
            _fx["CAD"] = (rate, time.time() - 82800)  # retry in ~1 h
    return rate


def _shop_img(html, handle, words):
    i = html.find("/products/" + handle)
    if i < 0:
        return ""
    m = _SHOP_IMG.search(html, i, i + 6000)
    if not m:
        return ""
    src = htmlmod.unescape(m.group(1) or m.group(4))
    alt = htmlmod.unescape(m.group(2) or m.group(3) or "").lower()
    if "/cdn/shop/" not in src or not any(w in alt for w in words if len(w) > 2):
        return ""
    src = "https:" + src if src.startswith("//") else src
    p = urllib.parse.urlsplit(src.split("#")[0])
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query) if k not in ("crop", "height", "width")]
    return urllib.parse.urlunsplit(p._replace(query=urllib.parse.urlencode(q + [("width", "400")])))


def fx_usd(cur):
    try:
        req = urllib.request.Request(f"https://api.frankfurter.dev/v1/latest?from={cur}&to=USD",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=10) as r:
            return float(json.load(r)["rates"]["USD"])
    except Exception:
        return 1.0


def parse_shopify(html, base, platform, prefix, auth):
    m = re.search(r"var meta = (\{.*?\});\s*\n", html)
    if not m:
        return []
    try:
        prods = json.loads(m.group(1)).get("products") or []
    except ValueError:
        return []
    cur = (re.search(r'Shopify\.currency\s*=\s*\{"active":"(\w+)"', html) or [None, "USD"])[1]
    # BSD (Bahamian dollar) is pegged 1:1 to USD.
    rate = 1.0 if cur in ("USD", "BSD") else cad_usd() if cur == "CAD" else fx_usd(cur)
    out = []
    for p in prods:
        v = (p.get("variants") or [{}])[0]
        if not p.get("handle") or not v.get("price") or v.get("available") is False:
            continue
        name = (p.get("title") or v.get("name") or "").strip()
        vendor = (p.get("vendor") or "").strip()
        title = name if name.lower().startswith(vendor.lower()) else f"{vendor} {name}".strip()
        words = re.findall(r"[a-z0-9]+", f"{vendor} {name}".lower())
        img = _shop_img(html, p["handle"], words)
        out.append({
            "platform": platform, "id": f"{prefix}-{p.get('id')}", "title": title, "brand": vendor,
            "desc": "", "extra": p.get("type") or "",
            "price": round(v["price"] / 100 * rate, 2),
            "price_native": None if cur in ("USD", "BSD") else f"{cur} {v['price'] / 100:,.0f}",
            "shipping": None, "currency": "USD", "size": "", "condition": "Used",
            "image": img, "thumb": img, "url": f"{base}/products/{p['handle']}",
            "auth": auth, "seller": platform,
        })
    return out


def _brand_ok(items, brand):
    from brands import norm
    keys = {norm(brand["name"])}
    if "margiela" in norm(brand["name"]):
        keys |= {"margiela"}
    return [it for it in items if any(k in norm(it["title"] + " " + it.get("brand", "")) for k in keys)]


def secondstreet(brand, query):
    url = "https://ec.2ndstreetusa.com/search?" + urllib.parse.urlencode({"q": query, "type": "product"})
    out = parse_shopify(fetch(url).decode("utf-8", "ignore"), "https://ec.2ndstreetusa.com",
                        "2nd Street USA", "2nd", "store_auth")
    for it in out:
        parts = [x.strip() for x in it["title"].split("/")]
        if len(parts) >= 3:
            sz = parts[2]
            it["size"] = sz if len(sz) <= 12 and re.search(r"\d|^(XXS|XS|S|M|L|XL|XXL|XXXL|F|FREE)$", sz, re.I) else ""
            it["title"] = " ".join(x for x in parts if x)
        it["condition"] = "Used (graded)"
    return _brand_ok(out, brand) if brand else out


def vsp(brand, query):
    # currency=USD asks Shopify for USD prices whatever country the server is in.
    url = "https://vspconsignment.com/search?" + urllib.parse.urlencode(
        {"q": query, "type": "product", "currency": "USD"})
    out = parse_shopify(fetch(url).decode("utf-8", "ignore"), "https://vspconsignment.com",
                        "VSP Consignment", "vsp", "store_auth")
    return _brand_ok(out, brand) if brand else out


# ---------- sources we don't fetch: link to their own search ----------
def outbound_links(q):
    e = urllib.parse.quote_plus(q)
    return [
        {"platform": "The RealReal", "url": f"https://www.therealreal.com/products?keywords={e}",
         "why": "Bot protection blocks automated access, so it isn't searched here."},
        {"platform": "Vestiaire Collective", "url": f"https://www.vestiairecollective.com/search/?q={e}",
         "why": "Listings load from an API its robots.txt disallows."},
        {"platform": "Depop", "url": f"https://www.depop.com/search/?q={e}",
         "why": "Returns 403 to automated requests."},
        {"platform": "eBay", "url": f"https://www.ebay.com/sch/i.html?_nkw={e}",
         "why": "Searched through the official API once keys are added." if not ebay_enabled() else
         "Also searched through the official Browse API."},
        {"platform": "Grailed", "url": f"https://www.grailed.com/shop?query={e}",
         "why": "Full keyword search on Grailed itself."},
    ]


# How much each platform's own checks count toward authenticity confidence (0-1).
AUTH = {
    "ebay_ag": (0.92, "Authenticity Guarantee", "eBay sends this item to an independent authenticator before delivery."),
    "posh_authenticate": (0.85, "Posh Authenticate", "Poshmark authenticates luxury items $500+ before they ship."),
    "grailed_trusted": (0.7, "Grailed · trusted seller", "Grailed moderates listings and offers purchase protection; seller has the Trusted badge."),
    "grailed": (0.6, "Grailed protection", "Grailed moderates listings and offers purchase protection."),
    "poshmark": (0.45, "Buyer protection", "Under $500, Poshmark doesn't authenticate; covered by its return policy for counterfeits."),
    "ebay": (0.4, "Money Back Guarantee", "Not in eBay's Authenticity Guarantee program."),
    "store_auth": (0.9, "Authenticated by store", "Sold by a consignment store that authenticates and grades its own stock."),
}
