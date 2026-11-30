"""Шкалы P, D, M сверяются с числами из примеров в методиках команды."""
import pytest

from radar import evidence as ev
from radar import evidence_store as store
from radar.evidence import Item, aggregate


def approx(x):
    return pytest.approx(x, abs=1e-6)


def test_gaps_8_1_clinical_with_missing_blocks():
    """Протокол пропусков 8.1: Ppre 83.125, Pmin 66.5, Pmax 86.5, Prank 74.8125."""
    items = [Item("E", "", .35, 90, status="FACT"), Item("S", "", .25, 75, status="FACT"),
             Item("C", "", .15), Item("N", "", .15, 95, status="FACT"),
             Item("Z", "", .05, 40, status="FACT"), Item("A", "", .05)]
    r = aggregate(items)
    assert r["pre"] == approx(83.125)
    assert r["coverage"] == approx(80)
    assert r["lower"] == approx(66.5) and r["upper"] == approx(86.5)
    assert r["rank"] == approx(74.8125)


def test_gaps_8_3_market_with_scenario_interval():
    """Протокол пропусков 8.3: M1 = 80 [60;90], три пропуска → 69.5625 / 49.65 / 78.65."""
    pts = {"M1": 80, "M2": 67, "M3.1": 50, "M3.3": 40, "M4.1": 70, "M4.2": 75, "M4.3": 60,
           "M6.1": 65, "M6.2": 65}
    items = []
    for iid, label, w in ev.M_ITEMS:
        it = Item(iid, label, w, pts.get(iid), status="FACT" if iid in pts else "MISSING")
        if iid == "M1":
            it.lo, it.hi = 60, 90
        items.append(it)
    r = aggregate(items)
    assert r["pre"] == approx(69.5625)
    assert r["lower"] == approx(49.65) and r["upper"] == approx(78.65)
    assert r["rank"] == approx(59.60625)
    assert r["width"] == approx(29)


def test_gaps_8_4_ranking_order_and_admission():
    """8.4: A 74.81 и C 74.10 в рейтинге, B (полнота 60%) — вне основного рейтинга."""
    B = aggregate([Item("x", "", .6, 90, status="FACT"), Item("y", "", .4)])
    assert B["rank"] == approx(72) and B["coverage"] < ev.MIN_COVERAGE
    C = aggregate([Item("x", "", .9, 78, status="FACT"), Item("y", "", .1)])
    assert C["rank"] == approx(74.1)


def test_gaps_8_2_credibility_interval():
    """8.2: GRADE Low, R и I серьёзные, D и B без ограничений, H не оценена → 39.4–41.8."""
    st = {"D.primary.grade": {"value": "Low"},
          "D.primary.R": {"value": "серьёзные"}, "D.primary.I": {"value": "серьёзные"},
          "D.primary.D": {"value": "нет серьёзных"}, "D.primary.B": {"value": "нет серьёзных"}}
    o = ev.outcome_credibility("primary", st, {"trials": []})
    assert o["Ql"] == approx(60) and o["Qu"] == approx(70)
    assert o["lower"] == approx(39.4) and o["upper"] == approx(41.8)
    assert o["point"] is None and o["coverage"] == approx(90)


def test_credibility_point_only_when_all_domains_assessed():
    st = {f"D.primary.{d}": {"value": "нет серьёзных"} for d in "RIDHB"}
    st["D.primary.grade"] = {"value": "Moderate"}
    o = ev.outcome_credibility("primary", st, {"trials": []})
    assert o["point"] == approx(74) and o["lower"] == o["upper"]


def test_total_credibility_unknown_groups_widen_bounds():
    """Неизвестные группы — только во внешних границах [0;100], сводной точки нет."""
    st = {f"D.primary.{d}": {"value": "нет серьёзных"} for d in "RIDHB"}
    st["D.primary.grade"] = {"value": "High"}
    D = ev.credibility({"trials": []}, st)
    assert D["lower"] == approx(50) and D["upper"] == approx(100)
    assert D["point"] is None and len(D["missing_groups"]) == 2


