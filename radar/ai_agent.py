"""ИИ-агент: сам ищет в интернете данные по ГРЛС, Японии и Китаю для препарата.

Раньше эти данные загружались вручную (выгрузки ГРЛС и WHO ICTRP). Теперь по каждому
препарату LLM с веб-поиском отвечает на фиксированный список вопросов:
  РФ (ГРЛС)  — зарегистрирован ли препарат; какие аналоги той же когорты зарегистрированы;
               входит ли в ЖНВЛП; в перечень редких (орфанных) заболеваний;
  Япония     — одобрение PMDA/MHLW; исследования в Японии (jRCT); японский партнёр;
  Китай      — одобрение NMPA; статус заявки и «прорывная терапия» CDE; исследования (CTR, ChiCTR);
  карточка   — кто производит субстанцию; лекарственная форма.

Правило «только достоверное»: у каждого факта ссылка на источник и дословная цитата. Радар
сам открывает страницу и проверяет, что цитата там есть. В карточку и расчёт факт попадает только
после того, как человек нажмёт «Принять». Найденное можно скачать в Excel или CSV.

Модель — YandexGPT в Yandex AI Studio: Responses API со встроенным веб-поиском по индексу Яндекса,
оплата в рублях. Настройки (Streamlit → Settings → Secrets, GitHub → Secrets или .env):
  YANDEX_API_KEY    — API-ключ сервисного аккаунта Yandex Cloud (роль ai.languageModels.user);
  YANDEX_FOLDER_ID  — идентификатор каталога Yandex Cloud;
  YANDEX_MODEL      — модель, по умолчанию yandexgpt.
Другая российская модель с тем же форматом запросов (Responses API + web_search) подключается
настройками RADAR_LLM_BASE_URL, RADAR_LLM_API_KEY, RADAR_LLM_MODEL. Без ключа раздел показывает
демо-данные, собранные заранее по тем же правилам (data_import/ai_demo/).

  python -m radar.ai_agent HMPL-306 --names ranosidenib     # один препарат
  python -m radar.ai_agent --top 5                          # топ-5 из мониторинга
"""
from __future__ import annotations

import csv
import html as html_mod
import io
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

import requests

from .names import clean_name

ROOT = Path(__file__).resolve().parent.parent
AI_DIR = ROOT / "data" / "ai"
DEMO_DIR = ROOT / "data_import" / "ai_demo"
DEFAULT_MODEL = "yandexgpt"
YANDEX_BASE = "https://ai.api.cloud.yandex.net/v1"
REGIONS = {"RU": "Россия (ГРЛС)", "JP": "Япония", "CN": "Китай", "GLOBAL": "Мир"}
TOPICS = {"registration": "регистрация", "analogues": "аналоги в стране", "reimbursement": "ЖНВЛП",
          "orphan": "орфанный перечень", "trials": "исследования", "status": "статус заявки",
          "partner": "партнёр", "substance": "субстанция", "formulation": "лекарственная форма",
          "other": "другое"}
CARD_FIELD = {"substance": "C.substance", "formulation": "C.formulation", "orphan": "C.orphan",
              "reimbursement": "C.zhnvlp", "analogues": "C.competition"}
CHECK_RU = {"found": "цитата найдена на странице", "close": "почти дословно",
            "missing": "цитата не найдена — проверить вручную",
            "unreachable": "страница недоступна — проверить вручную", "": "не проверялось"}

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["facts", "not_found"],
    "properties": {
        "facts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["region", "topic", "statement", "date", "source_url", "source_title",
                         "quote", "confidence"],
            "properties": {
                "region": {"type": "string", "enum": list(REGIONS)},
                "topic": {"type": "string", "enum": list(TOPICS)},
                "statement": {"type": "string"},
                "date": {"type": "string"},
                "source_url": {"type": "string"},
                "source_title": {"type": "string"},
                "quote": {"type": "string"},
                "confidence": {"type": "string", "enum": ["high", "medium", "low"]}}}},
        "not_found": {"type": "array", "items": {"type": "string"}}}}

