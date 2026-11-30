"""Досье кандидата в Word (.docx): аккуратный документ, который можно отдать эксперту.
Открывается в Word, LibreOffice и Google Docs; оттуда же сохраняется в PDF."""
from __future__ import annotations

import io
from datetime import datetime

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .links import search_links

ACCENT = RGBColor(0x2F, 0x4A, 0x66)
MUTED = RGBColor(0x6A, 0x76, 0x84)
STATUS_FILL = {"данные": "EAF3EC", "наблюдение": "EAF3EC", "оценка": "FBF3E4",
               "нет данных": "F9ECEC", "перераспределён": "F0F1F3"}


def _shade(cell, hex_fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def _table(doc, header: list[str], rows: list[list[str]], widths_cm: list[float],
           status_col: int | None = None):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]
        c.text = ""
        r = c.paragraphs[0].add_run(h)
        r.bold = True
        r.font.color.rgb = ACCENT
        _shade(c, "EEF2F6")
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = str(v if v is not None else "")
            if status_col is not None and i == status_col:
                _shade(cells[i], STATUS_FILL.get(str(v), "FFFFFF"))
    for row in t.rows:
        for i, w in enumerate(widths_cm):
            row.cells[i].width = Cm(w)
            for p in row.cells[i].paragraphs:
                p.paragraph_format.space_after = Pt(0)
                for r in p.runs:
                    r.font.size = Pt(9)
    doc.add_paragraph()
    return t


def _kv(doc, pairs: list[tuple[str, str]]) -> None:
    t = doc.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for k, v in pairs:
        cells = t.add_row().cells
        cells[0].text, cells[1].text = k, str(v or "—")
        _shade(cells[0], "F3F6F9")
        cells[0].paragraphs[0].runs[0].bold = True
        for c, w in zip(cells, (5.0, 12.0)):
            c.width = Cm(w)
            for p in c.paragraphs:
                p.paragraph_format.space_after = Pt(0)
                for r in p.runs:
                    r.font.size = Pt(9.5)
    doc.add_paragraph()


def _hyperlink(paragraph, url: str, text: str) -> None:
    """Кликабельная ссылка с коротким текстом вместо длинного адреса."""
    r_id = paragraph.part.relate_to(
        url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "2F4A66")
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rpr.append(color)
    rpr.append(underline)
    run.append(rpr)
    t = OxmlElement("w:t")
    t.text = text
    run.append(t)
    link.append(run)
    paragraph._p.append(link)


def _h(doc, text: str, level: int = 1) -> None:
    p = doc.add_heading(text, level=level)
    for r in p.runs:
        r.font.color.rgb = ACCENT
        r.font.name = "Arial"


