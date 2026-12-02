"""Карточка препарата — одностраничная сводка в формате, который дала компания (пример «Ралинепаг»).

17 пунктов в пяти разделах. Откуда что берётся:
  • текст пунктов 1–6, 8, 14а–14в, нозология и патент — данные досье (ключи C.* в оценках,
    по умолчанию — data_import/cards.csv), у каждой строки источник и статус;
  • воронка 7–12, цена 13, пиковые продажи 15 и жизненный цикл 16 — расчёт той же помесячной
    модели выручки, что на вкладке «Расчёт по РФ» (ключи R.*), без отдельных чисел;
  • заключение 17 — правило решения радара (radar/decision.py).
Пустое поле не выдумывается: строка получает статус «нет данных».
"""
from __future__ import annotations

import csv
import html
import io
from dataclasses import replace
from datetime import date
from pathlib import Path

from .names import clean_name
from .revenue import SCENARIOS, Assumptions, year_total

ROOT = Path(__file__).resolve().parent.parent
CARDS_CSV = ROOT / "data_import" / "cards.csv"
IMPORTED = {"HMPL-306": "hmpl306", "9MW2821": "9mw2821", "dalpiciclib": "dalpiciclib"}

KIND_RU = {"FACT": "факт", "ESTIMATE": "оценка команды", "CALC": "расчёт модели",
           "FORECAST": "допущение", "GAP": "нет данных", "AI": "ИИ, не проверено",
           "PROXY": "косвенные данные", "EXPERT": "оценка эксперта"}

SECTIONS = [
    ("1–3. Механизм, эффективность, конкуренты", [
        ("1", "Преимущество МоД", "moa"),
        ("2", "Преимущество эффективности", "efficacy"),
        ("3", "Конкуренты / разработчики", "competitors")]),
    ("4–6. Особенности производства в России", [
        ("4", "Доступность субстанции", "substance"),
        ("5", "Особенности формуляции", "formulation"),
        ("6", "Особенности производства", "production")]),
    ("7–12. Воронка пациентов (РФ)", [
        ("7", "Пул пациентов нозологии (молекула), пик", "pool"),
        ("8", "Расчётное конкурентное окружение", "competition"),
        ("9", "Доля нашего препарата (пик, базовый)", "share"),
        ("10", "Наши пациенты на пике (базовый)", "our_patients"),
        ("11", "Упаковок на пациента в год", "packs_per_patient"),
        ("12", "Упаковок в год на пике (базовый)", "packs_peak")]),
    ("13–16. Цена, статусы, каналы, продажи, жизненный цикл", [
        ("13", "Справедливая цена, RUB/уп.", "price"),
        ("14а", "Орфанный перечень", "orphan"),
        ("14б", "ЖНВЛП", "zhnvlp"),
        ("14в", "Каналы закупок", "channels"),
        ("15", "Диапазон пиковых продаж, млн RUB", "peak_sales"),
        ("16", "Жизненный цикл", "lifecycle")]),
]
NUMERIC = {"pool", "share", "our_patients", "packs_per_patient", "packs_peak", "price"}
REC_COLOR = {"take": "#1F7A3A", "option": "#1F4E8C", "watch": "#B26B00", "stop": "#C00000",
             "data": "#B26B00"}


# ------------------------------------------------------------------ данные
def _num(x) -> float | None:
    try:
        return float(str(x).replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError):
        return None


def load_defaults(path: Path = CARDS_CSV) -> dict[str, dict[str, dict]]:
    """data_import/cards.csv → {молекула: {ключ: {value, source, kind}}}."""
    out: dict[str, dict[str, dict]] = {}
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.setdefault(r["molecule"], {})[r["key"]] = {
                "value": r["value"], "source": r.get("source", ""), "kind": r.get("kind", "")}
    return out


def _imported_rows(slug: str) -> dict[str, dict]:
    p = ROOT / "data_import" / f"{slug}_evidence.csv"
    if not p.exists():
        return {}
    with p.open(encoding="utf-8") as f:
        return {r["key"]: {"value": r["value"], "source": r.get("source", ""),
                           "kind": r.get("kind", "")} for r in csv.DictReader(f)}