PROMPT = """Ты — аналитик фармкомпании. Найди в интернете факты о препарате «{name}»
(другие названия: {names}). Нужны только проверяемые факты с источником.

Вопросы:
1. Россия (ГРЛС, grls.rosminzdrav.ru; допустимы vidal.ru, rlsnet.ru, сайты Минздрава):
   а) зарегистрирован ли препарат в РФ (номер РУ, дата, владелец);
   б) какие препараты для той же болезни и линии терапии зарегистрированы в РФ;
   в) входит ли МНН в перечень ЖНВЛП; г) входит ли болезнь в перечень редких (орфанных) заболеваний Минздрава.
2. Япония: одобрение PMDA/MHLW (дата, показание, торговое название); исследования в Японии (jRCT, ClinicalTrials.gov); японский партнёр.
3. Китай: одобрение NMPA (дата, показание, торговое название); заявка NDA/BLA, приоритетное рассмотрение,
   «прорывная терапия» CDE; исследования в Китае (CTR, ChiCTR).
4. Производство: кто производит субстанцию (API), лекарственная форма.

Правила:
- Каждый факт — отдельная запись; statement — по-русски, одно предложение с цифрами и датами.
- source_url — прямая ссылка на страницу, где это написано; quote — ДОСЛОВНАЯ фраза с этой
  страницы на языке страницы, не длиннее 25 слов.
- Предпочитай официальные источники: регуляторы, реестры, сайты компаний, рецензируемые журналы.
- Не выдумывай. Если не нашёл — запиши вопрос в not_found. Отсутствие в реестре — факт,
  только если есть страница поиска или документ, где это видно; иначе это not_found.
- date — дата события в формате ГГГГ-ММ-ДД или пустая строка.
Верни только JSON по схеме."""


# ------------------------------------------------------------------ настройки
def _setting(name: str) -> str:
    v = os.environ.get(name, "")
    if not v:
        try:                                         # Streamlit Cloud: Settings → Secrets
            import streamlit as st
            v = str(st.secrets.get(name, ""))
        except Exception:
            v = ""
    return v.strip()


def config() -> dict:
    """YandexGPT (Yandex AI Studio) по умолчанию; иначе — совместимый сервис из RADAR_LLM_*."""
    from .telegram import load_env
    load_env()
    if _setting("YANDEX_API_KEY"):
        folder = _setting("YANDEX_FOLDER_ID")
        model = _setting("YANDEX_MODEL") or DEFAULT_MODEL
        return {"provider": "YandexGPT", "key": _setting("YANDEX_API_KEY"), "base": YANDEX_BASE,
                "folder": folder, "model": model if model.startswith("gpt://") else f"gpt://{folder}/{model}"}
    return {"provider": "совместимый сервис", "key": _setting("RADAR_LLM_API_KEY"),
            "base": (_setting("RADAR_LLM_BASE_URL") or YANDEX_BASE).rstrip("/"), "folder": "",
            "model": _setting("RADAR_LLM_MODEL") or DEFAULT_MODEL}


def label() -> str:
    c = config()
    return f"{c['provider']} · {c['model'].split('/')[-1] if c['model'] else ''}"


def enabled() -> bool:
    return bool(config()["key"])


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9а-яё]+", "-", name.lower()).strip("-") or "molecule"


# ------------------------------------------------------------------ запрос к LLM
def ask(name: str, names: list[str], cfg: dict | None = None, session=None,
        timeout: int = 300) -> dict:
    """Один запрос Responses API с веб-поиском и строгой JSON-схемой ответа."""
    cfg = cfg or config()
    if not cfg["key"]:
        raise RuntimeError("Не задан ключ ИИ-агента (YANDEX_API_KEY)")
    http = session or requests
    body = {"model": cfg["model"], "tools": [{"type": "web_search", "search_context_size": "high"}],
            "input": PROMPT.format(name=name, names=", ".join(names) or name),
            "text": {"format": {"type": "json_schema", "name": "radar_facts",
                                "schema": SCHEMA, "strict": True}}}
    headers = {"Authorization": f"Bearer {cfg['key']}", "Content-Type": "application/json"}
    if cfg.get("folder"):
        headers["x-project"] = cfg["folder"]          # Yandex AI Studio: каталог Yandex Cloud
    r = http.post(f"{cfg['base']}/responses", json=body, timeout=timeout, headers=headers)
    if r.status_code == 400 and ("format" in r.text or "schema" in r.text):
        body.pop("text")              # модель или шлюз без строгой схемы: JSON просим в тексте
        r = http.post(f"{cfg['base']}/responses", json=body, timeout=timeout, headers=headers)
    if r.status_code >= 400:
        raise RuntimeError(f"LLM ответил {r.status_code}: {r.text[:300]}")
    return parse_response(r.json())


