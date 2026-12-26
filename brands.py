"""Designer brand detection. Curated list (with aliases and per-site slugs) plus a
fallback match against Grailed's public designer sitemap for multi-word names."""
import os, re, unicodedata

ROOT = os.path.dirname(os.path.abspath(__file__))

# name, aliases, grailed slug, poshmark slug (None = derive)
CURATED = [
    ("Maison Margiela", ["margiela", "maison martin margiela", "mmm", "martin margiela"], "maison-margiela", "Maison_Margiela"),
    ("MM6 Maison Margiela", ["mm6"], "mm6", "MM6_Maison_Margiela"),
    ("Bottega Veneta", ["bottega"], "bottega-veneta", "Bottega_Veneta"),
    ("Rick Owens", ["rick", "drkshdw", "rick owens drkshdw"], "rick-owens", "Rick_Owens"),
    ("Comme des Garcons", ["cdg", "comme des garçons", "comme"], "comme-des-garcons", "Comme_des_Garcons"),
    ("Yohji Yamamoto", ["yohji", "y-3", "y3"], "yohji-yamamoto", "Yohji_Yamamoto"),
    ("Issey Miyake", ["issey", "homme plisse", "pleats please"], "issey-miyake", "Issey_Miyake"),
    ("Junya Watanabe", ["junya"], "junya-watanabe", "Junya_Watanabe"),
    ("Raf Simons", ["raf"], "raf-simons", "Raf_Simons"),
    ("Helmut Lang", ["helmut"], "helmut-lang", "Helmut_Lang"),
    ("Jil Sander", [], "jil-sander", "Jil_Sander"),
    ("The Row", [], "the-row", "The_Row"),
    ("Lemaire", ["christophe lemaire"], "lemaire", "Lemaire"),
    ("Our Legacy", [], "our-legacy", "Our_Legacy"),
    ("Acne Studios", ["acne"], "acne-studios", "Acne_Studios"),
    ("Prada", [], "prada", "Prada"),
    ("Miu Miu", [], "miu-miu", "Miu_Miu"),
    ("Gucci", [], "gucci", "Gucci"),
    ("Saint Laurent", ["ysl", "yves saint laurent", "saint laurent paris", "slp"], "saint-laurent-paris", "Saint_Laurent"),
    ("Celine", ["céline"], "celine", "Celine"),
    ("Loewe", [], "loewe", "Loewe"),
    ("Dior", ["dior homme", "christian dior"], "dior", "Dior"),
    ("Louis Vuitton", ["lv", "vuitton"], "louis-vuitton", "Louis_Vuitton"),
    ("Hermes", ["hermès"], "hermes", "Hermes"),
    ("Chanel", [], "chanel", "CHANEL"),
    ("Balenciaga", [], "balenciaga", "Balenciaga"),
    ("Givenchy", [], "givenchy", "Givenchy"),
    ("Valentino", [], "valentino", "Valentino"),
    ("Fendi", [], "fendi", "Fendi"),
    ("Burberry", [], "burberry", "Burberry"),
    ("Thom Browne", [], "thom-browne", "Thom_Browne"),
    ("Tom Ford", [], "tom-ford", "Tom_Ford"),
    ("Loro Piana", [], "loro-piana", "Loro_Piana"),
    ("Brunello Cucinelli", ["cucinelli"], "brunello-cucinelli", "Brunello_Cucinelli"),
    ("Zegna", ["ermenegildo zegna"], "ermenegildo-zegna", "Ermenegildo_Zegna"),
    ("Dries Van Noten", ["dries", "dvn"], "dries-van-noten", "Dries_Van_Noten"),
    ("Ann Demeulemeester", ["ann d"], "ann-demeulemeester", "Ann_Demeulemeester"),
    ("Guidi", [], "guidi", "Guidi"),
    ("Visvim", [], "visvim", "Visvim"),
    ("Kapital", [], "kapital", "Kapital"),
    ("Undercover", [], "undercover", "Undercover"),
    ("Sacai", [], "sacai", "Sacai"),
    ("Auralee", [], "auralee", "Auralee"),
    ("Margaret Howell", [], "margaret-howell", "Margaret_Howell"),
    ("A.P.C.", ["apc", "a.p.c"], "a-p-c", "A.P.C."),
    ("Stone Island", [], "stone-island", "Stone_Island"),
    ("C.P. Company", ["cp company"], "c-p-company", "C.P._Company"),
    ("Arc'teryx", ["arcteryx", "arc'teryx veilance", "veilance"], "arcteryx", "Arc'teryx"),
    ("Moncler", [], "moncler", "Moncler"),
    ("Chrome Hearts", [], "chrome-hearts", "Chrome_Hearts"),
    ("Vetements", [], "vetements", "Vetements"),
    ("Jacquemus", [], "jacquemus", "Jacquemus"),
    ("Khaite", [], "khaite", "Khaite"),
    ("Toteme", ["totême"], "toteme", "Toteme"),
    ("Alaia", ["alaïa"], "alaia", "Alaia"),
    ("Craig Green", [], "craig-green", "Craig_Green"),
    ("Kiko Kostadinov", [], "kiko-kostadinov", "Kiko_Kostadinov"),
    ("Wales Bonner", [], "wales-bonner", "Wales_Bonner"),
    ("Bode", [], "bode", "Bode"),
    ("Needles", [], "needles", "Needles"),
    ("Boris Bidjan Saberi", ["bbs"], "boris-bidjan-saberi", "Boris_Bidjan_Saberi"),
    ("Carol Christian Poell", ["ccp"], "carol-christian-poell", "Carol_Christian_Poell"),
    ("Number (N)ine", ["number nine", "number (n)ine"], "number-n-ine", "Number_(N)ine"),
    ("Enfants Riches Deprimes", ["erd"], "enfants-riches-deprimes", "Enfants_Riches_Deprimes"),
    ("Martine Rose", [], "martine-rose", "Martine_Rose"),
    ("Salomon", [], "salomon", "Salomon"),
    ("Common Projects", [], "common-projects", "Common_Projects"),
    ("Alden", [], "alden", "Alden"),
    ("Paraboot", [], "paraboot", "Paraboot"),
    ("JW Anderson", ["j.w. anderson", "jw anderson"], "jw-anderson", "JW_Anderson"),
    ("Hender Scheme", [], "hender-scheme", "Hender_Scheme"),
    ("Simone Rocha", [], "simone-rocha", "Simone_Rocha"),
    ("Phoebe Philo", [], "phoebe-philo", "Phoebe_Philo"),
    ("Max Mara", ["maxmara"], "max-mara", "Max_Mara"),
    ("Isabel Marant", [], "isabel-marant", "Isabel_Marant"),
    ("Marni", [], "marni", "Marni"),
    ("Ami Paris", ["ami"], "ami", "AMI_Paris"),
    ("Amiri", [], "amiri", "AMIRI"),
    ("Off-White", ["off white"], "off-white", "Off-White"),
    ("Kenzo", [], "kenzo", "Kenzo"),
    ("Moschino", [], "moschino", "Moschino"),
    ("Versace", [], "versace", "Versace"),
    ("Dolce & Gabbana", ["dolce gabbana", "d&g", "dolce and gabbana"], "dolce-gabbana", "Dolce_&_Gabbana"),
    ("Cartier", [], "cartier", "Cartier"),
    ("Goyard", [], "goyard", "Goyard"),
]