def _names(mol: dict) -> set[str]:
    raw = set(mol.get("synonyms", [])) | {mol.get("molecule", ""), mol.get("display", "")}
    return {n for n in raw if n} | {clean_name(n) for n in raw if n}


def rows_for(mol: dict, store: dict | None = None,
             defaults: dict[str, dict[str, dict]] | None = None) -> dict[str, dict]:
    """Строки C.* и R.* для молекулы: сохранённые оценки важнее значений по умолчанию."""
    defaults = load_defaults() if defaults is None else defaults
    names = _names(mol)
    rows: dict[str, dict] = {}
    for key, slug in IMPORTED.items():
        if key in names or clean_name(key) in names:
            rows.update({k: v for k, v in _imported_rows(slug).items() if k.startswith("R.")})
    for key, vals in defaults.items():
        if key in names or clean_name(key) in names:
            rows.update(vals)
    for k, v in (store or {}).items():
        if (k.startswith("C.") or k.startswith("R.")) and str(v.get("value", "")).strip():
            rows[k] = v
    return rows


# ------------------------------------------------------------------ расчёт
def assumptions(rows: dict) -> tuple[Assumptions, int] | None:
    g = lambda k: _num(rows.get(f"R.{k}", {}).get("value"))  # noqa: E731
    need = [g("patients"), g("price"), g("launch_year"), g("window_end")]
    if any(v is None for v in need):
        return None
    a = Assumptions(new_patients_year=g("patients"),
                    access=g("access") if g("access") is not None else 0.6,
                    share=g("share") if g("share") is not None else 0.2,
                    monthly_retention=g("retention") if g("retention") is not None else 0.85,
                    max_months=int(g("max_months") or 24), packs_per_month=g("packs") or 1.0,
                    price_rub=g("price"), launch_year=int(g("launch_year")),
                    launch_month=int(g("launch_month") or 1))
    return a, int(g("window_end"))


def _peak(a: Assumptions, window_end: int) -> tuple[int, dict]:
    years = range(a.launch_year, max(window_end, a.launch_year) + 1)
    totals = {y: year_total(replace(a, year=y)) for y in years}
    best = max(years, key=lambda y: (round(totals[y]["revenue_rub"]), -y))
    return best, totals


def funnel(rows: dict) -> dict | None:
    """Пункты 7, 9–13, 15, 16 из модели выручки. None — расчёта по РФ нет."""
    got = assumptions(rows)
    if not got:
        return None
    a, window_end = got
    started = a.new_patients_year * a.access * a.share
    peak_year, totals = _peak(a, window_end)
    peak = totals[peak_year]
    plateau = next(y for y in sorted(totals) if totals[y]["revenue_rub"] >= 0.99 * peak["revenue_rub"])
    scen = {}
    for name, s in SCENARIOS.items():
        sa = replace(a, price_rub=a.price_rub * s["price"], share=min(1.0, a.share * s["share"]),
                     launch_year=a.launch_year + s["launch_shift"])
        y, t = _peak(sa, window_end)
        scen[name] = t[y]["revenue_rub"]
    packs = peak["revenue_rub"] / a.price_rub if a.price_rub else 0.0   # без округления по месяцам
    on_therapy = packs / (12 * a.packs_per_month) if a.packs_per_month else 0.0
    return {"pool": a.new_patients_year, "access": a.access, "share": a.share,
            "started": started, "packs_peak": packs, "on_therapy": on_therapy,
            "packs_per_patient": packs / on_therapy if on_therapy else 0.0,
            "price": a.price_rub, "peak_year": peak_year, "plateau_year": plateau,
            "launch_year": a.launch_year, "window_end": window_end,
            "revenue_peak": peak["revenue_rub"], "scenarios": scen}


def fmt_int(x: float) -> str:
    return f"{round(x):,}".replace(",", " ")


def fmt_num(x: float, nd: int = 1) -> str:
    return f"{x:.{nd}f}".replace(".", ",")


def _mln(x: float) -> str:
    return fmt_int(x / 1e6)