def _host(url: str) -> str:
    """Хост ссылки без схемы и www: Yandex отдаёт в ссылках только адрес сайта."""
    h = re.sub(r"^[a-z]+://", "", str(url).strip().lower()).split("/")[0]
    return h[4:] if h.startswith("www.") else h


def parse_response(resp: dict) -> dict:
    """Текст ответа (JSON) + ссылки, которые модель реально открывала (url_citation)."""
    text, cited = "", set()
    for item in resp.get("output", []):
        if item.get("type") != "message":
            continue
        for c in item.get("content", []):
            if c.get("type") == "output_text":
                text += c.get("text", "")
                for a in c.get("annotations", []):
                    if a.get("type") == "url_citation" and a.get("url"):
                        cited.add(a["url"])
    m = re.search(r"\{.*\}", text, re.S)
    data = json.loads(m.group(0)) if m else {"facts": [], "not_found": []}
    data.setdefault("facts", [])
    data.setdefault("not_found", [])
    hosts = {_host(u) for u in cited}
    for f in data["facts"]:
        f["cited"] = f.get("source_url") in cited or _host(f.get("source_url", "")) in hosts
    data["usage"] = resp.get("usage", {})
    return data


# ------------------------------------------------------------------ проверка цитат
def _norm(s: str) -> str:
    s = html_mod.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s).strip().lower()


def check_quote(url: str, quote: str, session=None, timeout: int = 20) -> str:
    """found / close / missing / unreachable — есть ли цитата на странице источника."""
    if not url or not quote:
        return "missing"
    http = session or requests
    try:
        r = http.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (radar-molecules)"})
        if r.status_code >= 400:
            return "unreachable"
        page = _norm(r.text)
    except Exception:
        return "unreachable"
    q = _norm(quote)
    if q and q in page:
        return "found"
    words = [w for w in re.findall(r"\w+", q) if len(w) > 2]
    if words and sum(w in page for w in words) / len(words) >= 0.8:
        return "close"
    return "missing"


# ------------------------------------------------------------------ запуск и хранение
def run(name: str, names: list[str] | None = None, *, cfg: dict | None = None, session=None,
        verify: bool = True, save: bool = True) -> dict:
    names = sorted({n for n in (names or []) + [name] if n})
    data = ask(name, names, cfg, session)
    for f in data["facts"]:
        f["check"] = check_quote(f.get("source_url", ""), f.get("quote", ""), session) if verify else ""
        f["accepted"] = False
    rec = {"molecule": name, "names": names, "mode": "live", "model": (cfg or config())["model"],
           "run_at": datetime.now().strftime("%Y-%m-%d %H:%M"), **data}
    rec["model"] = f"{(cfg or config())['provider']} · {rec['model'].split('/')[-1]}"
    if save:
        save_result(rec)
    return rec


def save_result(rec: dict) -> Path:
    AI_DIR.mkdir(parents=True, exist_ok=True)
    p = AI_DIR / f"{slug(rec['molecule'])}.json"
    text = json.dumps(rec, ensure_ascii=False, indent=1)
    p.write_text(text, encoding="utf-8")
    try:                                              # в облаке — сразу в репозиторий
        from . import github_sync
        if github_sync.enabled():
            github_sync.put_file(f"data/ai/{p.name}", text, f"ИИ-агент: {rec['molecule']}")
    except Exception as e:
        print(f"ИИ-находки не записаны в GitHub: {e}", flush=True)
    return p


def _all_names(mol: dict) -> set[str]:
    raw = set(mol.get("synonyms", [])) | {mol.get("display", ""), mol.get("molecule", "")}
    return {n for n in raw if n} | {clean_name(n) for n in raw if n}


def load_for(mol: dict) -> dict | None:
    """Последние находки по препарату: свои (data/ai) важнее демо (data_import/ai_demo)."""
    names = _all_names(mol)
    for d in (AI_DIR, DEMO_DIR):
        if not d.exists():
            continue
        for p in sorted(d.glob("*.json")):
            rec = json.loads(p.read_text(encoding="utf-8"))
            if names & ({rec["molecule"], clean_name(rec["molecule"])} |
                        {clean_name(n) for n in rec.get("names", [])} | set(rec.get("names", []))):
                return rec
    return None


