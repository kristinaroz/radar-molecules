"""Проверки на реальных названиях со среза 28.11.2026: схемы, комбинации, академические CAR-T,
старые препараты."""
import pandas as pd

from radar import digest
from radar.grls import build_index
from radar.names import skeleton_ru
from radar.names import extract_products
from radar.pipeline import run
from tests.test_pipeline import TODAY, ct_study, snap


def academic(nct, name, **kw):
    s = ct_study(nct, name, **kw)
    s["protocolSection"]["sponsorCollaboratorsModule"]["leadSponsor"].update(
        name="Some University Hospital", **{"class": "OTHER"})
    return s


def test_regimens_and_combinations_from_real_slice():
    assert extract_products("Salvage chemotherapy regimen") == []
    assert extract_products("SOX neoadjuvant") == []
    assert extract_products("HMPL-306 regimen") == [("hmpl306", False)]
    assert extract_products("Oxaliplatin by arterial plus S-1") == [("oxaliplatin", False),
                                                                   ("s-1", False)]
    assert extract_products("SHR-3680 plus ADT") == [("shr3680", False)]
    assert extract_products("BAY 2433334") == [("bay2433334", False)]
    assert extract_products("CD19 CAR-T cell therapy") == [("cd19 car-t cell therapy", True)]


def test_regimen_only_trial_gives_no_molecule():
    r = run(snap([ct_study("NCT90000201", "SOX neoadjuvant")]), cache={}, today=TODAY)
    assert r["molecules"] == []


def test_same_descriptive_car_t_in_two_trials_is_two_products_and_hidden():
    r = run(snap([academic("NCT90000202", "CD19 CAR-T cell therapy",
                           conditions=["B-cell lymphoma"], countries=["China"]),
                  academic("NCT90000203", "CD19 CAR-T cell therapy",
                           conditions=["B-cell leukemia"], countries=["China"])]),
            cache={}, today=TODAY)
    assert len(r["molecules"]) == 2
    for m in r["molecules"]:
        assert m["descriptive"] and m["hidden_reason"] and m["academic_only"]
        transfer = {c["criterion"]: c for c in m["tracks"]["cell"]["criteria"]}
        assert transfer["Доступность трансфера"]["points"] == 3


def test_academic_developer_caps_license_rights():
    grls = pd.DataFrame({"inn_part": ["Другой препарат"], "trade_name": ["Т"], "owner": ["К"]})
    grls["skeleton"] = grls["inn_part"].map(skeleton_ru)
    idx = build_index(grls)                   # в ГРЛС молекулы нет -> права доступны (20)
    ind = run(snap([ct_study("NCT90000204", "Industrinib")]), grls_index=idx, cache={},
              today=TODAY)
    aca = run(snap([academic("NCT90000205", "Academinib")]), grls_index=idx, cache={},
              today=TODAY)
    rights = lambda r: r["molecules"][0]["tracks"]["license"]["criteria"][0]["points"]  # noqa
    assert rights(aca) <= 10 < rights(ind)


def test_old_drug_hidden_from_top_and_notifications():
    cache = {"oxaliplatin": {"status": "ok", "sources": ["ChEMBL"], "query": "oxaliplatin",
                             "molecule_type": "Small molecule", "first_approval": 1996,
                             "synonyms": []}}
    r = run(snap([ct_study("NCT90000206", "Oxaliplatin by arterial plus S-1",
                           conditions=["Gastric Cancer"])]), cache=cache, today=TODAY)
    ox = next(m for m in r["molecules"] if m["display"] == "oxaliplatin")
    assert "на рынке с 1996" in ox["hidden_reason"]
    state = digest.compact(r["molecules"])
    ch = digest.changes({}, state, min_score=0)
    assert "oxaliplatin" not in [i["name"] for i in ch["new"]]