def test_rob2_overall_rules():
    low = {d: "Low" for d, _ in ev.ROB_DOMAINS}
    assert ev.rob2_overall(low)["overall"] == "Low"
    assert ev.rob2_overall({**low, "D5": "Some concerns"})["overall"] == "Some concerns"  # 14.3
    assert ev.rob2_overall({**low, "D2": "High"})["overall"] == "High"
    assert ev.rob2_overall({**low, "D3": "NI"})["overall"] is None          # NI ≠ High
    many = {**low, "D1": "Some concerns", "D2": "Some concerns", "D4": "Some concerns"}
    assert ev.rob2_overall(many)["flag"]


def test_tool_by_design():
    assert ev.tool_for({"randomized": True})["tool"] == "RoB 2"
    assert ev.tool_for({"randomized": False, "design_model": "SINGLE_GROUP"})["tool"] == "неприменим"
    assert ev.tool_for({"randomized": False, "design_model": "PARALLEL"})["tool"] == "ROBINS-I"


def test_market_doc_example_log_scales():
    """Методика рынка, п. 13: R = 180 млн ₽ → 62.76; 10 000 пациентов → 66.67."""
    assert ev.norm_log(180_000_000, 1e7, 1e9) == pytest.approx(62.76, abs=0.01)
    assert ev.norm_log(10_000, 100, 100_000) == pytest.approx(66.67, abs=0.01)
    assert ev.norm_log(0, 1e7, 1e9) == 0
    total = .30 * 62.76 + .20 * 66.67 + .15 * 45 + .15 * 70 + .15 * 90 + .05 * 65
    assert total == pytest.approx(66.16, abs=0.01)


def test_eval_14_1_linear_normalisation():
    assert ev.norm_linear(30, 10, 50) == approx(50)
    assert ev.norm_linear(20, 10, 50, higher_better=False) == approx(75)


def test_null_is_not_zero_and_not_applicable_renormalises():
    a = aggregate([Item("x", "", .5, 80, status="FACT"), Item("y", "", .5)])
    assert a["pre"] == approx(80) and a["lower"] == approx(40)
    b = aggregate([Item("x", "", .5, 80, status="FACT"),
                   Item("y", "", .5, status="NOT_APPLICABLE")])
    assert b["pre"] == approx(80) and b["coverage"] == approx(100) and b["lower"] == approx(80)


def _mol(**kw):
    base = {"display": "testinib", "molecule": "testinib", "synonyms": ["testinib"],
            "approved_in": [], "max_phase": 3, "conditions": ["Acute Myeloid Leukemia"],
            "hidden_reason": "", "manual": {},
            "trials": [{"id": "NCT1", "registry": "ClinicalTrials.gov", "phase": "PHASE3",
                        "status": "RECRUITING", "randomized": True, "enrollment": 320,
                        "design_model": "PARALLEL", "masking": "NONE",
                        "primary_outcome": "Overall survival · 3 years"}]}
    base.update(kw)
    return base


def test_maturity_auto_and_proxy():
    assert ev.maturity(_mol()).score == 75
    done = _mol(trials=[{"id": "N", "phase": "PHASE2", "status": "COMPLETED"}], max_phase=2)
    it = ev.maturity(done)
    assert it.score is None and (it.lo, it.hi) == (40, 60) and it.status == "PROXY"
    assert ev.maturity(_mol(approved_in=["США"])).score == 100


def test_full_evaluation_blocks_without_key_results():
    """Без E1/S1 и без доменов GRADE — экспертная проверка, а не категория матрицы."""
    r = ev.evaluate(_mol(), {})
    assert r["rec"]["category"].startswith("Экспертная проверка")
    assert any("E1" in x for x in r["rec"]["reasons"])
    assert r["D"]["outcomes"]["primary"]["tool"]["tool"] == "RoB 2"
    assert r["D"]["outcomes"]["primary"]["outcome"].startswith("Overall survival")
    assert "правовой статус" in r["M"]["flags"][0]