# ------------------------------------------------------------------ карточка
def build(mol: dict, store: dict | None = None, evaluation: dict | None = None,
          defaults: dict | None = None, today: date | None = None) -> dict:
    rows = rows_for(mol, store, defaults)
    f = funnel(rows)
    manual = mol.get("manual", {}) or {}
    name_default = mol.get("display") or mol.get("molecule") or "—"

    def text(key: str, fallback: str = "", src: str = "") -> dict:
        r = rows.get(f"C.{key}")
        if r and str(r.get("value", "")).strip():
            return {"value": r["value"], "source": r.get("source", ""), "kind": r.get("kind", "") or "ESTIMATE"}
        if fallback:
            return {"value": fallback, "source": src, "kind": "FACT"}
        return {"value": "нет данных", "source": "заполнить в досье или запросить ИИ-агента",
                "kind": "GAP"}

    def calc(value: str, note: str) -> dict:
        return {"value": value, "source": note, "kind": "CALC"}

    rf_alt = manual.get("rf_alternatives", {})
    rf_alt_v = rf_alt.get("value") if isinstance(rf_alt, dict) else rf_alt
    vals: dict[str, dict] = {k: text(k) for k in
                             ("moa", "efficacy", "competitors", "substance", "formulation",
                              "production", "orphan", "zhnvlp", "channels")}
    vals["competition"] = text("competition",
                               f"альтернатив в РФ: {rf_alt_v}" if rf_alt_v not in (None, "") else "",
                               "ручные данные радара")
    if f:
        model = "модель выручки (вкладка «Расчёт по РФ»)"
        vals["pool"] = calc(f"{fmt_int(f['pool'])} чел./год", "допущения досье: подходящие пациенты в год")
        vals["share"] = calc(f"{fmt_int(f['share'] * 100)}%",
                             f"доля назначений; доступ к терапии {fmt_int(f['access'] * 100)}%")
        vals["our_patients"] = calc(
            f"{fmt_int(f['on_therapy'])} чел.",
            f"в среднем на терапии одновременно; начинают {fmt_int(f['started'])} в год "
            f"(пул × доступ × доля), удержание по модели")
        vals["packs_per_patient"] = calc(fmt_num(f["packs_per_patient"], 0),
                                         "упаковок на пациента на терапии за год")
        vals["packs_peak"] = calc(f"{fmt_int(f['packs_peak'])} уп.", f"{model}, {f['peak_year']} г.")
        vals["price"] = calc(f"{fmt_int(f['price'])} RUB", "допущение досье; упаковка — 28 дней")
        sc = f["scenarios"]
        vals["peak_sales"] = calc(
            f"{_mln(sc['Низкий'])} – {_mln(sc['Базовый'])} – {_mln(sc['Высокий'])} "
            "(пессим./базовый/оптим.)", "пиковый год каждого сценария, " + model)
        grow = f["plateau_year"] - f["launch_year"]
        flat = f["window_end"] - f["plateau_year"] + 1
        vals["lifecycle"] = calc(
            f"Вывод {grow} г. ({f['launch_year']}–{f['plateau_year'] - 1}) → плато {flat} г. "
            f"({f['plateau_year']}–{f['window_end']}) → снижение после окна расчёта не моделируется",
            model)
    else:
        for k in ("pool", "share", "our_patients", "packs_per_patient", "packs_peak", "price",
                  "peak_sales", "lifecycle"):
            vals[k] = {"value": "нет расчёта", "source": "заполнить вкладку «Расчёт по РФ»",
                       "kind": "GAP"}

    dec = (evaluation or {}).get("decision")
    summary = rows.get("C.summary", {}).get("value", "")
    if dec:
        rec, kind, why = dec["action"], dec["kind"], dec.get("why", "")
    else:
        rec, kind, why = "нужна оценка P и D в досье", "data", ""
    sections = [{"title": t, "rows": [{"n": n, "label": lab, "key": k, "numeric": k in NUMERIC,
                                       **vals[k]} for n, lab, k in items]}
                for t, items in SECTIONS]
    start = str(f["launch_year"]) if f else "нет данных"
    return {
        "title": "КАРТОЧКА ПРЕПАРАТА",
        "name": text("name", name_default)["value"],
        "molecule": name_default,
        "nosology": text("nosology")["value"],
        "start": start,
        "patent": text("patent")["value"],
        "sections": sections,
        "conclusion": {"summary": summary, "recommendation": rec, "kind": kind, "why": why},
        "score": mol.get("score"), "track": mol.get("best_track_name", ""),
        "date": (today or date.today()).strftime("%d.%m.%Y"),
    }


