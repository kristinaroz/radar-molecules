"""Новое в версии 0.5: ретроспектива, точка перелома, досье в Word, ссылки поиска,
догрузка только нового, суточные срезы, глобус, общие ручные данные в облаке."""
import io
import sys
from dataclasses import replace
from datetime import date, datetime, timedelta

import pandas as pd

from radar import backtest, globe, links, manual, revenue, snapshots
from radar.pipeline import run
from tests.test_pipeline import TODAY, ct_study, snap


# ------------------------------------------------------------ ретроспектива
def _st(nct, name, first, last="2020-01-10", status="RECRUITING", results=None, **kw):
    s = ct_study(nct, name, first_post=first, status=status, results=results, **kw)
    s["protocolSection"]["statusModule"]["lastUpdatePostDateStruct"] = {"date": last}
    return s


def test_as_of_hides_the_future():
    cut = date(2020, 6, 1)
    assert backtest.as_of(_st("NCT1", "Futurinib", "2020-07-01"), cut) is None
    stopped = backtest.as_of(_st("NCT2", "Stopinib", "2020-01-01", last="2021-03-01",
                                 status="TERMINATED"), cut)
    assert stopped["protocolSection"]["statusModule"]["overallStatus"] == "UNKNOWN"
    res = backtest.as_of(_st("NCT3", "Resinib", "2020-01-01", last="2021-03-01",
                             results="2021-02-01"), cut)
    assert "resultsFirstPostDateStruct" not in res["protocolSection"]["statusModule"]
    assert res["hasResults"] is False
    early = backtest.as_of(_st("NCT4", "Earlinib", "2020-01-01", last="2020-03-01",
                               status="TERMINATED"), cut)
    assert early["protocolSection"]["statusModule"]["overallStatus"] == "TERMINATED"


def test_backtest_ranks_target_among_background_and_reuses_saved_snapshot():
    case = {"drug": "тестиниб", "names": ["testinib", "TST-1"], "developer": "Test",
            "developer_country": "Китай", "partner_ru": "Тест-Фарм",
            "deal_date": date(2021, 6, 1), "area": "онкология", "source": "https://x"}
    bg = [_st(f"NCT0{i:03d}", f"{'bdfgkm'[i // 5]}{'aeiou'[i % 5]}xatinib", "2020-03-01", conditions=["Healthy volunteers"],
              phases=("PHASE1",), allocation="NA", n=20) for i in range(30)]
    target = [_st("NCT9000", "Testinib", "2020-04-01", conditions=["Breast Cancer"],
                  phases=("PHASE3",), countries=("China",), n=400)]
    calls = []

    def fetcher(q, max_studies=100):
        calls.append(q)
        return target if "query.intr" in q else bg
    r = backtest.run_case(case, 1, window_days=180, fetcher=fetcher, fda_fetcher=lambda q: [])
    assert r["found"] and r["rank"] == 1 and r["verdict"] == "✓ в топ-10%"
    assert r["cutoff"] == "2020-06-01" and r["n"] == 31
    assert "StudyFirstPostDate" in calls[0]["filter.advanced"]
    n_calls = len(calls)
    again = backtest.run_case(case, 1, window_days=180, fetcher=fetcher, fda_fetcher=lambda q: [])
    assert len(calls) == n_calls and again["rank"] == r["rank"]      # без сети, тот же итог
    s = backtest.summary([r, {**r, "lead_years": 2, "verdict": "не найден: нет новых "
                                                               "исследований в окне",
                              "found": False}])
    assert s[1]["top10"] == 1 and s[2]["found"] == 0


def test_backtest_cases_are_real_deals_with_sources():
    cases = backtest.load_cases()
    assert len(cases) >= 5
    assert all(c["source"].startswith("https://") and c["names"] for c in cases)