def all_results() -> list[dict]:
    out, seen = [], set()
    for d in (AI_DIR, DEMO_DIR):
        if d.exists():
            for p in sorted(d.glob("*.json")):
                rec = json.loads(p.read_text(encoding="utf-8"))
                if rec["molecule"] not in seen:
                    seen.add(rec["molecule"])
                    out.append(rec)
    return out


def accept(rec: dict, indexes: list[int], who: str = "команда") -> dict[str, dict]:
    """Человек подтвердил факты: отметить их и вернуть строки для карточки (C.*)."""
    rows: dict[str, list[str]] = {}
    srcs: dict[str, list[str]] = {}
    for i in indexes:
        f = rec["facts"][i]
        f["accepted"] = True
        f["accepted_by"] = who
        f["accepted_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        key = CARD_FIELD.get(f["topic"])
        if key:
            rows.setdefault(key, []).append(f["statement"])
            srcs.setdefault(key, []).append(f.get("source_url", ""))
    return {k: {"value": " ".join(v), "source": "ИИ-агент, подтвердил(а) " + who + ": " +
                "; ".join(s for s in srcs[k] if s), "kind": "EXPERT"} for k, v in rows.items()}


# ------------------------------------------------------------------ выгрузки
COLUMNS = [("molecule", "Препарат"), ("region", "Регион"), ("topic", "Тема"),
           ("statement", "Факт"), ("date", "Дата"), ("source_title", "Источник"),
           ("source_url", "Ссылка"), ("quote", "Цитата"), ("check", "Проверка цитаты"),
           ("confidence", "Уверенность модели"), ("accepted", "Принят человеком"),
           ("mode", "Режим"), ("run_at", "Когда собрано")]


def table(recs: list[dict]) -> list[dict]:
    rows = []
    for rec in recs:
        for f in rec.get("facts", []):
            rows.append({"molecule": rec["molecule"], "region": REGIONS.get(f["region"], f["region"]),
                         "topic": TOPICS.get(f["topic"], f["topic"]), "statement": f["statement"],
                         "date": f.get("date", ""), "source_title": f.get("source_title", ""),
                         "source_url": f.get("source_url", ""), "quote": f.get("quote", ""),
                         "check": CHECK_RU.get(f.get("check", ""), f.get("check", "")),
                         "confidence": f.get("confidence", ""),
                         "accepted": "да" if f.get("accepted") else "нет",
                         "mode": "демо" if rec.get("mode") == "demo" else "ИИ-агент",
                         "run_at": rec.get("run_at", "")})
        for q in rec.get("not_found", []):
            rows.append({"molecule": rec["molecule"], "region": "", "topic": "не найдено",
                         "statement": q, "date": "", "source_title": "", "source_url": "",
                         "quote": "", "check": "", "confidence": "", "accepted": "",
                         "mode": "демо" if rec.get("mode") == "demo" else "ИИ-агент",
                         "run_at": rec.get("run_at", "")})
    return rows


def to_csv(recs: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([ru for _, ru in COLUMNS])
    for r in table(recs):
        w.writerow([r[k] for k, _ in COLUMNS])
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(recs: list[dict]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "ИИ-находки"
    ws.append([ru for _, ru in COLUMNS])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E5F")
    for r in table(recs):
        ws.append([r[k] for k, _ in COLUMNS])
    widths = [16, 16, 16, 60, 11, 26, 40, 50, 26, 12, 12, 10, 16]
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
        url = row[6].value
        if url:
            row[6].hyperlink = url
            row[6].font = Font(color="1F4E8C", underline="single")
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _cli() -> int:
    import argparse
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name", nargs="?", help="препарат")
    p.add_argument("--names", default="", help="другие названия через запятую")
    p.add_argument("--top", type=int, default=0, help="топ-N из мониторинга")
    a = p.parse_args()
    if not enabled():
        print("Нет YANDEX_API_KEY — агент не запущен.")
        return 1
    targets = []
    if a.name:
        targets.append((a.name, [n.strip() for n in a.names.split(",") if n.strip()]))
    if a.top:
        from . import digest
        st = digest.load_state() or {}
        items = sorted(((k, v) for k, v in st.items() if not v.get("hidden")),
                       key=lambda kv: -kv[1]["score"])[:a.top]
        targets += [(k, v.get("synonyms", [])) for k, v in items]
    for name, names in targets:
        rec = run(name, names)
        print(f"{name}: фактов {len(rec['facts'])}, не найдено {len(rec['not_found'])}")
    return 0


if __name__ == "__main__":
    sys.exit(_cli())
