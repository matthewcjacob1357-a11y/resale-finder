import io, json, os, sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import brands, ranking, sources  # noqa: E402


def test_brand_detection():
    b, rest = brands.detect("Maison Margiela GAT paint splatter")
    assert b["name"] == "Maison Margiela" and rest == "gat paint splatter"
    b, rest = brands.detect("ysl wyatt boots")
    assert b["name"] == "Saint Laurent" and rest == "wyatt boots"
    assert brands.detect("black hoodie")[0] is None


def test_category():
    assert brands.category("gat paint splatter") == "footwear"
    assert brands.category("coat") == "outerwear"


def test_counterfeit_guard():
    assert sources.looks_counterfeit("Margiela GAT reps 1:1", "Maison Margiela")
    assert sources.looks_counterfeit("Prada bag replica", "Prada")
    # "Replica" is a real Maison Margiela sneaker line
    assert not sources.looks_counterfeit("Maison Margiela Replica GAT", "Maison Margiela")


def test_text_relevance_and_truncation():
    full = {"title": "Maison Margiela GAT paint splatter", "desc": "", "extra": ""}
    trunc = {"title": "Maison Martin Margiela Low-Sneakers EU 38 Cotton BLK black paint splat", "desc": "", "extra": ""}
    other = {"title": "Maison Margiela wool coat", "desc": "", "extra": ""}
    painted = {"title": "Maison Margiela painted tabi boots", "desc": "", "extra": ""}
    q = "gat paint splatter"
    assert ranking.text_relevance(q, full) == 1.0
    assert ranking.text_relevance(q, trunc) > ranking.text_relevance(q, painted)
    assert ranking.text_relevance(q, other) == 0


def test_shopify_parse_usd():
    html = ('Shopify.currency = {"active":"USD","rate":"1.0"}\n'
            'var meta = {"products":[{"id":1,"vendor":"Bottega Veneta","type":"Coats","handle":"bv-coat",'
            '"title":"Bottega Veneta Wool Coat","variants":[{"price":120000,"name":"Wool Coat"}]}]};\n'
            '<a href="/products/bv-coat"><img src="//vspconsignment.com/cdn/shop/files/x.jpg?v=1" alt="Bottega Veneta Wool Coat"></a>')
    out = sources.parse_shopify(html, "https://vspconsignment.com", "VSP Consignment", "vsp", "store_auth")
    assert len(out) == 1
    assert out[0]["price"] == 1200.0 and out[0]["url"].endswith("/products/bv-coat")
    assert "width=400" in out[0]["image"]


def test_robots_blocks_are_respected(monkeypatch):
    monkeypatch.setattr(sources, "_robot_ok", lambda url: False)
    with pytest.raises(sources.Blocked):
        sources.fetch("https://example.com/search?q=x", ttl=0)


def test_confidence_weights_match_over_platform():
    items = [
        {"id": "a", "platform": "X", "title": "Margiela GAT", "desc": "", "extra": "", "auth": "grailed", "thumb": ""},
        {"id": "b", "platform": "Y", "title": "Margiela coat", "desc": "", "extra": "", "auth": "store_auth", "thumb": ""},
    ]
    out, mode = ranking.score(items, "gat", budget_s=1)
    by = {i["id"]: i for i in out}
    assert by["a"]["confidence"] > by["b"]["confidence"]


def test_api_requires_query():
    import app
    c = app.app.test_client()
    assert c.get("/healthz").status_code == 200
    r = c.get("/api/search?q=")
    assert r.status_code == 400
    r = c.get("/api/search?q=black+hoodie")
    assert "designer brand" in r.get_json()["error"]
    assert c.post("/api/search/photo").status_code == 400
    assert len(c.get("/api/sources").get_json()) == 8


def test_agent_cues_dropped():
    assert sources.looks_counterfeit("Margiela GAT yupoo", "Maison Margiela")


def test_collapse_seller_duplicates():
    import app
    items = [{"id": str(i), "platform": "Poshmark", "seller": "a", "title": "Margiela GAT Low Paint Splatter",
              "price": p} for i, p in enumerate([850, 650, 800])]
    items.append({"id": "x", "platform": "Poshmark", "seller": "b", "title": "Margiela GAT Low Paint Splatter",
                  "price": 500})
    out = app._collapse_seller_duplicates(items)
    assert [(i["id"], i["price"], i["duplicates"]) for i in out] == [("1", 650, 3), ("x", 500, 1)]


def test_other_kind_filter():
    import app
    assert app._other_kind({"title": "Men T-shirt Size S MM6"}, "footwear")
    assert not app._other_kind({"title": "Maison Margiela Replica GAT"}, "footwear")
    assert not app._other_kind({"title": "Maison Margiela something"}, "footwear")