CATEGORIES = {  # keyword -> grailed menswear category path
    "footwear": ["sneaker", "sneakers", "gat", "gats", "trainer", "trainers", "boots", "boot", "tabi", "loafer",
                 "loafers", "shoes", "shoe", "derby", "sandals", "slides", "runners"],
    "outerwear": ["coat", "jacket", "parka", "bomber", "blazer", "puffer", "trench", "overcoat", "leather jacket"],
    "tops": ["shirt", "tee", "t-shirt", "sweater", "knit", "hoodie", "cardigan", "sweatshirt", "polo"],
    "bottoms": ["pants", "trousers", "jeans", "denim", "shorts", "cargo"],
    "accessories": ["bag", "wallet", "belt", "scarf", "hat", "cap", "ring", "necklace", "sunglasses", "tote",
                    "backpack", "jewelry", "bracelet", "card holder", "cardholder"],
}


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " & ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9&().' -]", " ", s)).strip()


def _posh(name):
    return re.sub(r"\s+", "_", name.strip())


_GRAILED = set()
try:
    with open(os.path.join(ROOT, "data", "grailed_designers.txt")) as f:
        _GRAILED = {l.strip() for l in f if l.strip()}
except OSError:
    pass

_ALIASES = []  # (alias normalized, entry)
for name, aliases, gslug, pslug in CURATED:
    entry = {"name": name, "grailed": gslug, "poshmark": pslug or _posh(name)}
    for a in [name] + aliases:
        _ALIASES.append((norm(a), entry))
_ALIASES.sort(key=lambda x: -len(x[0]))


def detect(query):
    """Return (brand entry or None, remaining query text)."""
    q = " " + norm(query) + " "
    for alias, entry in _ALIASES:
        if len(alias) < 3 and alias not in ("lv",):
            continue
        a = " " + alias + " "
        if a in q:
            rest = q.replace(a, " ", 1)
            return entry, re.sub(r"\s+", " ", rest).strip()
    # fallback: longest 3- or 2-word n-gram that is a Grailed designer slug
    words = norm(query).split()
    for n in (3, 2):
        for i in range(len(words) - n + 1):
            slug = "-".join(re.sub(r"[^a-z0-9]", "", w) for w in words[i:i + n])
            if slug in _GRAILED:
                name = " ".join(w.capitalize() for w in words[i:i + n])
                rest = " ".join(words[:i] + words[i + n:])
                return {"name": name, "grailed": slug, "poshmark": _posh(name)}, rest
    return None, norm(query)


def category(text):
    t = " " + norm(text) + " "
    for cat, kws in CATEGORIES.items():
        for k in kws:
            if " " + k + " " in t:
                return cat
    return None


def all_brand_names():
    return [c[0] for c in CURATED]
