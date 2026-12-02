"""ИИ-агент: запрос к LLM с веб-поиском, проверка цитат, «принять», выгрузки; демо-данные; Orange Book."""
import io
import json
import zipfile

from openpyxl import load_workbook

from radar import ai_agent, refdata, snapshots

FACT = {"region": "CN", "topic": "registration", "statement": "Одобрен NMPA в 2022 г.",
        "date": "2022-01", "source_url": "https://example.org/a", "source_title": "NMPA",
        "quote": "approved the New Drug Application", "confidence": "high"}
RESP = {"output": [
    {"type": "web_search_call", "status": "completed"},
    {"type": "message", "content": [{"type": "output_text",
                                     "text": json.dumps({"facts": [FACT, {**FACT, "topic": "substance",
                                                                          "source_url": "https://x.org/b"}],
                                                         "not_found": ["Япония"]}),
                                     "annotations": [{"type": "url_citation",
                                                      "url": "https://example.org/a"}]}]}],
    "usage": {"input_tokens": 10}}


class Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._p, self.text = status, payload, text

    def json(self):
        return self._p


class Session:
    def __init__(self, page="", status=200, fail=False):
        self.page, self.status, self.fail, self.posts = page, status, fail, []

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append((url, json, headers))
        return Resp(200, RESP)

    def get(self, url, timeout=None, headers=None):
        if self.fail:
            raise OSError("нет сети")
        return Resp(self.status, text=self.page)


CFG = {"provider": "YandexGPT", "key": "AQVN-test", "model": "gpt://b1gfolder/yandexgpt",
       "base": "https://ai.api.cloud.yandex.net/v1", "folder": "b1gfolder"}


def test_request_uses_web_search_and_strict_schema():
    s = Session()
    data = ai_agent.ask("HMPL-306", ["ranosidenib"], CFG, s)
    url, body, headers = s.posts[0]
    assert url == "https://ai.api.cloud.yandex.net/v1/responses"
    assert body["tools"][0]["type"] == "web_search" and body["model"] == "gpt://b1gfolder/yandexgpt"
    assert headers["x-project"] == "b1gfolder"
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["strict"]
    assert headers["Authorization"] == "Bearer AQVN-test"
    assert "ranosidenib" in body["input"]
    assert data["facts"][0]["cited"] is True and data["facts"][1]["cited"] is False
    assert data["not_found"] == ["Япония"]


def test_quote_check_found_close_missing_unreachable():
    page = "<p>The NMPA approved the  New Drug Application for dalpiciclib.</p>"
    assert ai_agent.check_quote("u", "approved the New Drug Application", Session(page)) == "found"
    assert ai_agent.check_quote("u", "NMPA approved New Drug Application dalpiciclib",
                                Session(page)) == "close"
    assert ai_agent.check_quote("u", "rejected by FDA in Japan market", Session(page)) == "missing"
    assert ai_agent.check_quote("u", "x", Session(status=404)) == "unreachable"
    assert ai_agent.check_quote("u", "x", Session(fail=True)) == "unreachable"


def test_run_marks_checks_and_nothing_is_accepted_automatically():
    rec = ai_agent.run("HMPL-306", ["ranosidenib"], cfg=CFG,
                       session=Session("... approved the New Drug Application ..."), save=False)
    assert rec["mode"] == "live" and len(rec["facts"]) == 2
    assert all(f["check"] == "found" and f["accepted"] is False for f in rec["facts"])


def test_accept_maps_only_card_topics_and_records_who():
    rec = {"facts": [dict(FACT), {**FACT, "topic": "substance", "statement": "API у Hengrui"}]}
    rows = ai_agent.accept(rec, [0, 1], "Илья")
    assert list(rows) == ["C.substance"] and rows["C.substance"]["value"] == "API у Hengrui"
    assert "Илья" in rows["C.substance"]["source"] and rec["facts"][0]["accepted"] is True


def test_exports_have_russian_headers_and_links():
    rec = {"molecule": "X", "mode": "live", "run_at": "2026-12-02 20:00",
           "facts": [{**FACT, "check": "found", "accepted": False}], "not_found": ["Япония"]}
    ws = load_workbook(io.BytesIO(ai_agent.to_xlsx([rec]))).active
    assert ws["D1"].value == "Факт" and ws["G2"].hyperlink.target == "https://example.org/a"
    assert ws.max_row == 3                                   # факт + «не найдено»
    assert "Проверка цитаты" in ai_agent.to_csv([rec]).decode("utf-8-sig").splitlines()[0]


def test_demo_findings_follow_the_rules():
    recs = ai_agent.all_results()
    assert {r["molecule"] for r in recs} >= {"HMPL-306", "9MW2821", "dalpiciclib"}
    for rec in recs:
        for f in rec["facts"]:
            assert f["source_url"].startswith("https://") and f["quote"]
            assert len(f["quote"].split()) <= 25
            assert f["region"] in ai_agent.REGIONS and f["topic"] in ai_agent.TOPICS
            assert f["accepted"] is False
    assert ai_agent.load_for({"display": "Ранозидениб", "synonyms": ["ranosidenib"]})["molecule"] == "HMPL-306"


def test_orange_book_downloads_and_unpacks(tmp_path, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("EOBZIP_2026_11/patent.txt", "Appl_No~Patent_No\n1~2\n")
        z.writestr("EOBZIP_2026_11/products.txt", "Ingredient~Appl_No\nX~1\n")

    class S:
        def get(self, url, timeout=None, headers=None):
            r = Resp(200)
            r.content = buf.getvalue()
            r.raise_for_status = lambda: None
            return r
    monkeypatch.setattr(snapshots, "DATA_DIR", tmp_path)
    pat, prod = refdata.download_orange_book(session=S())
    assert pat.read_text().startswith("Appl_No") and refdata.orange_files() == (pat, prod)
    assert refdata.orange_age_days() < 1


def test_no_key_means_demo_mode_yandex_key_enables(monkeypatch):
    monkeypatch.delenv("YANDEX_API_KEY", raising=False)
    assert ai_agent.enabled() is False
    monkeypatch.setenv("YANDEX_API_KEY", "AQVN-x")
    monkeypatch.setenv("YANDEX_FOLDER_ID", "b1gabc")
    c = ai_agent.config()
    assert c["provider"] == "YandexGPT" and c["model"] == "gpt://b1gabc/yandexgpt"
    assert c["base"] == "https://ai.api.cloud.yandex.net/v1" and ai_agent.enabled()
    resp = {"output": [{"type": "message", "content": [{"type": "output_text",
            "text": json.dumps({"facts": [{**FACT, "source_url": "https://www.rbc.ru/news/1"}],
                                "not_found": []}),
            "annotations": [{"type": "url_citation", "url": "www.rbc.ru", "title": ""}]}]}]}
    assert ai_agent.parse_response(resp)["facts"][0]["cited"] is True
