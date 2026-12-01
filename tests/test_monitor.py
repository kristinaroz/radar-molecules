"""Автозаполнение, сводка изменений, Telegram и мониторинг — без сети (ответы подменены)."""
import sys
from types import SimpleNamespace

from radar import digest, enrich, snapshots, telegram
from radar.pipeline import run
from tests.test_pipeline import FDA_RECORDS, TODAY, ct_study, snap

AUTO = {
    "testinib": {
        "status": "ok", "sources": ["ChEMBL", "PubChem"], "query": "testinib",
        "molecule_type": "Small molecule", "inchikey": "AAAAAAAAAAAAAA-BBBBBBBBBB-N",
        "synonyms": ["TST-9999", "TESTINIB"], "indications": ["prostate carcinoma"],
        "mechanism": "Androgen receptor antagonist",
        "pubchem_props": {"MolecularWeight": "450.4", "XLogP": 3.1, "TPSA": 90,
                          "HBondDonorCount": 1, "HBondAcceptorCount": 6,
                          "RotatableBondCount": 5, "AtomStereoCount": 1,
                          "MolecularFormula": "C21H15F4N5O2S"},
    }
}


def test_autofill_fills_chemistry_area_mechanism_and_merges_chembl_synonym():
    """Код из CT.gov и МНН из FDA склеиваются по синониму ChEMBL; химия заполняется без
    RDKit из свойств PubChem; область определяется по показаниям ChEMBL (у FDA их нет)."""
    r = run(snap([ct_study("NCT90000090", "TST-9999", conditions=["Healthy volunteers"])],
                 FDA_RECORDS), cache=AUTO, today=TODAY)
    m = next(x for x in r["molecules"] if "testinib" in x["synonyms"])
    assert "tst9999" in m["synonyms"] and "синоним ChEMBL" in m["merge_reason"]
    assert m["mechanism"] == "Androgen receptor antagonist"
    assert "Онкология" in m["areas"]
    tech = {c["criterion"]: c for c in m["tracks"]["generic"]["criteria"]}["Технологичность"]
    assert tech["status"] != "перераспределён" and tech["points"] > 0
    assert all("source" in c for c in m["tracks"]["generic"]["criteria"])


def test_antibody_from_chembl_has_no_substance_track():
    cache = {"bigmab": {"status": "ok", "sources": ["ChEMBL"], "query": "bigmab",
                        "molecule_type": "Antibody", "synonyms": []}}
    m = run(snap([ct_study("NCT90000091", "Bigmab")]), cache=cache, today=TODAY)["molecules"][0]
    assert "substance" not in m["tracks"]


def test_chembl_lookup_takes_only_exact_name(monkeypatch):
    def fake_get(url, params=None, timeout=20):
        if url.endswith("/molecule/search.json"):
            return {"molecules": [
                {"molecule_chembl_id": "CHEMBL1", "pref_name": "TESTINIB ANALOGUE",
                 "molecule_synonyms": []},
                {"molecule_chembl_id": "CHEMBL2", "pref_name": "TESTINIB",
                 "molecule_type": "Small molecule", "max_phase": 2,
                 "molecule_structures": {"canonical_smiles": "CCO",
                                         "standard_inchi_key": "LFQSCWFLJHTTHZ-UHFFFAOYSA-N"},
                 "molecule_synonyms": [{"molecule_synonym": "TST-1234"}]}]}
        if url.endswith("/mechanism.json"):
            return {"mechanisms": [{"mechanism_of_action": "PARP inhibitor",
                                    "action_type": "INHIBITOR"}]}
        if url.endswith("/drug_indication.json"):
            return {"drug_indications": [{"efo_term": "prostate cancer"}]}
        return None
    monkeypatch.setattr(enrich, "_get", fake_get)
    rec = enrich.chembl_lookup("Testinib")
    assert rec["chembl_id"] == "CHEMBL2" and rec["mechanism"] == "PARP inhibitor"
    assert rec["indications"] == ["prostate cancer"] and rec["synonyms"] == ["TST-1234"]


