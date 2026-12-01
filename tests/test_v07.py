"""Версия 0.7: FAQ сверяется с кодом, предварительная D, справочники рынка, окно продаж."""
from datetime import date

import pandas as pd

from radar import evidence, faq, market_ref, revenue, scoring
from radar.pipeline import run
from tests.test_pipeline import ct_study, snap


def _molecule():
    res = run(snap([ct_study("NCT1", "Alphatinib", conditions=["Breast Cancer"],
                             countries=("China",))]), manual_df=pd.DataFrame())
    return res["molecules"][0]


def test_faq_weights_match_scoring():
    """Пояснение не должно расходиться с расчётом: те же критерии и те же веса."""
    mol = _molecule()
    ctx = {"manual": {}, "grls": {"in_russia": None, "analogs": None}, "chem": None,
           "areas": mol["areas"], "today": date(2026, 12, 1),
           "entry": {"year": None, "kind": "нет данных", "basis": ""}}
    for key, (_, rows) in faq.TRACK_CRITERIA.items():
        code = [(c["criterion"], c["max"]) for c in scoring.TRACK_FUNCS[key](mol, ctx)]
        doc = [(name, w) for name, w, *_ in rows]
        assert code == doc, key
        assert sum(w for _, w in doc) == 100
    assert "RoB 2" in faq.full_md() and "GRADE" in faq.full_md()


def test_preliminary_credibility_is_a_range_with_midpoint():
    mol = {"trials": [{"id": "NCT1", "registry": "ClinicalTrials.gov", "phase": "PHASE1",
                       "randomized": False, "design_model": "SINGLE_GROUP", "enrollment": 59}]}
    D = evidence.credibility(mol, {})
    assert D["point"] is None and D["preliminary"]
    assert 25 <= D["lower"] < D["approx"] < D["upper"] <= 49      # уровень «низкий»
    # оценка эксперта заменяет предварительную
    store = {f"D.{g}.grade": {"value": "Very low"} for g, _, _ in evidence.GROUPS}
    store.update({f"D.{g}.{d}": {"value": "серьёзные"} for g, _, _ in evidence.GROUPS
                  for d, _, _ in evidence.GRADE_DOMAINS})
    D2 = evidence.credibility(mol, store)
    assert D2["point"] is not None and not D2["preliminary"]


def test_patient_presets_reproduce_dossiers():
    got = {k: round(market_ref.patients(v["cases"], v["incidence"], [s for _, s in v["shares"]]))
           for k, v in market_ref.PATIENT_PRESETS.items()}
    assert sorted(got.values()) == [456, 1800, 8925]


def test_price_reference_has_sources():
    df = pd.DataFrame(market_ref.DEFAULT_PRICES)
    assert df["source"].str.len().gt(0).all()
    ref = market_ref.category_price(df, "Ингибитор PD-1 (моноклональное антитело)")
    assert ref["price_rub"] == 126600 and ref["packs_per_month"] == 1.5


def test_window_is_inclusive_and_matches_dossier():
    a = revenue.Assumptions(new_patients_year=456, access=.4, share=.3, monthly_retention=.85,
                            max_months=24, packs_per_month=1, price_rub=450000,
                            launch_year=2029, launch_month=1, year=2031)
    assert round(revenue.cumulative(a, 2037) / 1e6) == 1378          # досье HMPL-306
    assert round(revenue.ratio(a, 350e6, 2037), 1) == 3.9