# ------------------------------------------------------------ точка перелома
def test_breakeven_price_flips_verdict_and_tornado_sorted():
    a = revenue.Assumptions(launch_year=2028, year=2029)
    v = lambda x: revenue.verdict(revenue.ratio(x, 150e6, 2035))[0]  # noqa: E731
    price = next(t for t in revenue.thresholds(a, 150e6, 2035) if t["field"] == "price_rub")
    assert v(replace(a, price_rub=price["take"])) == "Брать в работу"
    assert v(replace(a, price_rub=price["take"] * 0.98)) == "Наблюдать"
    assert v(replace(a, price_rub=price["watch"] * 0.98)) == "Снизить приоритет"
    rows = revenue.sensitivity(a, 2035)
    assert rows == sorted(rows, key=lambda r: -r["swing"])
    launch = next(t for t in revenue.thresholds(a, 150e6, 2035) if t["field"] == "launch_year")
    assert launch["take"] is None or launch["take"] <= launch["watch"]


def test_window_revenue_counts_slow_first_year():
    """Окно продаж = сумма по годам: первый год меньше установившегося."""
    a = revenue.Assumptions(launch_year=2029, year=2031)
    y1 = revenue.year_total(replace(a, year=2029))["revenue_rub"]
    steady = revenue.year_total(a)["revenue_rub"]
    assert y1 < steady
    assert revenue.cumulative(a, 2030) == y1 + revenue.year_total(replace(a, year=2030))["revenue_rub"]


# ------------------------------------------------------------ ссылки и досье в Word
def test_inn_transliteration_and_search_links():
    assert links.inn_to_ru("zanubrutinib") == "занубрутиниб"
    assert links.inn_to_ru("tucidinostat") == "туцидиностат"
    assert links.inn_to_ru("albuvirtide") == "альбувиртид"
    m = {"display": "camrelizumab", "synonyms": ["camrelizumab", "shr1210"]}
    ls = links.search_links(m)
    assert any("patents.google.com" in x["url"] and "country=RU,EA" in x["url"] for x in ls)
    assert any("zakupki.gov.ru" in x["url"] and "%D0%BA%D0%B0%D0%BC" in x["url"] for x in ls)


def test_dossier_docx_opens_and_contains_criteria():
    from docx import Document
    from radar import dossier_doc
    r = run(snap([ct_study("NCT90000201", "Docinib", conditions=["Breast Cancer"])]),
            today=TODAY, cache={})
    m = r["molecules"][0]
    data = dossier_doc.build(m, snapshot_label="тест")
    assert data[:2] == b"PK"
    doc = Document(io.BytesIO(data))
    text = "\n".join(p.text for p in doc.paragraphs)
    cells = " ".join(c.text for t in doc.tables for row in t.rows for c in row.cells)
    first = m["tracks"][m["best_track"]]["criteria"][0]["criterion"]
    assert "Досье: docinib" in text and first in cells and "Патенты:" in text
    assert any("patents.google.com" in r.target_ref for r in doc.part.rels.values()
               if r.is_external)


# ------------------------------------------------------------ догрузка и суточные срезы
def test_merge_ctgov_replaces_fresh_and_drops_out_of_window():
    old = [_st("NCT1", "A", "2026-01-01", last="2026-10-01"),
           _st("NCT2", "B", "2026-01-01", last="2026-11-20")]
    fresh = [_st("NCT2", "B", "2026-01-01", last="2026-11-28", status="TERMINATED")]
    out = snapshots.merge_ctgov(old, fresh, date(2026, 10, 30))
    assert [snapshots._nct(s) for s in out] == ["NCT2"]
    assert out[0]["protocolSection"]["statusModule"]["overallStatus"] == "TERMINATED"


def test_collect_with_base_downloads_only_new(monkeypatch):
    from radar.sources import ctgov
    base = {"meta": {"period": ["2026-10-29", "2026-11-28"], "loaded_at": "2026-11-28T10:00:00",
                     "phases": ["PHASE2"], "countries": ["США"], "condition": "",
                     "intervention": "", "sources": {"ctgov": {"status": "ok"}}},
            "raw": {"ctgov": [_st("NCT1", "A", "2026-11-01", last="2026-11-20")]}}
    seen = []
    monkeypatch.setattr(ctgov, "fetch", lambda q, max_studies=0: seen.append(q) or
                        [_st("NCT2", "B", "2026-11-28", last="2026-11-29")])
    s = snapshots.collect(date(2026, 10, 30), date(2026, 11, 29), phases=["PHASE2"],
                          countries=["США"], use_fda=False, base=base, base_name="srez_auto_x")
    assert "RANGE[2026-11-27," in seen[0]["filter.advanced"]
    assert {snapshots._nct(x) for x in s["raw"]["ctgov"]} == {"NCT1", "NCT2"}
    assert s["meta"]["sources"]["ctgov"]["incremental"]["since"] == "2026-11-27"


