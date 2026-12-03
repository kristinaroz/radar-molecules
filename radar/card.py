"""Карточка препарата — одностраничная сводка в формате, который дала компания (пример «Ралинепаг»).

17 пунктов в пяти разделах. Откуда что берётся:
  • текст пунктов 1–6, 8, 14а–14в, нозология и патент — данные досье (ключи C.* в оценках,
    по умолчанию — data_import/cards.csv), у каждой строки источник и статус;
  • воронка 7–12, цена 13, пиковые продажи 15 и жизненный цикл 16 — расчёт той же помесячной
    модели выручки, что на вкладке «Расчёт по РФ» (ключи R.*), без отдельных чисел;
  • заключение 17 — правило решения радара (radar/decision.py).
Пустое поле не выдумывается: строка получает статус «данных нет».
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
           "FORECAST": "допущение", "GAP": "данных нет", "AI": "ИИ, не проверено",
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
        return {"value": "данных нет", "source": "заполнить в досье или запросить ИИ-агента",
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
    start = str(f["launch_year"]) if f else "данных нет"
    return {
        "title": "КАРТОЧКА ПРЕПАРАТА",
        "name": text("name", name_default)["value"],
        "molecule": name_default,
        "nosology": text("nosology")["value"],
        "start": start,
        "patent": text("patent")["value"],
        "sections": sections,
        "conclusion": {"summary": summary, "recommendation": rec, "kind": kind, "why": why},
        "metrics": ({k: f[k] for k in ("pool", "access", "share", "started", "on_therapy",
                                         "packs_peak", "price", "peak_year", "launch_year")}
                    | {"scenarios": f["scenarios"]}) if f else None,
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
    lines.append(f"\n<i>Радар молекул · {e(card['date'])}. ⚠️ — данных нет.</i>")
    return "\n".join(lines)


# ------------------------------------------------------------------ фирменный вид
NAVY, BLUE, SKY, PALE, LINE, TEXT, MUTED = ("#0B2E59", "#1565C0", "#2E8BD8", "#EDF5FC", "#DCE8F3",
                                             "#2E3F52", "#56677A")
CHIP = {"FACT": ("#E6F2EA", "#1F5A30"), "CALC": ("#E3EEFA", "#1F4E8C"),
        "ESTIMATE": ("#FBF1E1", "#7A4E0A"), "FORECAST": ("#FBF1E1", "#7A4E0A"),
        "EXPERT": ("#EFEAFB", "#4B2E83"), "PROXY": ("#FBF1E1", "#7A4E0A"),
        "AI": ("#FDEBE7", "#8A2A12"), "GAP": ("#FFFFFF", "#B26B00")}
SECTION_NUM = ["01", "02", "03", "04"]


def _kpis(card: dict) -> list[tuple[str, str]]:
    m = card.get("metrics")
    peak = f"{_mln(m['scenarios']['Базовый'])} млн ₽" if m else "нет расчёта"
    rng = (f"{_mln(m['scenarios']['Низкий'])}–{_mln(m['scenarios']['Высокий'])} млн ₽ по сценариям"
           if m else "заполнить «Расчёт по РФ»")
    pat = card["patent"]
    return [("Старт продаж в РФ", card["start"], "допущение досье"),
            ("Пик продаж, базовый", peak, rng),
            ("Пациенты на пике", f"{fmt_int(m['on_therapy'])} чел." if m else "—",
             f"начинают {fmt_int(m['started'])} в год" if m else ""),
            ("Патент", pat.split(";")[0].split("(")[0].strip().replace("ориентир ", "≈ ")[:28] or "—", "")]


def _funnel_html(m: dict) -> str:
    steps = [("Пул нозологии в год", m["pool"]), ("Доступ к терапии", m["pool"] * m["access"]),
             ("Начинают наш препарат", m["started"]), ("На терапии одновременно", m["on_therapy"])]
    top = max(steps[0][1], 1)
    rows = []
    for i, (lab, v) in enumerate(steps):
        w = max(14.0, 100 * (v / top) ** 0.5)          # корень: малые ступени остаются видны
        shade = ["#CFE5F8", "#9CCBF2", "#4FA3E3", BLUE][i]
        fg = NAVY if i < 2 else "#FFFFFF"
        rows.append(f'<div class="fr"><div class="fl">{html.escape(lab)}</div><div class="ft">'
                    f'<div class="fb" style="width:{w:.0f}%;background:{shade};color:{fg}">'
                    f'{fmt_int(v)}</div></div></div>')
    sc = m["scenarios"]
    hi = max(sc.values()) or 1
    bars = "".join(
        f'<div class="sc"><div class="sv">{_mln(v)}</div><div class="sbar" style="height:{max(8, 70 * v / hi):.0f}px;'
        f'background:{c}"></div><div class="sn">{n}</div></div>'
        for (n, v), c in zip(sc.items(), ["#9CCBF2", BLUE, NAVY]))
    return (f'<div class="viz"><div class="funnel"><div class="vh">Воронка пациентов, РФ</div>{"".join(rows)}'
            f'<div class="vn">× {fmt_int(m["packs_peak"] / max(m["on_therapy"], 1e-9))} уп. на пациента в год = '
            f'{fmt_int(m["packs_peak"])} уп. × {fmt_int(m["price"])} ₽</div></div>'
            f'<div class="scen"><div class="vh">Пиковые продажи, млн ₽</div><div class="scs">{bars}</div></div></div>')


CSS = """
<style>
.ivv{font-family:Inter,Arial,sans-serif;color:#2E3F52;background:#F4F8FC;border-radius:22px;overflow:hidden;
  max-width:1100px;border:1px solid #DCE8F3}
.ivv .hd{background:#0B2E59;color:#fff;padding:22px 28px 20px;position:relative}
.ivv .hd .ey{font-size:.72rem;letter-spacing:.16em;text-transform:uppercase;color:#9CCBF2;font-weight:600}
.ivv .hd .nm{font-family:Lora,Georgia,serif;font-size:2rem;font-weight:700;line-height:1.15;margin-top:6px}
.ivv .hd .no{color:#CFE5F8;font-size:.95rem;margin-top:8px;max-width:78%}
.ivv .hd .br{position:absolute;right:28px;top:22px;text-align:right;font-size:.75rem;color:#9CCBF2}
.ivv .hd .br b{display:block;font-family:Lora,Georgia,serif;font-size:1rem;color:#fff}
.ivv .kp{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;padding:16px 20px 4px}
.ivv .k{background:#fff;border:1px solid #DCE8F3;border-radius:14px;padding:12px 14px}
.ivv .k .l{font-size:.7rem;text-transform:uppercase;letter-spacing:.08em;color:#56677A}
.ivv .k .v{font-family:Lora,Georgia,serif;font-size:1.35rem;font-weight:700;color:#0B2E59;margin-top:2px}
.ivv .k .s{font-size:.75rem;color:#56677A}
.ivv .viz{display:grid;grid-template-columns:2fr 1fr;gap:12px;padding:12px 20px 4px}
.ivv .funnel,.ivv .scen{background:#fff;border:1px solid #DCE8F3;border-radius:14px;padding:12px 16px}
.ivv .vh{font-size:.72rem;text-transform:uppercase;letter-spacing:.08em;color:#56677A;margin-bottom:8px}
.ivv .fr{display:grid;grid-template-columns:190px 1fr;align-items:center;gap:10px;margin:5px 0}
.ivv .fl{font-size:.82rem;color:#2E3F52}
.ivv .fb{border-radius:8px;padding:3px 10px;font-weight:700;font-size:.85rem;min-width:44px;box-sizing:border-box}
.ivv .vn{font-size:.78rem;color:#56677A;margin-top:8px}
.ivv .scs{display:flex;align-items:flex-end;justify-content:space-around;height:118px}
.ivv .sc{text-align:center;width:30%}
.ivv .sv{font-family:Lora,Georgia,serif;font-weight:700;color:#0B2E59;font-size:.95rem}
.ivv .sbar{border-radius:8px 8px 3px 3px;margin:3px auto 4px;width:70%}
.ivv .sn{font-size:.7rem;color:#56677A}
.ivv .sec{margin:14px 20px 0;background:#fff;border:1px solid #DCE8F3;border-radius:16px;overflow:hidden}
.ivv .st{display:flex;align-items:baseline;gap:10px;padding:12px 16px 8px;border-bottom:2px solid #2E8BD8}
.ivv .st .n{font-family:Lora,Georgia,serif;font-style:italic;color:#2E8BD8;font-weight:600}
.ivv .st .t{font-family:Lora,Georgia,serif;font-weight:700;color:#0B2E59;font-size:1.08rem}
.ivv .r{display:grid;grid-template-columns:44px 230px 1fr;gap:10px;padding:9px 16px;border-top:1px solid #EEF3F8}
.ivv .r:first-of-type{border-top:none}
.ivv .r .i{font-family:Inter,Arial,sans-serif;color:#2E8BD8;font-weight:700}
.ivv .r .lb{font-weight:600;color:#0B2E59;font-size:.9rem}
.ivv .r .vl{font-size:.92rem;line-height:1.45}
.ivv .r .vl.num{font-family:Lora,Georgia,serif;font-weight:700;color:#0B2E59;font-size:1.05rem}
.ivv .r .vl.gap{color:#B26B00}
.ivv .meta{display:block;margin-top:3px;font-size:.72rem;color:#7A8892;font-family:Inter,Arial,sans-serif;font-weight:400}
.ivv .chip{display:inline-block;border-radius:999px;padding:0 8px;font-size:.68rem;font-weight:600;margin-right:6px;
  border:1px solid transparent}
.ivv .fin{margin:12px 20px 0;border-radius:16px;padding:16px 20px;border:2px solid}
.ivv .fin .h{font-size:.72rem;text-transform:uppercase;letter-spacing:.1em;font-weight:600;opacity:.8}
.ivv .fin .d{font-family:Lora,Georgia,serif;font-size:1.3rem;font-weight:700;margin:4px 0}
.ivv .fin .w{font-size:.88rem}
.ivv .ft{padding:0 20px 16px;font-size:.72rem;color:#7A8892}
</style>"""

FIN_STYLE = {"take": ("#E6F2EA", "#1F5A30", "#7DB48F"), "option": ("#E3EEFA", "#0B2E59", "#2E8BD8"),
             "watch": ("#FBF1E1", "#6B4A0E", "#E0B566"), "stop": ("#F3F5F7", "#38434F", "#AEB9C4"),
             "data": ("#FBF1E1", "#6B4A0E", "#E0B566")}


def _chip(r: dict) -> str:
    bg, fg = CHIP.get(r["kind"], CHIP["ESTIMATE"])
    border = f"border-color:{fg}" if r["kind"] == "GAP" else ""
    return (f'<span class="chip" style="background:{bg};color:{fg};{border}">'
            f'{html.escape(KIND_RU.get(r["kind"], r["kind"]))}</span>')


def to_html(card: dict) -> str:
    """Карточка в фирменном стиле команды: тёмная шапка, ключевые цифры, воронка, разделы, решение."""
    e = html.escape
    out = [CSS, '<div class="ivv"><div class="hd"><div class="ey">Карточка препарата</div>',
           f'<div class="nm">{e(card["name"])}</div><div class="no">{e(card["nosology"])}</div>',
           '<div class="br"><b>Радар молекул</b>In Vitro Veritas · Изварино Фарма<br>'
           f'{e(card["date"])}</div></div><div class="kp">']
    for lab, v, sub in _kpis(card):
        out.append(f'<div class="k"><div class="l">{e(lab)}</div><div class="v">{e(v)}</div>'
                   f'<div class="s">{e(sub)}</div></div>')
    out.append("</div>")
    c = card["conclusion"]
    bg, fg, bd = FIN_STYLE.get(c["kind"], FIN_STYLE["data"])
    out.append(f'<div class="fin" style="background:{bg};color:{fg};border-color:{bd}">'
               f'<div class="h">17 · Итоговое заключение и рекомендация</div>'
               f'<div class="d">{e(c["recommendation"])}</div>'
               f'<div class="w">{e(c["summary"])}' + (f' <i>Основание: {e(c["why"])}.</i>' if c["why"] else "")
               + '</div></div>')
    if card.get("metrics"):
        out.append(_funnel_html(card["metrics"]))
    for num, s in zip(SECTION_NUM, card["sections"]):
        title = s["title"].split(". ", 1)[-1]
        out.append(f'<div class="sec"><div class="st"><span class="n">{num}</span><span class="t">'
                   f'{e(title)}</span><span class="meta" style="margin:0 0 0 auto">пункты '
                   f'{e(s["title"].split(". ")[0])}</span></div>')
        for r in s["rows"]:
            cls = "vl num" if r["numeric"] and r["kind"] != "GAP" else "vl gap" if r["kind"] == "GAP" else "vl"
            src = str(r.get("source") or "")
            out.append(f'<div class="r"><div class="i">{e(r["n"])}</div><div class="lb">{e(r["label"])}</div>'
                       f'<div class="{cls}">{e(str(r["value"]))}<span class="meta">{_chip(r)}'
                       f'{e(src) if src and src != KIND_RU.get(r["kind"]) else ""}</span></div></div>')
        out.append("</div>")
    out.append('<div class="ft">Статусы: факт — из источника; расчёт — модель «Расчёт по РФ»; '
               'оценка команды — допущение; данных нет — не заполняется догадкой.</div></div>')
    return "".join(out)


def to_xlsx(card: dict) -> bytes:
    """Excel в фирменном стиле команды: тёмная шапка, ключевые цифры, разделы с номерами, решение."""
    from openpyxl import Workbook
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "Карточка"
    ws.sheet_view.showGridLines = False
    for col, w in zip("ABCDE", (6, 36, 62, 30, 2)):
        ws.column_dimensions[col].width = w
    serif, sans = "Georgia", "Arial"
    navy, blue, sky, pale = "0B2E59", "1565C0", "2E8BD8", "EDF5FC"
    fill = lambda c: PatternFill("solid", fgColor=c)  # noqa: E731
    wrap = Alignment(wrap_text=True, vertical="top")
    thin = Side(style="thin", color="DCE8F3")

    def merged(row, c1, c2, value, font, bg=None, align=None, height=None):
        ws.merge_cells(start_row=row, start_column=c1, end_row=row, end_column=c2)
        cell = ws.cell(row=row, column=c1, value=value)
        cell.font = font
        cell.alignment = align or Alignment(wrap_text=True, vertical="center")
        if bg:
            for c in range(c1, c2 + 1):
                ws.cell(row=row, column=c).fill = fill(bg)
        if height:
            ws.row_dimensions[row].height = height
        return cell

    merged(1, 1, 3, "КАРТОЧКА ПРЕПАРАТА", Font(name=sans, size=9, bold=True, color="9CCBF2"), navy, height=20)
    ws.cell(row=1, column=4, value="Радар молекул · In Vitro Veritas").font = Font(name=sans, size=8, color="9CCBF2")
    ws.cell(row=1, column=4).fill = fill(navy)
    ws.cell(row=1, column=4).alignment = Alignment(horizontal="right", vertical="center")
    merged(2, 1, 4, card["name"], Font(name=serif, size=20, bold=True, color="FFFFFF"), navy, height=34)
    merged(3, 1, 4, card["nosology"], Font(name=sans, size=10, color="CFE5F8"), navy, height=30)
    # ключевые цифры
    kp = _kpis(card)
    labels = [k[0] for k in kp]
    ws.row_dimensions[5].height = 16
    ws.row_dimensions[6].height = 24
    ws.row_dimensions[7].height = 26
    cols = [(1, 2), (3, 3), (4, 4)]
    triples = [(labels[0] + " · " + labels[3], f"{kp[0][1]} · {kp[3][1]}", "старт — допущение досье; патент — ориентир"),
               (labels[1], kp[1][1], kp[1][2]), (labels[2], kp[2][1], kp[2][2])]
    for (c1, c2), (lab, val, sub) in zip(cols, triples):
        merged(5, c1, c2, lab.upper(), Font(name=sans, size=8, bold=True, color="56677A"), pale)
        merged(6, c1, c2, val, Font(name=serif, size=15, bold=True, color=navy), pale)
        merged(7, c1, c2, sub, Font(name=sans, size=8, color="56677A"), pale,
               Alignment(wrap_text=True, vertical="top"))
    r = 9
    for num, s in zip(SECTION_NUM, card["sections"]):
        ws.cell(row=r, column=1, value=num).font = Font(name=serif, size=13, italic=True, bold=True, color=sky)
        ws.cell(row=r, column=2, value=s["title"]).font = Font(name=serif, size=13, bold=True, color=navy)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)
        for c in range(1, 5):
            ws.cell(row=r, column=c).border = Border(bottom=Side(style="medium", color=sky))
        ws.row_dimensions[r].height = 24
        r += 1
        for row in s["rows"]:
            a = ws.cell(row=r, column=1, value=row["n"])
            a.font = Font(name=serif, size=11, bold=True, color=sky)
            b = ws.cell(row=r, column=2, value=f"{row['n']}) {row['label']}")
            b.font = Font(name=sans, size=10, bold=True, color=navy)
            v = ws.cell(row=r, column=3, value=str(row["value"]))
            gap = row["kind"] == "GAP"
            v.font = Font(name=serif if row["numeric"] and not gap else sans,
                          size=12 if row["numeric"] and not gap else 10, bold=row["numeric"] and not gap,
                          color="B26B00" if gap else (navy if row["numeric"] else "2E3F52"))
            v.alignment = wrap
            src = source_line(row)
            d = ws.cell(row=r, column=4, value=src)
            bgc, fgc = CHIP.get(row["kind"], CHIP["ESTIMATE"])
            d.font = Font(name=sans, size=8, color=fgc.lstrip("#"))
            d.fill = fill(bgc.lstrip("#"))
            for c in (1, 2, 4):
                ws.cell(row=r, column=c).alignment = wrap
            for c in range(1, 5):
                ws.cell(row=r, column=c).border = Border(bottom=thin)
            lines = max(1 + len(str(row["value"])) // 62, 1 + len(src) // 32)
            ws.row_dimensions[r].height = max(18, 14 * lines)
            r += 1
        r += 1
    c = card["conclusion"]
    bg, fg, _ = FIN_STYLE.get(c["kind"], FIN_STYLE["data"])
    merged(r, 1, 4, "17. Итоговое заключение", Font(name=sans, size=8, bold=True, color=fg.lstrip("#")),
           bg.lstrip("#"), height=16)
    r += 1
    cell = merged(r, 1, 4, "", Font(name=serif, size=14, bold=True, color=fg.lstrip("#")), bg.lstrip("#"),
                  height=26)
    cell.value = CellRichText(TextBlock(InlineFont(rFont=serif, sz=14, b=True, color=fg.lstrip("#")),
                                        f"Рекомендация — {c['recommendation']}"))
    r += 1
    merged(r, 1, 4, (c["summary"] + (f" Основание: {c['why']}." if c["why"] else "")).strip(),
           Font(name=sans, size=10, color=fg.lstrip("#")), bg.lstrip("#"),
           Alignment(wrap_text=True, vertical="top"), height=34)
    r += 2
    ws.cell(row=r, column=1, value=f"Радар перспективных лекарственных молекул · {card['date']} · "
            "статусы: факт · расчёт модели · оценка команды · данных нет").font = \
        Font(name=sans, size=8, color="7A8892")
    ws.page_setup.orientation = "portrait"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def filename(card: dict) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in card["molecule"])
    return f"Карточка_{safe}.xlsx"


# ------------------------------------------------------------------ PDF (для бота и выгрузки)
FONT_DIR = ROOT / "assets" / "fonts"


def _register_fonts() -> None:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if "IVV" in pdfmetrics.getRegisteredFontNames():
        return
    pdfmetrics.registerFont(TTFont("IVV", str(FONT_DIR / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("IVV-B", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFont(TTFont("IVV-S", str(FONT_DIR / "DejaVuSerif-Bold.ttf")))


def to_pdf(card: dict) -> bytes:
    """PDF карточки A4: сверху вывод и ключевые цифры, затем 17 пунктов. Шрифты DejaVu — в assets/fonts."""
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    _register_fonts()
    C = colors.HexColor
    e = html.escape
    W = A4[0] - 30 * mm

    def S(size, bold=False, color=TEXT, lead=None, align=0, serif=False):
        return ParagraphStyle(f"s{size}{bold}{color}{align}{serif}", alignment=align,
                              fontName="IVV-S" if serif else "IVV-B" if bold else "IVV",
                              fontSize=size, leading=lead or size * 1.32, textColor=C(color))

    def box(content, bg="#FFFFFF", border=LINE, pad=8, width=W):
        t = Table([[content]], colWidths=[width])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C(bg)), ("BOX", (0, 0), (-1, -1), 0.6, C(border)),
                               ("LEFTPADDING", (0, 0), (-1, -1), pad), ("RIGHTPADDING", (0, 0), (-1, -1), pad),
                               ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad)]))
        return t

    story = []
    # шапка
    head = Table([[Paragraph("КАРТОЧКА ПРЕПАРАТА", S(7.5, True, "#9CCBF2")),
                   Paragraph(f"Радар молекул · In Vitro Veritas<br/>{e(card['date'])}", S(7, False, "#9CCBF2", align=2))],
                  [Paragraph(e(card["name"]), S(19, True, "#FFFFFF", 23)), ""],
                  [Paragraph(e(card["nosology"]), S(9, False, "#CFE5F8")), ""]], colWidths=[W * 0.72, W * 0.28])
    head.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C(NAVY)), ("SPAN", (0, 1), (1, 1)),
                              ("SPAN", (0, 2), (1, 2)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                              ("TOPPADDING", (0, 0), (-1, 0), 10), ("BOTTOMPADDING", (0, -1), (-1, -1), 12)]))
    story += [head, Spacer(1, 8)]

    # вывод — самое важное, сразу под шапкой
    c = card["conclusion"]
    bg, fg, bd = FIN_STYLE.get(c["kind"], FIN_STYLE["data"])
    fin = [Paragraph("РЕКОМЕНДАЦИЯ РАДАРА (п. 17)", S(7, True, fg)),
           Spacer(1, 2), Paragraph(e(c["recommendation"]), S(13.5, True, fg, 17)), Spacer(1, 3),
           Paragraph(e(c["summary"]), S(8.5, False, fg, 11.5))]
    if c["why"]:
        fin.append(Paragraph(f"Основание по правилу решения: {e(c['why'])}.", S(7.5, False, fg, 10)))
    story += [box(fin, bg, bd, 10), Spacer(1, 8)]

    # ключевые цифры
    cells = []
    for lab, val, sub in _kpis(card):
        cells.append([Paragraph(e(lab).upper(), S(6.5, True, MUTED)), Spacer(1, 2),
                      Paragraph(e(val), S(12, True, NAVY, 15)), Paragraph(e(sub), S(6.8, False, MUTED, 9))])
    kt = Table([cells], colWidths=[W / 4] * 4)
    kt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), C(PALE)), ("LINEAFTER", (0, 0), (-2, 0), 0.8, C("#FFFFFF")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 9),
                            ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story += [kt, Spacer(1, 8)]

    # графики: воронка и сценарии
    m = card.get("metrics")
    if m:
        fw, fh = W * 0.6 - 6, 104
        d1 = Drawing(fw, fh)
        d1.add(String(0, fh - 9, "ВОРОНКА ПАЦИЕНТОВ, РФ (В ГОД)", fontName="IVV-B", fontSize=6.5, fillColor=C(MUTED)))
        steps = [("Пул нозологии", m["pool"]), ("Доступ к терапии", m["pool"] * m["access"]),
                 ("Начинают наш препарат", m["started"]), ("На терапии одновременно", m["on_therapy"])]
        top = max(steps[0][1], 1)
        shades = ["#CFE5F8", "#9CCBF2", "#4FA3E3", BLUE]
        x0, maxw = 104, fw - 116
        for i, (lab, v) in enumerate(steps):
            y = fh - 30 - i * 19
            w = max(0.12, (v / top) ** 0.5) * maxw
            d1.add(String(0, y + 4, lab, fontName="IVV", fontSize=7.2, fillColor=C(TEXT)))
            d1.add(Rect(x0, y, w, 13, rx=3, ry=3, fillColor=C(shades[i]), strokeColor=None))
            d1.add(String(x0 + 5, y + 3.5, fmt_int(v), fontName="IVV-B", fontSize=7.5,
                          fillColor=C(NAVY) if i < 2 else colors.white))
        d1.add(String(0, 2, f"{fmt_int(m['on_therapy'])} чел. × {fmt_int(m['packs_peak'] / max(m['on_therapy'], 1e-9))} уп. "
                            f"= {fmt_int(m['packs_peak'])} уп. в год × {fmt_int(m['price'])} ₽",
                      fontName="IVV", fontSize=6.8, fillColor=C(MUTED)))
        sw, sh = W * 0.4 - 6, 104
        d2 = Drawing(sw, sh)
        d2.add(String(0, sh - 9, "ПИКОВЫЕ ПРОДАЖИ, МЛН ₽", fontName="IVV-B", fontSize=6.5, fillColor=C(MUTED)))
        sc = m["scenarios"]
        hi = max(sc.values()) or 1
        bw = (sw - 20) / 3
        base_y = 16
        d2.add(Line(0, base_y, sw, base_y, strokeColor=C(LINE), strokeWidth=0.8))
        for i, ((n, v), col) in enumerate(zip(sc.items(), ["#9CCBF2", BLUE, NAVY])):
            h = max(4, 58 * v / hi)
            x = 4 + i * (bw + 6)
            d2.add(Rect(x + bw * 0.18, base_y, bw * 0.64, h, rx=3, ry=3, fillColor=C(col), strokeColor=None))
            d2.add(String(x + bw / 2, base_y + h + 4, _mln(v), fontName="IVV-B", fontSize=8.5,
                          fillColor=C(NAVY), textAnchor="middle"))
            d2.add(String(x + bw / 2, 5, {"Низкий": "пессим.", "Базовый": "базовый", "Высокий": "оптим."}.get(n, n),
                          fontName="IVV", fontSize=6.8, fillColor=C(MUTED), textAnchor="middle"))
        viz = Table([[d1, d2]], colWidths=[W * 0.6, W * 0.4])
        viz.setStyle(TableStyle([("BOX", (0, 0), (0, 0), 0.6, C(LINE)), ("BOX", (1, 0), (1, 0), 0.6, C(LINE)),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 7),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        story += [viz, Spacer(1, 4)]
    story += [Paragraph("Статусы строк: <font color='#2E8B57'>●</font> факт — из источника · "
                        f"<font color='{BLUE}'>●</font> расчёт модели «Расчёт по РФ» · "
                        "<font color='#C98A12'>●</font> оценка команды · <font color='#C0442B'>●</font> данных нет "
                        "(не заполняется догадкой)", S(6.6, False, MUTED)), Spacer(1, 8)]

    # 16 пунктов по разделам
    dot = {"FACT": "#2E8B57", "CALC": BLUE, "ESTIMATE": "#C98A12", "FORECAST": "#C98A12", "EXPERT": "#6A4BB0",
           "PROXY": "#C98A12", "AI": "#C0442B", "GAP": "#C0442B"}
    for num, s in zip(SECTION_NUM, card["sections"]):
        title = s["title"].split(". ", 1)[-1]
        rng = s["title"].split(". ")[0]
        data = [[Paragraph(f'<font color="{SKY}">{num}</font>&nbsp;&nbsp;{e(title)}&nbsp;&nbsp;'
                           f'<font size="7" color="{MUTED}">пункты {e(rng)}</font>', S(11, True, NAVY, 14)), "", ""]]
        st = [("SPAN", (0, 0), (2, 0)), ("LINEBELOW", (0, 0), (-1, 0), 1.2, C(SKY)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
              ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
              ("LEFTPADDING", (0, 0), (-1, -1), 2)]
        for i, r in enumerate(s["rows"], 1):
            gap = r["kind"] == "GAP"
            vstyle = S(10, True, NAVY, 13) if r["numeric"] and not gap else S(8.5, False, "#B26B00" if gap else TEXT, 11.8)
            src = str(r.get("source") or "")
            kind = KIND_RU.get(r["kind"], r["kind"])
            meta = (f'<font color="{dot.get(r["kind"], MUTED)}">●</font> <font color="{MUTED}">{e(kind)}'
                    + (f" · {e(src)}" if src and src != kind else "") + "</font>")
            data.append([Paragraph(f"{e(r['label'])}", S(8, True, NAVY, 10.5)), "",
                         [Paragraph(e(str(r["value"])), vstyle), Spacer(1, 1.5), Paragraph(meta, S(6.6, False, MUTED, 8.6))]])
            st += [("SPAN", (0, i), (1, i)), ("LINEBELOW", (0, i), (-1, i), 0.4, C("#E6EFF8"))]
            data[-1][0] = Paragraph(f'<font color="{SKY}">{e(r["n"])}</font>&nbsp;&nbsp;{e(r["label"])}', S(8, True, NAVY, 10.5))
        t = Table(data, colWidths=[W * 0.31, 0, W * 0.69])
        t.setStyle(TableStyle(st))
        story += [KeepTogether([t]), Spacer(1, 9)]

    def footer(canv, doc):
        canv.saveState()
        canv.setFont("IVV", 6.5)
        canv.setFillColor(C(MUTED))
        canv.drawString(15 * mm, 8 * mm, f"Карточка препарата · {card['name']} · Радар перспективных лекарственных молекул")
        canv.drawRightString(A4[0] - 15 * mm, 8 * mm, f"стр. {doc.page}")
        canv.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=12 * mm,
                      bottomMargin=14 * mm, title=f"Карточка препарата — {card['name']}",
                      author="In Vitro Veritas").build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def pdf_filename(card: dict) -> str:
    return filename(card).replace(".xlsx", ".pdf")