# ------------------------------------------------------------------ вывод
def source_line(r: dict) -> str:
    kind = KIND_RU.get(r["kind"], r["kind"])
    src = str(r.get("source") or "")
    return kind if not src or src == kind else f"{kind} · {src}"


def to_text(card: dict) -> str:
    """Сообщение Telegram (HTML-разметка)."""
    e = html.escape
    lines = [f"🗂 <b>{e(card['title'])}</b>", f"<b>{e(card['name'])}</b>",
             f"Нозология: {e(card['nosology'])} | Старт продаж в РФ: {e(card['start'])}",
             f"Патент: {e(card['patent'])}"]
    for s in card["sections"]:
        lines.append(f"\n<b>{e(s['title'])}</b>")
        for r in s["rows"]:
            mark = " ⚠️" if r["kind"] == "GAP" else ""
            lines.append(f"{e(r['n'])}) {e(r['label'])}: {e(str(r['value']))}{mark}")
    c = card["conclusion"]
    lines.append("\n<b>17. Итоговое заключение</b>")
    if c["summary"]:
        lines.append(e(c["summary"]))
    lines.append(f"<b>Рекомендация: {e(c['recommendation'])}</b>"
                 + (f" — {e(c['why'])}" if c["why"] else ""))
    lines.append(f"\n<i>Радар молекул · {e(card['date'])}. ⚠️ — нет данных.</i>")
    return "\n".join(lines)


CSS = """
<style>
.card{font-family:'Times New Roman',Georgia,serif;color:#1d2b36;border:1px solid #c9d3da;
  background:#fff;max-width:1050px}
.card .t{font-size:1.7rem;font-weight:700;letter-spacing:.02em;padding:10px 14px 4px;
  border-bottom:3px solid #1f4e5f}
.card .nm{background:#2c6e7f;color:#fff;font-size:1.25rem;font-weight:700;padding:6px 14px}
.card .sub{font-weight:700;padding:5px 14px;background:#eef2f4}
.card .pat{color:#5b6b76;font-size:.9rem;padding:2px 14px 8px;background:#eef2f4}
.card .sec{background:#1f4e5f;color:#fff;font-weight:700;padding:4px 14px}
.card table{width:100%;border-collapse:collapse}
.card td{border-bottom:1px solid #e3e8ec;padding:5px 14px;vertical-align:top;font-size:.95rem}
.card td.l{width:30%;font-weight:700;background:#f6f8f9}
.card td.v.num{text-align:right;font-weight:700}
.card .src{display:block;color:#7a8892;font-size:.78rem;font-weight:400;font-family:Inter,Arial,sans-serif}
.card .gap{color:#b26b00}
.card .fin{padding:8px 14px 12px;font-weight:700}
</style>"""


def to_html(card: dict) -> str:
    e = html.escape
    out = [CSS, '<div class="card">', f'<div class="t">{e(card["title"])}</div>',
           f'<div class="nm">{e(card["name"])}</div>',
           f'<div class="sub">Нозология: {e(card["nosology"])} | Старт продаж в РФ: {e(card["start"])}</div>',
           f'<div class="pat">Патент: {e(card["patent"])}</div>']
    for s in card["sections"]:
        out.append(f'<div class="sec">{e(s["title"])}</div><table>')
        for r in s["rows"]:
            cls = "v num" if r["numeric"] and r["kind"] != "GAP" else "v"
            gap = " gap" if r["kind"] == "GAP" else ""
            src = source_line(r)
            out.append(f'<tr><td class="l">{e(r["n"])}) {e(r["label"])}</td>'
                       f'<td class="{cls}{gap}">{e(str(r["value"]))}<span class="src">{e(src)}</span></td></tr>')
        out.append("</table>")
    c = card["conclusion"]
    color = REC_COLOR.get(c["kind"], "#B26B00")
    out.append('<div class="sec">17. Итоговое заключение</div>')
    out.append(f'<div class="fin">{e(c["summary"])} <span style="color:{color}">Рекомендация — '
               f'{e(c["recommendation"])}!</span>'
               + (f'<span class="src">{e(c["why"])} · правило решения радара</span>' if c["why"] else "")
               + "</div></div>")
    return "".join(out)


