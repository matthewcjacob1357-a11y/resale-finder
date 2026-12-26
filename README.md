# Resale Finder: authentic designer pieces, secondhand

Search public resale listings of **authentic** designer clothing, shoes and accessories by text or photo.
Sort with a slider from **cheapest** to **most likely exact authentic match**, and filter by size, condition,
platform and max price. Each result shows the photo, title, price, platform, size, condition, match and
confidence scores, an authentication badge, and a link to the listing.

This site does not search for, rank or link to replicas or counterfeits. Listings whose text says rep, 1:1,
dupe, fake and similar are dropped. ("Replica" is kept only for Maison Margiela's own Replica sneaker line.)

## Sources
| Source | Status | How |
|-|-|-|
| Grailed | live | Designer and designer/category pages (robots-allowed). `/search` is robots-disallowed, so keywords are matched locally. |
| Poshmark | live | Brand pages with `?query=` (robots-allowed). `/search` is robots-disallowed. |
| 2nd STREET USA | live | Shopify store search (robots-allowed). Graded, authenticated used designer goods. |
| VSP Consignment | live | Shopify store search (robots-allowed). Authenticated luxury consignment; prices converted to USD. |
| eBay | pending | Official Browse API (free developer keys). Turns on when `EBAY_CLIENT_ID`/`EBAY_CLIENT_SECRET` are set. HTML search is robots-disallowed. |
| The RealReal | not searched | Bot protection returns a captcha (HTTP 403). Linked to its own search instead. |
| Vestiaire Collective | not searched | `/search` and `/api` are robots-disallowed; listings load client-side. Linked instead. |
| Depop | not searched | Returns HTTP 403 to automated requests. Linked instead. |

Politeness: robots.txt is checked for every page, requests identify themselves with a contact URL, there is one
request at a time per host with a gap, pages are cached for 30 minutes, and a host that fails to connect is
skipped for 10 minutes. No logins, proxies, captcha solving or fingerprint spoofing.

## Scoring
* **Match**: text search = 0.75 × keyword relevance + 0.25 × visual agreement (the listing photo compared by
  CLIP with the photos of the best keyword matches). Photo search = 0.8 × CLIP similarity to your photo +
  0.2 × keyword relevance, adjusted for garment type.
* **Confidence** ("most likely exact authentic match") = 0.8 × match + 0.2 × platform authentication
  (store-authenticated consignment and eBay Authenticity Guarantee score highest). It is a confidence signal,
  not an authentication.
* The slider blends each listing's price rank and confidence rank.
* **Photo search**: CLIP ViT-B/32 (int8 ONNX) embeds your photo. Zero-shot tagging against precomputed text
  vectors (`assets/clip_text.npz`) guesses brand, garment type and colour to build a text query. If the brand
  isn't confident, add it in the text box; without a brand, Grailed's category page plus the two stores are searched.

## Run
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt && ./build.sh
python -m pytest -q
gunicorn app:app --workers 1 --threads 3
```

## Deploy
Render free web service from `render.yaml` (512 MB). Only CLIP's vision encoder is loaded at runtime; the text
vectors are precomputed offline with `tools/build_text_embeddings.py`. No database is needed.
