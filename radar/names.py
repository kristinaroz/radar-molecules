"""Нормализация названий препаратов, сопоставление английских и русских МНН,
определение типа продукта по названию."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

SALT_WORDS = {
    "acetate", "hydrochloride", "hcl", "mesylate", "mesilate", "sodium", "potassium",
    "tosylate", "tosilate", "maleate", "fumarate", "citrate", "sulfate", "phosphate",
    "besylate", "tartrate", "succinate", "malate", "dihydrochloride", "monohydrate",
    "hydrate", "calcium", "bromide", "chloride", "ditosylate",
}
FORM_WORDS = {
    "tablet", "tablets", "capsule", "capsules", "injection", "infusion", "oral",
    "iv", "sc", "solution", "for", "and", "mg", "kg", "dose", "low", "high",
    "film-coated", "cream", "gel", "suspension", "drug", "biological",
}
COMPARATOR_WORDS = ("placebo", "standard of care", "best supportive care", "saline",
                    "physician's choice", "investigator's choice", "usual care", "vehicle",
                    "плацебо", "安慰剂", "プラセボ")
CELL_PATTERNS = re.compile(
    r"car[- ]?t\b|chimeric antigen receptor|car[- ]?nk|tcr[- ]?t|\btil\b|tumor[- ]infiltrating|"
    r"cell therapy|autologous|allogeneic|stem cell|mesenchymal|-cel\b|leucel|\bcel\b",
    re.IGNORECASE)
# -bart, -mig, -tug — новые основы МНН антител (с 2022 года), например армоцибарт
BIOLOGIC_SUFFIX = re.compile(r"(mab|cept|kin|ase|tide|vec|gene|bart|mig|tug)\b", re.IGNORECASE)

RU_TO_LAT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "iu",
    "я": "ia",
}


def clean_name(name: str) -> str:
    """'Abiraterone Acetate 250 mg tablets' -> 'abiraterone'; 'SHR-3680' -> 'shr3680'."""
    raw = re.sub(r"\(.*?\)", " ", str(name)).strip()
    if is_code_name(raw):                       # код разработки: 'SHR 3680' / 'SHR-3680'
        return re.sub(r"[\s\-]", "", raw).lower()
    low = raw.lower()
    low = re.sub(r"[\d.,]+\s*(mg|mcg|µg|g|ml|%)(?![a-z])", " ", low)
    low = re.sub(r"(?<![a-z0-9\-])\d+([.,]\d+)?(?![a-z0-9\-])", " ", low)  # отдельные числа
    words = re.findall(r"[a-zа-яё0-9\-]+", low)
    kept = [w for w in words if w not in SALT_WORDS and w not in FORM_WORDS]
    out = " ".join(kept).strip()
    return re.sub(r"[\s\-]", "", out) if is_code_name(out) else out


NOT_CODES = {"covid19", "cd19", "cd20", "cd22", "cd30", "cd33", "cd38", "cd47", "her2", "il17",
             "il23", "il6", "ca125", "pdl1", "b7h3"}


def is_code_name(name: str) -> bool:
    """Код разработки: 'SHR-3680', 'BAY 2433334', 'AZD5305', 'SHR-A1811', '9MW2821'."""
    s = str(name).strip()
    if re.sub(r"[\s\-]", "", s).lower() in NOT_CODES:
        return False
    return bool(re.fullmatch(r"\d{0,2}[A-Za-z]{1,6}[- ]?[A-Za-z]?\d{2,7}[A-Za-z]?", s))


def is_comparator(name: str) -> bool:
    low = str(name).lower()
    return any(w in low for w in COMPARATOR_WORDS)


def is_cell_product(name: str, intervention_type: str = "") -> bool:
    return bool(CELL_PATTERNS.search(name)) or intervention_type.upper() == "CELL"


def is_biologic(name: str, intervention_type: str = "") -> bool:
    if intervention_type.upper() in ("BIOLOGICAL", "BLA", "GENETIC"):
        return True
    return bool(BIOLOGIC_SUFFIX.search(clean_name(name)))


def _skeleton(latin: str) -> str:
    s = latin.lower()
    for a, b in (("ph", "f"), ("th", "t"), ("kh", "k"), ("ch", "k"), ("ts", "c"),
                 ("x", "ks"), ("qu", "kv"), ("y", "i"), ("w", "v"), ("zh", "j")):
        s = s.replace(a, b)
    s = s.replace("h", "g")
    s = s.replace("c", "k").replace("kk", "k")
    s = re.sub(r"[^a-z]", "", s)
    if s.endswith("e"):
        s = s[:-1]
    return s


def skeleton_en(name: str) -> str:
    return _skeleton(clean_name(name))


def skeleton_ru(name: str) -> str:
    latin = "".join(RU_TO_LAT.get(ch, ch) for ch in str(name).lower())
    return _skeleton(clean_name(latin))


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


# ------------------------------------------------------------------ схемы и комбинации
# Схемы химиотерапии из старых препаратов: не новые молекулы.
REGIMEN_ACRONYMS = {
    "sox", "xelox", "capox", "folfox", "folfox4", "folfox6", "mfolfox6", "folfiri",
    "folfirinox", "mfolfirinox", "flot", "ecf", "eox", "dcf", "chop", "r-chop", "rchop",
    "abvd", "beacopp", "gp", "gc", "tp", "tc", "ac", "ec", "fec", "xp", "sp", "cf", "pf",
    "ip", "ep", "tac", "tcbh", "tchp", "lv", "5-fu", "fu", "xeloda",
    "adt", "bsc", "soc", "rt", "imrt", "sbrt", "srs", "ct", "tki", "ici", "io", "hormone",
}
# Слова-описания схемы, а не названия препарата.
REGIMEN_WORDS = {
    "regimen", "regimens", "chemotherapy", "chemo", "radiotherapy", "radiation",
    "chemoradiotherapy", "chemoradiation", "surgery", "resection", "procedure", "neoadjuvant",
    "adjuvant", "sequential", "salvage", "induction", "consolidation", "maintenance",
    "arterial", "intra-arterial", "intraarterial", "hepatic", "intravenous", "intraperitoneal",
    "perfusion", "hipec", "tace", "hai", "best", "standard", "conventional", "treatment",
    "group", "arm", "high-dose", "low-dose", "by", "via", "then", "followed", "in", "of",
    "the", "a", "an", "for", "on", "per", "cycle", "cycles", "weekly", "daily", "every",
    "combination", "combined", "therapy", "therapies", "monotherapy", "regular", "routine",
    "experimental", "control", "investigational", "study", "single", "agent", "dosing",
    "escalation", "expansion", "part", "cohort", "phase",
}
# Если такие слова остались — это не конкретный продукт, а описание класса или смеси.
GENERIC_NOUNS = {
    "medicine", "granule", "granules", "decoction", "extract", "herbal", "formula", "drug",
    "drugs", "agents", "inhibitor", "inhibitors", "antibody", "antibodies", "supplement",
    "nutrition", "probiotic", "probiotics", "water", "vaccine", "vaccines", "cell", "cells",
    "traditional", "chinese", "acupuncture", "injection", "tablets", "capsules",
}
COMBO_SPLIT = re.compile(
    r"\s*\+\s*|\s+plus\s+|\s+combined\s+with\s+|\s+in\s+combination\s+with\s+|\s+and\s+|"
    r"\s+with\s+|\s+followed\s+by\s+|\s*;\s*|\s*,\s*", re.IGNORECASE)


def extract_products(raw: str) -> list[tuple[str, bool]]:
    """Название вмешательства -> [(продукт, описательное_ли)].

    'Oxaliplatin by arterial plus S-1'  -> [('oxaliplatin', False), ('s-1', False)]
    'HMPL-306 regimen'                  -> [('hmpl306', False)]
    'SOX neoadjuvant'                   -> []                      (схема из старых препаратов)
    'Salvage chemotherapy regimen'      -> []
    'CD19 CAR-T cell therapy'           -> [('cd19 car-t cell therapy', True)]
    """
    out: list[tuple[str, bool]] = []
    text = re.sub(r"\(.*?\)", " ", str(raw))
    text = re.sub(r"\b([A-Z]{1,6}) (\d{2,7})\b", r"\1\2", text)     # 'BAY 2433334' -> 'BAY2433334'
    if is_cell_product(text):
        name = re.sub(r"\s+", " ", text.lower()).strip(" .-")
        return [(name, True)] if name else []
    for part in COMBO_SPLIT.split(text):
        words = re.findall(r"[a-z0-9][a-z0-9\-]*", part.lower())
        codes = [w for w in words if is_code_name(w)]
        if codes:
            out += [(re.sub(r"[\s\-]", "", c), False) for c in codes]
            continue
        kept = [w for w in words if w not in REGIMEN_WORDS and w not in REGIMEN_ACRONYMS
                and w not in SALT_WORDS and w not in FORM_WORDS and not w.isdigit()
                and not re.fullmatch(r"[\d.,]+(mg|g|ml|mcg|kg|m2)?", w) and len(w) >= 2]
        if not kept or is_comparator(" ".join(kept)):
            continue
        descriptive = len(kept) >= 3 or any(w in GENERIC_NOUNS for w in kept)
        out.append((" ".join(kept), descriptive))
    seen, unique = set(), []
    for name, desc in out:
        if name not in seen:
            seen.add(name)
            unique.append((name, desc))
    return unique


def paren_synonyms(text: str) -> list[str]:
    """'HRX-1234 (glutinib)' -> ['glutinib']: название в скобках — синоним того же продукта.
    Схемы и описания в скобках ('(SOX)', '(oral)') синонимами не считаются."""
    out = []
    for inner in re.findall(r"\(([^()]{2,60})\)", str(text)):
        out += [name for name, descriptive in extract_products(inner) if not descriptive]
    return out