def to_xlsx(card: dict) -> bytes:
    """Excel в раскладке примера компании: две колонки + колонка «Источник · статус»."""
    from openpyxl import Workbook
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "Карточка"
    ws.sheet_view.showGridLines = False
    for col, w in zip("ABC", (42, 78, 34)):
        ws.column_dimensions[col].width = w
    serif = "Times New Roman"
    teal, dark, light = "2C6E7F", "1F4E5F", "EEF2F4"
    thin = Side(style="thin", color="C9D3DA")
    wrap = Alignment(wrap_text=True, vertical="top")

    def band(row: int, text, fill: str, color: str = "FFFFFF", size: int = 12, bold: bool = True):
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=3)
        c = ws.cell(row=row, column=1, value=text)
        c.font = Font(name=serif, size=size, bold=bold, color=color)
        c.alignment = Alignment(wrap_text=True, vertical="center")
        for col in range(1, 4):
            ws.cell(row=row, column=col).fill = PatternFill("solid", fgColor=fill)

    r = 1
    ws.merge_cells("A1:C1")
    ws["A1"] = card["title"]
    ws["A1"].font = Font(name=serif, size=20, bold=True, color="1D2B36")
    ws["A1"].border = Border(bottom=Side(style="thick", color=dark))
    ws.row_dimensions[1].height = 30
    band(2, card["name"], teal, size=15)
    band(3, f"Нозология: {card['nosology']} | Старт продаж в РФ: {card['start']}", light, "1D2B36", 11)
    band(4, f"Патент: {card['patent']}", light, "5B6B76", 10, bold=False)
    ws.row_dimensions[3].height = 30
    r = 5
    for s in card["sections"]:
        band(r, s["title"], dark)
        r += 1
        for row in s["rows"]:
            a = ws.cell(row=r, column=1, value=f"{row['n']}) {row['label']}")
            a.font = Font(name=serif, size=11, bold=True)
            a.fill = PatternFill("solid", fgColor="F6F8F9")
            b = ws.cell(row=r, column=2, value=str(row["value"]))
            b.font = Font(name=serif, size=11, bold=row["numeric"],
                          color="B26B00" if row["kind"] == "GAP" else "1D2B36")
            b.alignment = Alignment(wrap_text=True, vertical="top",
                                    horizontal="right" if row["numeric"] and row["kind"] != "GAP" else "left")
            src = source_line(row)
            c = ws.cell(row=r, column=3, value=src)
            c.font = Font(name="Arial", size=8, color="7A8892")
            for col in (1, 2, 3):
                ws.cell(row=r, column=col).border = Border(bottom=thin)
                if col != 2:
                    ws.cell(row=r, column=col).alignment = wrap
            lines = max(1 + len(str(row["value"])) // 68, 1 + len(src) // 36)
            ws.row_dimensions[r].height = max(18, 14.5 * lines)
            r += 1
    band(r, "17. Итоговое заключение", dark)
    r += 1
    c = card["conclusion"]
    color = REC_COLOR.get(c["kind"], "#B26B00").lstrip("#")
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
    ws.cell(row=r, column=1).value = CellRichText(
        TextBlock(InlineFont(rFont=serif, sz=11, b=True), (c["summary"] + " ") if c["summary"] else ""),
        TextBlock(InlineFont(rFont=serif, sz=11, b=True, color=color),
                  f"Рекомендация — {c['recommendation']}!"))
    ws.cell(row=r, column=1).alignment = wrap
    ws.row_dimensions[r].height = 36
    if c["why"]:
        r += 1
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
        ws.cell(row=r, column=1, value=f"Основание: {c['why']} (правило решения радара)").font = \
            Font(name="Arial", size=8, color="7A8892")
    r += 2
    ws.cell(row=r, column=1, value=f"Радар перспективных лекарственных молекул · {card['date']}").font = \
        Font(name="Arial", size=8, color="7A8892")
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToHeight = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def filename(card: dict) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in card["molecule"])
    return f"Карточка_{safe}.xlsx"