def test_digest_reports_new_rise_and_alert():
    old = {"alphanib": {"score": 50, "track": "Лицензия", "areas": ["Онкология"],
                        "events": ["NCT1|Начало набора"], "url": "", "synonyms": ["alphanib"]},
           "betanib": {"score": 40, "track": "Дженерик", "areas": [], "events": [],
                       "url": "", "synonyms": ["betanib"]}}
    new = {"alphanib": {"score": 35, "track": "Лицензия", "areas": ["Онкология"],
                        "events": ["NCT1|Начало набора", "NCT1|Отзыв исследования"],
                        "url": "u", "synonyms": ["alphanib"]},
           "betanib": {"score": 52, "track": "Дженерик", "areas": [],
                       "events": ["NCT2|Результаты"], "url": "", "synonyms": ["betanib"]},
           "gammanib": {"score": 61, "track": "Лицензия", "areas": ["Онкология"],
                        "events": ["NCT3|Новый протокол / новое исследование"], "url": "",
                        "synonyms": ["gammanib"]},
           "quietnib": {"score": 10, "track": "Дженерик", "areas": [], "events": [],
                        "url": "", "synonyms": ["quietnib"]}}
    ch = digest.changes(old, new, min_score=40, min_change=5)
    assert [i["name"] for i in ch["new"]] == ["gammanib"]       # quietnib ниже порога
    assert [i["name"] for i in ch["alerts"]] == ["alphanib"]
    assert [i["name"] for i in ch["up"]] == ["betanib"]
    text = digest.format_message(ch, total=4, sources={"ctgov": {"status": "ok"}})
    assert "Тревожные сигналы" in text and "отзыв исследования (NCT1)" in text


def test_no_message_when_nothing_changed():
    state = {"a": {"score": 50, "track": "Лицензия", "areas": [], "events": [], "url": "",
                   "synonyms": ["a"]}}
    ch = digest.changes(state, state)
    assert digest.format_message(ch, total=1, sources={}) is None


def test_telegram_split_and_send(monkeypatch):
    long_text = "\n".join(f"строка {i} " + "x" * 80 for i in range(120))
    parts = telegram.split_message(long_text)
    assert len(parts) > 1 and all(len(p) <= telegram.LIMIT for p in parts)
    sent = []
    monkeypatch.setattr(telegram.requests, "post", lambda url, timeout, json:
                        sent.append(json) or SimpleNamespace(ok=True, status_code=200, text=""))
    n = telegram.send(long_text, token="T", chats=["1", "2"])
    assert n == 2 * len(parts) and {s["chat_id"] for s in sent} == {"1", "2"}


def test_monitor_first_run_then_changes(monkeypatch, capsys):
    """Два запуска мониторинга подряд с подменённым сбором: второй замечает отзыв исследования."""
    import monitor
    runs = [[ct_study("NCT90000095", "Watchinib", conditions=["Breast Cancer"])],
            [ct_study("NCT90000095", "Watchinib", conditions=["Breast Cancer"],
                      status="WITHDRAWN")]]

    def fake_collect(start, end, **kw):
        s = snap(runs.pop(0))
        s["meta"]["sources"] = {"ctgov": {"status": "ok", "n": 1}}
        return s
    monkeypatch.setattr(snapshots, "collect", fake_collect)
    monkeypatch.setattr(sys, "argv", ["monitor.py", "--enrich", "0", "--min-score", "0",
                                      "--save-every", "0"])
    assert monitor.main() == 0
    assert "Радар молекул запущен" in capsys.readouterr().out
    assert monitor.main() == 0
    out = capsys.readouterr().out
    assert "Тревожные сигналы" in out and "watchinib" in out
    assert len(list(snapshots.SNAPSHOT_DIR.glob("srez_auto_*.json.gz"))) == 2


def test_format_top_sends_current_leaders():
    from radar import digest
    state = {"A": {"score": 50, "track": "Лицензия", "areas": [], "url": "", "hidden": False},
             "B": {"score": 80, "track": "Дженерик", "areas": ["Онкология"], "url": "", "hidden": False},
             "C": {"score": 90, "track": "Лицензия", "areas": [], "url": "", "hidden": True}}
    text = digest.format_top(state, n=2, total=3)
    assert "1. ✴️ <b>B</b> — 80, перспективно" in text and "2. 🔸 <b>A</b>" in text
    assert "<b>C</b>" not in text and "Шкала: ✅ 90–100" in text


def test_badge_bounds():
    from radar import digest
    assert [digest.badge(s)[0] for s in (95, 90, 89.9, 70, 55, 10)] == ["✅", "✅", "✴️", "✴️", "🔸", "⚪"]
