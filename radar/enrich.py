"""Автозаполнение из открытых баз: ChEMBL (тип молекулы, механизм, мишень, показания,
синонимы, структура) и PubChem (структура и физико-химические свойства).

Результаты кешируются в data/enrich_cache.json с датой запроса — повторный расчёт
работает без сети и даёт тот же результат. Молекула ищется только при точном
совпадении названия, чтобы не подтянуть чужую карточку.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests

from .names import clean_name

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CACHE = DATA_DIR / "enrich_cache.json"
CHEMBL = "https://www.ebi.ac.uk/chembl/api/data"
PUBCHEM = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name"
PUBCHEM_PROPS = ("MolecularFormula,MolecularWeight,XLogP,TPSA,HBondDonorCount,"
                 "HBondAcceptorCount,RotatableBondCount,AtomStereoCount,InChIKey")
BIOLOGIC_TYPES = {"Antibody", "Protein", "Enzyme", "Oligonucleotide", "Oligosaccharide"}
CELL_TYPES = {"Cell", "Gene"}


def load_cache() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    return {}


def save_cache(cache: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True),
                     encoding="utf-8")


def _get(url: str, params: dict | None = None, timeout: int = 20):
    r = requests.get(url, params=params, timeout=timeout)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


def chembl_lookup(name: str) -> dict | None:
    data = _get(f"{CHEMBL}/molecule/search.json", {"q": name, "limit": 10})
    target = clean_name(name)
    for m in (data or {}).get("molecules", []):
        names = {clean_name(m.get("pref_name") or "")}
        names |= {clean_name(s.get("molecule_synonym", "")) for s in m.get("molecule_synonyms") or []}
        if target not in names:
            continue
        cid = m["molecule_chembl_id"]
        struct = m.get("molecule_structures") or {}
        props = m.get("molecule_properties") or {}
        mech = _get(f"{CHEMBL}/mechanism.json", {"molecule_chembl_id": cid, "limit": 20}) or {}
        ind = _get(f"{CHEMBL}/drug_indication.json", {"molecule_chembl_id": cid, "limit": 50}) or {}
        mechanisms = [x for x in mech.get("mechanisms", []) if x.get("mechanism_of_action")]
        indications = sorted({(x.get("efo_term") or x.get("mesh_heading") or "")
                              for x in ind.get("drug_indications", [])} - {""})
        return {
            "chembl_id": cid, "pref_name": m.get("pref_name"),
            "molecule_type": m.get("molecule_type"), "max_phase": m.get("max_phase"),
            "first_approval": m.get("first_approval"),
            "smiles": struct.get("canonical_smiles"), "inchikey": struct.get("standard_inchi_key"),
            "synonyms": sorted({s.get("molecule_synonym", "") for s in
                                m.get("molecule_synonyms") or []} - {""})[:30],
            "mechanism": "; ".join(sorted({x["mechanism_of_action"] for x in mechanisms})),
            "action_type": "; ".join(sorted({x.get("action_type") or "" for x in mechanisms} - {""})),
            "indications": indications[:30],
            "chembl_props": {k: props.get(k) for k in ("full_mwt", "alogp", "hba", "hbd", "psa",
                                                        "rtb", "num_ro5_violations",
                                                        "aromatic_rings", "full_molformula")},
            "url": f"https://www.ebi.ac.uk/chembl/compound_report_card/{cid}/",
        }
    return None


def pubchem_lookup(name: str) -> dict | None:
    data = _get(f"{PUBCHEM}/{quote(name)}/property/{PUBCHEM_PROPS}/JSON")
    if not data:
        return None
    props = data["PropertyTable"]["Properties"][0]
    smiles = None
    for prop in ("SMILES", "IsomericSMILES", "CanonicalSMILES"):   # названия менялись
        try:
            r = requests.get(f"{PUBCHEM}/{quote(name)}/property/{prop}/TXT", timeout=20)
            if r.ok and r.text.strip():
                smiles = r.text.strip().splitlines()[0]
                break
        except requests.RequestException:
            continue
    return {"cid": props.get("CID"), "pubchem_props": props, "smiles": smiles,
            "inchikey": props.get("InChIKey"),
            "url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{props.get('CID')}"}


def lookup(name: str) -> dict:
    rec = {"query": name, "fetched_at": datetime.now().isoformat(timespec="seconds"),
           "status": "не найдено", "sources": []}
    try:
        ch = chembl_lookup(name)
        if ch:
            rec.update(ch); rec["sources"].append("ChEMBL"); rec["status"] = "ok"
    except requests.RequestException as e:
        rec["chembl_error"] = str(e)[:200]
    if not rec.get("smiles") or "pubchem_props" not in rec:
        try:
            pc = pubchem_lookup(name)
            if pc:
                rec["pubchem_props"] = pc["pubchem_props"]
                rec["pubchem_url"] = pc["url"]
                rec["smiles"] = rec.get("smiles") or pc["smiles"]
                rec["inchikey"] = rec.get("inchikey") or pc["inchikey"]
                rec["sources"].append("PubChem"); rec["status"] = "ok"
        except requests.RequestException as e:
            rec["pubchem_error"] = str(e)[:200]
    if rec["status"] != "ok" and ("chembl_error" in rec or "pubchem_error" in rec):
        rec["status"] = "недоступен"
    return rec


def enrich(names: list[str], cache: dict | None = None, max_new: int = 30,
           pause: float = 0.3, refresh_failed: bool = False) -> tuple[dict, int]:
    """Дозапрашивает названия, которых нет в кеше. Возвращает (кеш, число новых запросов)."""
    cache = load_cache() if cache is None else cache
    asked = 0
    for name in names:
        key = clean_name(name)
        if not key:
            continue
        old = cache.get(key)
        if old and (old["status"] == "ok" or not refresh_failed and old["status"] == "не найдено"):
            continue
        if asked >= max_new:
            break
        print(f"  ChEMBL/PubChem: {key} ({asked + 1})", flush=True)
        cache[key] = lookup(key)
        asked += 1
        time.sleep(pause)            # бережём открытые сервисы
    save_cache(cache)
    return cache, asked


def for_molecule(synonyms: list[str], cache: dict) -> dict | None:
    """Лучшая найденная карточка среди всех названий молекулы."""
    hits = [cache[s] for s in synonyms if s in cache and cache[s].get("status") == "ok"]
    if not hits:
        return None
    return sorted(hits, key=lambda h: (-len(h["sources"]), h["query"]))[0]


def formula_elements(formula: str | None) -> list[str]:
    return sorted(set(re.findall(r"[A-Z][a-z]?", formula or "")))
