"""Пояснения «Откуда данные» и «Как строится рейтинг» не должны расходиться с расчётом."""
from datetime import date

from radar import evidence, faq
from radar.scoring import score_molecule


def test_rubric_covers_all_p_items():
    assert set(evidence.P_RUBRIC) == {iid for iid, _, _ in evidence.P_ITEMS}
    for iid in evidence.P_RUBRIC:
        assert evidence.rubric_text(iid)


def test_ctgov_fields_used_in_code():
    src = open("radar/sources/ctgov.py", encoding="utf-8").read() + \
        open("radar/izvarino.py", encoding="utf-8").read()
    for f, _, _ in faq.CTGOV_FIELDS:
        key = f.split(",")[0].split(":")[0].split(".")[-1].strip()
        assert key in src or key in ("hasResults",), key


def _hmpl306():
    man = {"rf_alternatives": {"value": "0", "kind": "наблюдение"},
           "developer_company": {"value": "HUTCHMED", "kind": "наблюдение"},
           "developer_city": {"value": "Shanghai", "kind": "наблюдение"},
           "developer_country": {"value": "Китай", "kind": "наблюдение"}}
    mol = {"display": "ranosidenib", "molecule": "hmpl306", "synonyms": ["hmpl306", "ranosidenib"],
           "approved_in": [], "max_phase": 3, "randomized": True, "max_enrollment": 320,
           "has_results": False, "is_biologic": False, "is_cell": False,
           "conditions": ["Acute Myeloid Leukemia"],
           "negatives": [("stopped", "NCT04764474", "")], "academic_only": False,
           "sponsors": ["Hutchmed"], "industry_sponsors": ["Hutchmed"], "sponsor_sites": [],
           "countries": ["China"], "trials": [], "registries": ["ClinicalTrials.gov"]}
    auto = {"pubchem_props": {"MolecularWeight": "453.3", "MolecularFormula": "C15H16F9N5O",
                              "XLogP": 3.1, "TPSA": 80, "HBondDonorCount": 2,
                              "HBondAcceptorCount": 14, "RotatableBondCount": 4,
                              "AtomStereoCount": 3}}
    return score_molecule(mol, grls={"in_russia": False, "analogs": 0, "grls_note": ""},
                          manual=man, today=date(2026, 12, 1), auto=auto)


def test_example_in_methodology_matches_code():
    r = _hmpl306()
    lic = {c["criterion"]: c["points"] for c in r["tracks"]["license"]["criteria"]}
    assert lic == {"Доступность прав РФ/ЕАЭС": 20, "Клинические данные": 22,
                   "Незанятая ниша в РФ": 20, "География разработчика": 15,
                   "Технологичность трансфера": 10}
    assert r["tracks"]["license"]["score"] == 87 and r["score"] == 82
    text = faq.ranking_md()
    assert "**87**" in text and "**82**" in text


def test_full_methodology_has_all_sections():
    t = faq.full_md()
    for h in ("Откуда данные", "Как строится рейтинг", "четыре трека", "P · D · M",
              "Как считаются факторы P", "Расчёт выручки"):
        assert h in t