def test_monitor_saves_snapshot_once_a_day(monkeypatch, capsys):
    import monitor
    def fake_collect(start, end, **kw):
        s = snap([ct_study("NCT90000300", "Dailinib", conditions=["Breast Cancer"])])
        s["meta"]["sources"] = {"ctgov": {"status": "ok", "n": 1}}
        return s
    monkeypatch.setattr(snapshots, "collect", fake_collect)
    monkeypatch.setattr(sys, "argv", ["monitor.py", "--enrich", "0"])
    assert monitor.main() == 0 and monitor.main() == 0
    assert len(list(snapshots.SNAPSHOT_DIR.glob("srez_auto_*.json.gz"))) == 1
    assert "Срез не сохраняю" in capsys.readouterr().out


def test_human_dates_and_order_by_name():
    assert snapshots.human("srez_auto_2026-11-29_010213.json.gz") == \
        "29 ноября 2026, 01:02 · автоматический"
    snapshots.SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    for n in ("srez_auto_2026-11-28_010000.json.gz", "srez_2026-11-29_120000.json.gz"):
        snapshots.save.__globals__["gzip"].open(snapshots.SNAPSHOT_DIR / n, "wt").write("{}")
    assert snapshots.list_all()[0].name.startswith("srez_2026-11-29")


# ------------------------------------------------------------ глобус и облако
def _sponsored(study, name, cls="INDUSTRY", sites=None):
    study["protocolSection"]["sponsorCollaboratorsModule"] = {"leadSponsor": {"name": name,
                                                                              "class": cls}}
    if sites is not None:
        study["protocolSection"]["contactsLocationsModule"] = {"locations": sites}
    return study


def test_developer_city_from_company_site_and_manual():
    from radar import places
    from radar.sources import ctgov
    hosp = _sponsored(ct_study("NCT90000501", "Hospinib", countries=("China",)),
                      "Fudan University", "OTHER",
                      [{"facility": "Fudan University Shanghai Cancer Center", "city": "Shanghai",
                        "country": "China", "geoPoint": {"lat": 31.18, "lon": 121.44}},
                       {"facility": "Peking Union Medical College Hospital", "city": "Beijing",
                        "country": "China"}])
    pruned = ctgov.prune(hosp)        # в сжатом срезе остаётся только место спонсора
    assert [x["city"] for x in pruned["protocolSection"]["contactsLocationsModule"]
            ["sponsorSites"]] == ["Shanghai"]
    studies = [
        _sponsored(ct_study("NCT90000502", "Daiichinib", countries=("Japan", "United States")),
                   "Daiichi Sankyo Co., Ltd."),
        pruned,
        _sponsored(ct_study("NCT90000503", "Manualinib", countries=("United States",)), "Tiny Bio")]
    man = pd.DataFrame([{"molecule": "manualinib", "field": "developer_city", "value": "Сучжоу",
                         "source": "сайт компании", "date": "2026-11-29", "kind": "наблюдение"}])
    r = {m["display"]: m for m in run(snap(studies), today=TODAY, cache={},
                                      manual_df=man)["molecules"]}
    d = r["daiichinib"]["developer"]
    assert (d["city"], d["country"], d["kind"]) == ("Токио", "Япония", "данные")
    assert r["daiichinib"]["developer_country"] == "Япония"     # раньше было «США»
    h = r["hospinib"]["developer"]
    assert (h["city"], h["lat"], h["kind"]) == ("Шанхай", 31.18, "оценка")
    assert r["manualinib"]["developer"]["city"] == "Сучжоу"
    assert places.company_of("Jiangsu HengRui Medicine Co., Ltd.") == ("Jiangsu Hengrui",
                                                                       "lianyungang")


