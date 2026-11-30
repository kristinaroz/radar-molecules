"""Вся цепочка одной функцией:
срез -> события -> молекулы -> автозаполнение (ChEMBL/PubChem) -> ГРЛС -> ручные данные -> баллы."""
from __future__ import annotations

import time
from datetime import date

from . import enrich as enrich_mod
from . import grls as grls_mod
from .chem import describe
from .manual import as_dict
from .molecules import resolve
from .names import clean_name
from .scoring import score_molecule
from .snapshots import to_events

OLD_DRUG_YEARS = 15     # одобрен 15+ лет назад — патенты истекли, дженерики есть: не «новая молекула»


def manual_for(mol: dict, manual_all: dict[str, dict]) -> dict:
    """Ручные записи находятся по любому названию молекулы (МНН, код, торговое)."""
    names = set(mol["synonyms"]) | {mol["molecule"], mol["display"]}
    merged: dict = {}
    for key in sorted(manual_all):
        if clean_name(key) in names:
            merged.update(manual_all[key])
    return merged


def run(snap: dict, *, grls_index: dict | None = None, manual_df=None, orange=None,
        bonus: dict | None = None, penalty: dict | None = None,
        today: date | None = None, cache: dict | None = None) -> dict:
    t0 = time.perf_counter()
    events = to_events(snap)
    manual_all = as_dict(manual_df) if manual_df is not None else {}
    cache = enrich_mod.load_cache() if cache is None else cache

    inchikeys, links = {}, {}
    for name, rec in cache.items():
        if rec.get("status") == "ok":
            if rec.get("inchikey"):
                inchikeys[name] = rec["inchikey"]
            links[name] = rec.get("synonyms", [])
    for name, fields in manual_all.items():
        ik = fields.get("inchikey", {}).get("value") or (
            (describe(fields.get("smiles", {}).get("value")) or {}).get("inchikey"))
        if ik:
            inchikeys[clean_name(name)] = ik

    molecules = resolve(events, inchikeys=inchikeys, synonym_links=links)
    for m in molecules:
        auto = enrich_mod.for_molecule(m["synonyms"], cache) or {}
        mtype = auto.get("molecule_type")
        if mtype in enrich_mod.CELL_TYPES:
            m["is_cell"] = True
        elif mtype in enrich_mod.BIOLOGIC_TYPES:
            m["is_biologic"] = True
        elif mtype == "Small molecule":
            m["is_biologic"] = m["is_cell"] = False
        man = manual_for(m, manual_all)
        g = grls_mod.match(m["synonyms"], grls_index)
        m.update({"grls_note": g["grls_note"], "in_russia": g["in_russia"],
                  "analogs": g["analogs"], "manual": man, "auto": auto,
                  "inn_ru": (g.get("grls") or {}).get("inn_ru", ""),
                  "mechanism": man.get("mechanism", {}).get("value") or auto.get("mechanism", ""),
                  "molecule_type": mtype or ("клеточный" if m["is_cell"] else
                                             "биопрепарат" if m["is_biologic"] else "")})
        m.update(score_molecule(m, grls=g, manual=man, orange=orange, bonus=bonus,
                                penalty=penalty, today=today, auto=auto))
        first = auto.get("first_approval")
        year = (today or date.today()).year
        m["first_approval"] = first
        if m["descriptive"]:
            m["hidden_reason"] = "описательное название, а не конкретный продукт"
        elif first and int(first) <= year - OLD_DRUG_YEARS:
            m["hidden_reason"] = f"на рынке с {first} — не новая молекула"
        else:
            m["hidden_reason"] = ""
    molecules.sort(key=lambda m: (-m["score"], m["display"]))   # детерминированный порядок
    return {"events": events, "molecules": molecules,
            "seconds": round(time.perf_counter() - t0, 2)}