def test_full_evaluation_reaches_matrix():
    """Пример 14.4 Методики 2.0 в точечном виде: P 81.5 (высокая), D < 50 → активный мониторинг."""
    st = {f"P.{i}": {"value": "80"} for i, _, _ in ev.P_ITEMS}
    for g in ("primary", "safety", "secondary"):
        st[f"D.{g}.grade"] = {"value": "Low"}
        for d in "RIDHB":
            st[f"D.{g}.{d}"] = {"value": "серьёзные"}
    r = ev.evaluate(_mol(), st)
    assert r["P"]["pre"] == approx(80) and r["P"]["ranking_allowed"]
    assert r["D"]["point"] == approx(37)
    assert r["rec"]["category"] == "Активный мониторинг"


def test_market_auto_items(tmp_path):
    mol = _mol(manual={"rf_alternatives": {"value": "2", "source": "клин. рек."},
                       "patent_ru_expiry_year": {"value": "2032"}})
    other = _mol(display="otherinib", molecule="otherinib", max_phase=2)
    st = {"M.revenue_base": {"value": "180000000"}, "M.revenue_low": {"value": "90000000"},
          "M.revenue_high": {"value": "300000000"}, "M.patients": {"value": "10000"}}
    from datetime import date
    M = ev.market(mol, mol["manual"], st, [mol, other], today=date(2026, 12, 1))
    by = {i.id: i for i in M["items"]}
    assert by["M1"].score == pytest.approx(62.76, abs=0.01) and by["M1"].lo < by["M1"].hi
    assert by["M2"].score == pytest.approx(66.67, abs=0.01)
    assert by["M3.1"].score == approx(100 / 3)
    assert by["M3.3"].score == approx(100 / 1.5)          # один конкурент во II фазе
    assert by["M5.1"].score == approx(100 * (1 - 4 / 10))  # 2032 − (2026 + 2)


def test_expert_range_and_na():
    it = Item("E1", "", .2)
    ev._apply_expert(it, {"value": "60-80"})
    assert it.bounds() == (60, 80) and it.score is None and it.status == "PROXY"
    ev._apply_expert(it, {"value": "na"})
    assert it.status == "NOT_APPLICABLE"


def test_store_roundtrip_and_log():
    n = store.set_values("Testinib", {"P.E1": {"value": "70", "source": "NEJM 2025"},
                                      "D.primary.grade": {"value": "Low"}})
    assert n == 2
    df = store.load()
    got = store.for_molecule(df, {"synonyms": ["testinib"], "molecule": "testinib",
                                  "display": "testinib"})
    assert got["P.E1"]["value"] == "70" and got["P.E1"]["source"] == "NEJM 2025"
    assert store.set_values("Testinib", {"P.E1": {"value": "70", "source": "NEJM 2025"}}) == 0
    assert store.set_values("Testinib", {"P.E1": {"value": ""}}) == 1     # удаление
    assert "P.E1" not in store.for_molecule(store.load(), {"synonyms": ["testinib"]})
    assert store.log_count() == 3



def test_pipeline_molecule_evaluates_and_dossier_has_pdm():
    """Настоящая молекула из пайплайна: поля дизайна доходят до D, раздел есть в Word."""
    import io

    from docx import Document

    from radar import dossier_doc
    from radar.pipeline import run
    from tests.test_pipeline import TODAY, ct_study, snap
    r = run(snap([ct_study("NCT90000301", "Pdminib", conditions=["Breast Cancer"])]),
            today=TODAY, cache={})
    m = r["molecules"][0]
    st = {"D.primary.grade": {"value": "Low"}, "P.E1": {"value": "70"}}
    res = ev.evaluate(m, st, r["molecules"])
    prim = res["D"]["outcomes"]["primary"]
    assert prim["trial"]["id"] == "NCT90000301" and prim["tool"]["tool"] in ("RoB 2", "ROBINS-I", "неприменим")
    assert "design_model" in prim["trial"] and "primary_outcome" in prim["trial"]
    doc = Document(io.BytesIO(dossier_doc.build(m, snapshot_label="тест", pdm=res)))
    text = "\n".join(p.text for p in doc.paragraphs)
    cells = " ".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
    assert "Три шкалы" in text and "P · клиническая перспективность" in cells