def test_globe_points_by_city_with_click_details():
    studies = [_sponsored(ct_study("NCT90000401", "Redinib", conditions=["Breast Cancer"],
                                   countries=("China",), phases=("PHASE3",)), "Innovent Biologics"),
               _sponsored(ct_study("NCT90000402", "Yellowinib", conditions=["Healthy volunteers"],
                                   countries=("Japan",), phases=("PHASE1",)), "Takeda")]
    r = run(snap(studies), today=TODAY, cache={})
    pts = {p["city"]: p for p in globe.points(r["molecules"], top_n=1)}
    assert pts["Сучжоу"]["color"] == globe.RED and pts["Токио"]["color"] == globe.YELLOW
    assert pts["Сучжоу"]["mols"][0]["name"] == "redinib"
    assert pts["Сучжоу"]["companies"] == ["Innovent"]
    assert globe.coverage(r["molecules"]) == (2, 2)
    page = globe.html(list(pts.values()))
    assert "globe.gl" in page and "geoOrthographic" in page and "Сучжоу" in page


def test_manual_save_goes_to_github_in_cloud(monkeypatch):
    from radar import github_sync
    monkeypatch.setenv("RADAR_GITHUB_TOKEN", "t")
    monkeypatch.setenv("RADAR_GITHUB_REPO", "team/radar")
    store, puts = {}, []
    monkeypatch.setattr(github_sync, "get_file", lambda path, timeout=20:
                        (store.get(path), "sha" if path in store else None))
    monkeypatch.setattr(github_sync, "put_file", lambda path, text, message, timeout=30:
                        puts.append(path) or store.__setitem__(path, text))
    df = pd.DataFrame([{"molecule": "cloudinib", "field": "market_rub_year", "value": "5e8",
                        "source": "ЕИС", "date": "2026-11-29", "kind": "наблюдение"}])
    assert manual.save(df) == 1
    assert puts == ["data/manual_inputs.csv", "data/manual_log_cloud.csv"]
    assert "cloudinib" in store["data/manual_inputs.csv"]
    manual._pulled_at = 0
    manual.STORE.unlink()
    assert manual.load()["molecule"].tolist() == ["cloudinib"]      # читается из GitHub


def test_reference_files_from_repo_are_picked_up():
    from radar import refdata
    assert refdata.grls_file() is None and refdata.orange_files() is None
    (snapshots.DATA_DIR / "grls.csv").parent.mkdir(parents=True, exist_ok=True)
    (snapshots.DATA_DIR / "grls.csv").write_text("МНН;Торговое наименование\n", encoding="utf-8")
    assert refdata.grls_file().name == "grls.csv"


def test_all_top5_on_globe_and_academic_sponsor_is_not_developer():
    studies = [_sponsored(ct_study(f"NCT9000060{i}", n, conditions=["Breast Cancer"],
                                   countries=("China",), phases=("PHASE3",)), sp)
               for i, (n, sp) in enumerate([("Aaanib", "Jiangsu HengRui Medicine"),
                                            ("Bbbnib", "Jiangsu HengRui Medicine"),
                                            ("Cccnib", "Tiny Unknown Bio")])]
    studies.append(_sponsored(ct_study("NCT90000610", "Dddnib", conditions=["Breast Cancer"],
                                       countries=("United States",)), "National Cancer Institute (NCI)",
                              "NIH"))
    r = run(snap(studies), today=TODAY, cache={})
    pts = {p["city"]: p for p in globe.points(r["molecules"], top_n=4)}
    assert pts["Ляньюньган"]["n_top"] == 2                         # два кандидата — одна точка
    assert "столице" in pts["Пекин"]["mols"][0]["basis"]            # город неизвестен → столица
    nci = next(m for m in r["molecules"] if m["display"] == "dddnib")["developer"]
    assert nci["kind"] == "оценка" and "не разработчик" in nci["basis"]
    assert sum(p["n_top"] for p in pts.values()) == 4               # все из топа на глобусе
