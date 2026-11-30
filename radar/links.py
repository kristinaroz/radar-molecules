"""Готовые ссылки на поиск патентов, закупок и карточек — с подставленным названием молекулы.
Экономят время тем, кто собирает ручные данные."""
from __future__ import annotations

from urllib.parse import quote, quote_plus

from .names import is_code_name

_MULTI = [("sch", "ш"), ("ph", "ф"), ("th", "т"), ("ch", "х"), ("sh", "ш"), ("ck", "к"),
          ("qu", "кв"), ("ou", "у"), ("ae", "е")]
_ONE = {"a": "а", "b": "б", "d": "д", "f": "ф", "g": "г", "h": "г", "i": "и", "j": "дж",
        "k": "к", "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р", "s": "с",
        "t": "т", "u": "у", "v": "в", "w": "в", "x": "кс", "y": "и", "z": "з"}
VOWELS = set("aeiouy")


def inn_to_ru(name: str) -> str:
    """Приблизительная транслитерация английского МНН в русское по обычным правилам
    (zanubrutinib → занубрутиниб, tucidinostat → туцидиностат). Для поиска, не для документов."""
    s = name.lower().strip()
    if not s.isascii() or not s.replace("-", "").isalpha():
        return ""
    if s.endswith("e") and len(s) > 3 and s[-2] not in VOWELS:
        s = s[:-1]                                    # -ide, -ine, -ate, -one → -ид, -ин…
    out, i = [], 0
    while i < len(s):
        for lat, cyr in _MULTI:
            if s.startswith(lat, i):
                out.append(cyr)
                i += len(lat)
                break
        else:
            ch = s[i]
            nxt = s[i + 1] if i + 1 < len(s) else ""
            if ch == "c":
                out.append("ц" if nxt in ("e", "i", "y") else "к")
            elif ch == "e":
                out.append("э" if i == 0 else "е")
            elif ch == "l":
                out.append("ль" if nxt and nxt not in VOWELS and nxt != "l" else "л")
            elif ch == "-":
                out.append("-")
            else:
                out.append(_ONE.get(ch, ""))
            i += 1
    return "".join(out)


def search_links(m: dict) -> list[dict]:
    """Ссылки для досье: [{group, label, url}]. Русское название — из ГРЛС, иначе транслитерация."""
    en = m["display"]
    codes = [s for s in m.get("synonyms", []) if is_code_name(s)]
    inns = [s for s in m.get("synonyms", []) if not is_code_name(s) and " " not in s]
    en_inn = en if not is_code_name(en) else (inns[0] if inns else en)
    ru = m.get("inn_ru") or inn_to_ru(en_inn)
    ru_note = "" if m.get("inn_ru") else " (транслитерация — проверьте)"
    pat_q = " OR ".join(f'"{x}"' for x in [en_inn] + [c.upper() for c in codes[:2]])
    links = [
        {"group": "Патенты", "label": "Google Patents: Россия и ЕАЭС",
         "url": f"https://patents.google.com/?q={quote(pat_q)}&country=RU,EA"},
        {"group": "Патенты", "label": "Google Patents: все страны",
         "url": f"https://patents.google.com/?q={quote(pat_q)}"},
        {"group": "Патенты", "label": "Espacenet (ЕПВ)",
         "url": f"https://worldwide.espacenet.com/patent/search?q={quote_plus(en_inn)}"},
        {"group": "Патенты", "label": "ФИПС: поиск через Яндекс",
         "url": f"https://yandex.ru/search/?text={quote_plus(f'site:fips.ru {ru or en_inn}')}"},
    ]
    if ru:
        links += [
            {"group": "Рынок РФ", "label": f"ЕИС закупки: «{ru}»{ru_note}",
             "url": "https://zakupki.gov.ru/epz/order/extendedsearch/results.html?searchString="
                    + quote_plus(ru)},
            {"group": "Рынок РФ", "label": f"ГРЛС через Яндекс: «{ru}»",
             "url": f"https://yandex.ru/search/?text={quote_plus(f'site:grls.rosminzdrav.ru {ru}')}"},
        ]
    links += [
        {"group": "Исследования и молекула", "label": "ClinicalTrials.gov",
         "url": f"https://clinicaltrials.gov/search?intr={quote_plus(en_inn)}"},
        {"group": "Исследования и молекула", "label": "ChEMBL",
         "url": f"https://www.ebi.ac.uk/chembl/g/#search_results/all/query={quote(en_inn)}"},
        {"group": "Исследования и молекула", "label": "PubChem",
         "url": f"https://pubchem.ncbi.nlm.nih.gov/#query={quote(en_inn)}"},
    ]
    return links