def build(m: dict, *, snapshot_label: str = "", track_key: str | None = None) -> bytes:
    """Собирает .docx и возвращает байты для кнопки «Скачать»."""
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
    for side in ("left_margin", "right_margin"):
        setattr(sec, side, Cm(2.0))
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    st = doc.styles["Normal"]
    st.font.name = "Arial"
    st.font.size = Pt(10.5)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")

    man = m.get("manual", {})
    val = lambda f: (man.get(f, {}) or {}).get("value", "")  # noqa: E731

    title = doc.add_paragraph()
    r = title.add_run(f"Досье: {m['display']}")
    r.bold, r.font.size, r.font.color.rgb = True, Pt(20), ACCENT
    sub = doc.add_paragraph()
    r = sub.add_run(f"Радар перспективных лекарственных молекул · Изварино Фарма · "
                    f"{snapshot_label} · сформировано {datetime.now():%d.%m.%Y %H:%M}")
    r.font.size, r.font.color.rgb = Pt(9), MUTED

    _h(doc, "Кратко")
    _kv(doc, [
        ("Итоговый балл", f"{m['score']:g} из 100 · трек «{m['best_track_name']}»"),
        ("Почему такой балл", m["why"]),
        ("Полнота данных", f"{m['completeness']}%"),
        ("Рекомендуемое действие", val("dossier_action")),
        ("Главное основание", val("dossier_basis")),
        ("Основной риск", val("dossier_risk")),
        ("Условие пересмотра", val("dossier_review")),
    ])

    _h(doc, "Молекула")
    _kv(doc, [
        ("Названия", ", ".join(m["synonyms"][:10])),
        ("Тип", m.get("molecule_type") or "не определён"),
        ("Мишень и механизм", val("mechanism") or m.get("mechanism")),
        ("Когорта пациентов", val("cohort")),
        ("Области", ", ".join(m["areas"])),
        ("Разработчик", ", ".join(x for x in ((m.get("developer") or {}).get("company"),
                                                (m.get("developer") or {}).get("city"),
                                                m.get("developer_country")) if x)
         + (f" ({(m.get('developer') or {}).get('basis')})" if m.get("developer") else "")),
        ("Страны исследований", ", ".join(m["countries"])),
        ("Максимальная фаза", m["max_phase"] or "—"),
        ("Исследований", m["n_trials"]),
        ("Как склеена", "; ".join(m["merge_reason"])),
    ])

    key = track_key or m["best_track"]
    tr = m["tracks"][key]
    _h(doc, f"Из чего сложился балл: трек «{_track_name(m, key)}»")
    _table(doc, ["Критерий", "Баллы", "Статус", "Пояснение", "Источник"],
           [[c["criterion"], f"{c['points']:g} / {c['max']}", c["status"], c["detail"],
             c.get("source", "")] for c in tr["criteria"]],
           [3.6, 1.6, 2.2, 5.6, 4.0], status_col=2)
    extra = [f"Балл трека {tr['score']:g}"]
    if m["bonus"]:
        extra.append(f"+{m['bonus']} {m['bonus_note']}")
    extra += [f"−{p} {n}" for n, p in m["penalties"]]
    extra.append("другие треки: " + ", ".join(f"{t} {s:g}" for t, s in m["track_scores"].items()))
    doc.add_paragraph(" · ".join(extra))

    _h(doc, "Россия и права")
    _kv(doc, [
        ("ГРЛС", m.get("grls_note")),
        ("Год возможного входа", m["entry"]["year"] or "—"),
        ("Основание", f"{m['entry']['kind']}: {m['entry']['basis']}"),
        ("Патент РФ/ЕАЭС", " · ".join(x for x in (val("patent_ru_expiry_year"),
                                                   val("patent_type")) if x)),
        ("Объём рынка РФ, ₽/год", val("market_rub_year")),
        ("Альтернатив в РФ", val("rf_alternatives")),
        ("Партнёр в РФ", val("ru_partner")),
    ])
    if m.get("chem"):
        ch = m["chem"]
        _kv(doc, [("Химия", f"масса {ch['mw']}, стереоцентров "
                            f"{ch['stereocentres'] if ch['stereocentres'] is not None else '—'}, "
                            f"нарушений Липински {ch['lipinski_violations']}, "
                            f"{'кандидат в таблетку' if ch['oral_small_molecule'] else 'не таблетка'}"
                            f" ({ch['method']})")])

    _h(doc, "Исследования и регистрационные события")
    _table(doc, ["Номер", "Реестр", "Фаза", "Событие", "Дата", "Пациентов"],
           [[t["id"], t["registry"], t["phase"] or "—", t["event"], t["date"] or "",
             t["enrollment"] or ""] for t in m["trials"][:20]],
           [3.4, 3.2, 1.4, 4.0, 2.4, 2.2])
    if len(m["trials"]) > 20:
        doc.add_paragraph(f"Показаны 20 из {len(m['trials'])}; полный список — на сайте радара.")

    _h(doc, "Где проверить и дополнить данные")
    for ln in search_links(m):
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(f"{ln['group']}: ")
        _hyperlink(p, ln["url"], ln["label"])

    note = doc.add_paragraph()
    r = note.add_run("Статусы: «данные» — значение из источника; «оценка» — допущение команды; "
                     "«нет данных» — пробел (0 баллов); «перераспределён» — нет структуры, "
                     "вес отдан остальным критериям трека.")
    r.font.size, r.font.color.rgb = Pt(8.5), MUTED

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _track_name(m: dict, key: str) -> str:
    from .scoring import TRACKS
    return TRACKS.get(key, key)
