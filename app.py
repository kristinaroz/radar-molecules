"""Радар перспективных лекарственных молекул — версия 0.5. Запуск: streamlit run app.py"""
import hashlib
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from radar import (backtest, dossier_doc, enrich, globe, manual, refdata, revenue, snapshots,
                   telegram)
from radar.grls import build_index, load_grls
from radar.links import search_links
from radar.manual import FIELDS
from radar.patents import load_orange_book
from radar.pipeline import run
from radar.profile import AREAS, DEFAULT_BONUS, DEFAULT_PENALTIES
from radar.scoring import TRACKS, compare_snapshots
from radar.ui import (CSS, CSS_EXTRA, DIAGRAM, badge, candidate_card, criteria_table, esc,
                      hero, kpi, links_block, score_bar, tornado)

ASSETS = Path(__file__).resolve().parent / "assets"
LOGO = next((ASSETS / f"logo.{ext}" for ext in ("png", "jpg", "jpeg", "svg")
             if (ASSETS / f"logo.{ext}").exists()), None)

st.set_page_config(page_title="Радар молекул · Изварино Фарма",
                   page_icon=str(LOGO) if LOGO and LOGO.suffix != ".svg" else "🧬",
                   layout="wide")
st.markdown(CSS + CSS_EXTRA, unsafe_allow_html=True)
HERO = hero("Радар перспективных лекарственных молекул",
            "Изварино Фарма · США, Япония и Китай → Россия")
if LOGO:                                   # логотип: положите файл в assets/logo.png
    st.logo(str(LOGO))
    logo_col, title_col = st.columns([1, 6], vertical_alignment="center")
    logo_col.image(str(LOGO), width=130)
    title_col.markdown(HERO, unsafe_allow_html=True)
else:
    st.markdown(HERO, unsafe_allow_html=True)
UPLOADS = snapshots.DATA_DIR / "uploads"
today = date.today()


def save_upload(f, name: str) -> Path:
    UPLOADS.mkdir(parents=True, exist_ok=True)
    path = UPLOADS / f"{name}{Path(f.name).suffix.lower()}"
    path.write_bytes(f.getbuffer())
    return path


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def file_sig(p: Path) -> tuple:
    return (p.name, p.stat().st_size, p.stat().st_mtime) if p.exists() else (p.name,)


@st.cache_data(show_spinner=False)
def grls_index_cached(data: bytes, suffix: str):
    UPLOADS.mkdir(parents=True, exist_ok=True)
    p = UPLOADS / f"grls{suffix}"
    p.write_bytes(data)
    return build_index(load_grls(p))


@st.cache_data(show_spinner=False)
def orange_cached(patent: bytes, products: bytes):
    UPLOADS.mkdir(parents=True, exist_ok=True)
    (UPLOADS / "ob_patent.txt").write_bytes(patent)
    (UPLOADS / "ob_products.txt").write_bytes(products)
    return load_orange_book(UPLOADS / "ob_patent.txt", UPLOADS / "ob_products.txt")


@st.cache_data(show_spinner="Считаю баллы…", max_entries=12)
def compute(snap_name: str, snap_sig: tuple, manual_sig: str, grls_sig: str, orange_sig: str,
            cache_sig: tuple, bonus_t: tuple, penalty_t: tuple, _manual_df, _grls, _orange):
    """Расчёт среза кешируется: ползунки и вкладки больше не пересчитывают всё заново.
    Ключ — срез, ручные данные, файлы ГРЛС/Orange Book, кеш ChEMBL, бонусы и штрафы."""
    snap = snapshots.load(snapshots.SNAPSHOT_DIR / snap_name)
    return run(snap, grls_index=_grls, manual_df=_manual_df, orange=_orange,
               bonus=dict(bonus_t), penalty=dict(penalty_t), cache=enrich.load_cache())


# ================================================================ боковая панель
with st.sidebar:
    with st.expander("Новый срез данных", expanded=False):
        start = st.date_input("Период с", today - timedelta(days=90))
        end = st.date_input("по", today)
        countries = st.multiselect("Страны", ["США", "Япония", "Китай"],
                                   default=["США", "Япония", "Китай"])
        phases = st.multiselect("Фазы", ["EARLY_PHASE1", "PHASE1", "PHASE2", "PHASE3"],
                                default=["PHASE1", "PHASE2", "PHASE3"])
        condition = st.text_input("Болезнь (англ.)", placeholder="prostate cancer")
        intervention = st.text_input("Препарат или мишень", placeholder="PARP")
        use_ct = st.checkbox("ClinicalTrials.gov", True)
        use_fda = st.checkbox("Одобрения FDA", True)
        ictrp_file = st.file_uploader("Выгрузка WHO ICTRP (Япония, Китай)",
                                      type=["xml", "csv", "xlsx"],
                                      help="trialsearch.who.int → поиск → Export")
        max_n = st.number_input("Максимум записей", 100, 5000, 1000, step=100)
        if st.button("Собрать срез", type="primary"):
            with st.spinner("Опрашиваю источники…"):
                path_ictrp = save_upload(ictrp_file, "ictrp") if ictrp_file else None
                snap_new = snapshots.collect(start, end, phases=phases, countries=countries,
                                             condition=condition, intervention=intervention,
                                             use_ctgov=use_ct, use_fda=use_fda,
                                             ictrp_file=path_ictrp, max_studies=int(max_n))
                st.session_state["snapshot"] = str(snapshots.save(snap_new))
            bad = [k for k, v in snap_new["meta"]["sources"].items() if v["status"] != "ok"]
            (st.warning if bad else st.success)(
                f"Срез сохранён. Недоступны: {', '.join(bad)}" if bad else "Срез сохранён")

    with st.expander("Российские данные"):
        grls_file = st.file_uploader("Выгрузка ГРЛС", type=["xlsx", "xls", "csv"],
                                     help="Чтобы не загружать каждый раз и чтобы бот тоже её видел — "
                                          "положите файл в репозиторий как data/grls.xlsx")
        ob_pat = st.file_uploader("Orange Book: patent.txt", type=["txt"])
        ob_prod = st.file_uploader("Orange Book: products.txt", type=["txt"])

    with st.expander("Бонусы и штрафы"):
        bonus = {"core": st.number_input("Основная область", 0, 30, DEFAULT_BONUS["core"]),
                 "adjacent": st.number_input("Смежная область", 0, 30,
                                             DEFAULT_BONUS["adjacent"])}
        labels = {"withdrawn": "Отзыв исследования", "stopped": "Остановка",
                  "suspended": "Приостановка", "refusal": "Отказ регулятора",
                  "primary_failed": "Провал первичной точки"}
        penalty = {k: st.number_input(v, 0, 50, DEFAULT_PENALTIES[k]) for k, v in labels.items()}

    with st.expander("Уведомления в Telegram"):
        if telegram.configured():
            st.write("Бот подключён.")
            if st.button("Отправить тестовое сообщение"):
                try:
                    telegram.send("✅ Радар молекул: тестовое сообщение с сайта.")
                    st.success("Отправлено")
                except Exception as e:
                    st.error(str(e))
        else:
            st.write("Бот не подключён. Впишите токен и id чата в файл .env "
                     "(образец — .env.example). Инструкция — в README.")

grls_index, grls_sig = None, ""
repo_grls = refdata.grls_file()            # data/grls.xlsx в репозитории — для всех сразу
if grls_file is not None or repo_grls:
    try:
        grls_bytes = grls_file.getvalue() if grls_file is not None else repo_grls.read_bytes()
        suffix = Path(grls_file.name if grls_file is not None else repo_grls.name).suffix.lower()
        grls_index = grls_index_cached(grls_bytes, suffix)
        grls_sig = md5(grls_bytes)
        if grls_file is None:
            st.sidebar.caption(f"ГРЛС: {repo_grls.name} из репозитория, от {refdata.file_date(repo_grls)}")
    except ValueError as e:
        st.sidebar.error(str(e))
orange, orange_sig = None, ""
repo_ob = refdata.orange_files()
if (ob_pat and ob_prod) or repo_ob:
    pat_b = ob_pat.getvalue() if ob_pat and ob_prod else repo_ob[0].read_bytes()
    prod_b = ob_prod.getvalue() if ob_pat and ob_prod else repo_ob[1].read_bytes()
    orange = orange_cached(pat_b, prod_b)
    orange_sig = md5(pat_b + prod_b)

# ================================================================ выбор среза
saved = snapshots.list_all()
names = [p.name for p in saved]
if not saved:
    st.info("Срезов пока нет. Откройте «Новый срез данных» слева, выберите период и страны "
            "и нажмите «Собрать срез». Сохранённый срез потом открывается без интернета.")
    st.stop()
current = Path(st.session_state["snapshot"]).name if "snapshot" in st.session_state else None
top_l, top_r = st.columns([3, 1])
choice = top_l.selectbox("Срез данных", names, format_func=snapshots.human,
                         index=names.index(current) if current in names else 0,
                         help="Автоматические срезы сохраняет мониторинг раз в сутки, "
                              "ручные — кнопка «Собрать срез» слева")
manual_df = manual.load()
manual_sig = md5(manual_df.to_csv(index=False).encode("utf-8"))
bonus_t, penalty_t = tuple(sorted(bonus.items())), tuple(sorted(penalty.items()))


def compute_for(name: str) -> dict:
    return compute(name, file_sig(snapshots.SNAPSHOT_DIR / name), manual_sig, grls_sig,
                   orange_sig, file_sig(enrich.CACHE), bonus_t, penalty_t,
                   manual_df, grls_index, orange)


@st.cache_data(show_spinner=False, max_entries=24)
def load_meta(name: str, sig: tuple) -> dict:
    return snapshots.load(snapshots.SNAPSHOT_DIR / name)["meta"]


result = compute_for(choice)
snap_meta = load_meta(choice, file_sig(snapshots.SNAPSHOT_DIR / choice))
mols, events = result["molecules"], result["events"]
cache = enrich.load_cache()
with top_r:
    st.markdown("<div style='height:1.9rem'></div>", unsafe_allow_html=True)
    if st.button("Дополнить из ChEMBL и PubChem",
                 help="Структура, механизм, мишень и показания для топ-20 молекул"):
        todo = [m["display"] for m in mols[:40] if not m["auto"]][:20]
        with st.spinner(f"Запрашиваю {len(todo)} молекул…"):
            _, asked = enrich.enrich(todo, cache, max_new=20)
        st.success(f"Новых запросов: {asked}")
        st.rerun()
p0, p1 = snap_meta["period"]
st.markdown(f"<div class='soft'>Загружен {esc(snapshots.human_dt(snap_meta['loaded_at']))} · "
            f"исследования, обновлённые {esc(snapshots.human_dt(p0 + 'T00:00')[:-7])} — "
            f"{esc(snapshots.human_dt(p1 + 'T00:00')[:-7])} · "
            f"{esc(', '.join(snap_meta.get('countries', [])))}</div>", unsafe_allow_html=True)

visible = [m for m in mols if not m["hidden_reason"]]
tabs = st.tabs(["Сводка", "Выпуск", "Досье", "Сравнение кандидатов", "Расчёт по РФ",
                "Ретроспектива", "Как устроен радар", "Ручные данные", "Сравнение срезов",
                "Качество"])

# ================================================================ сводка
with tabs[0]:
    idx = names.index(choice)
    prev_name = names[idx + 1] if idx + 1 < len(names) else None
    diff = []
    if prev_name:
        prev_mols = compute_for(prev_name)["molecules"]
        hidden_now = {m["display"] for m in mols if m["hidden_reason"]}
        diff = [r for r in compare_snapshots(prev_mols, mols) if r["molecule"] not in hidden_now]
    new_c = [r for r in diff if r["status"] == "новая молекула" and (r["new"] or 0) >= 40]
    up = [r for r in diff if r["status"] == "приоритет вырос"]
    down = [r for r in diff if r["status"] == "приоритет снизился"]
    k = st.columns(4)
    for col, (label, value) in zip(k, [("Молекул отслеживается", len(visible)),
                                       ("Новых кандидатов (балл ≥ 40)", len(new_c)),
                                       ("Приоритет вырос", len(up)),
                                       ("Приоритет снизился", len(down))]):
        col.markdown(kpi(label, value), unsafe_allow_html=True)
    st.markdown(f"<div class='soft' style='margin-top:6px'>"
                + (f"Сравнение со срезом {esc(snapshots.human(prev_name))}." if prev_name
                   else "Это первый срез — сравнивать пока не с чем.") + "</div>",
                unsafe_allow_html=True)
    bad_src = [k for k, v in snap_meta.get("sources", {}).items() if v["status"] != "ok"]
    if bad_src:
        st.warning("Не ответили источники: " + ", ".join(bad_src) +
                   ". Данные по ним — из прошлого среза или отсутствуют.")

    st.markdown('<div class="section-title">Лучшие кандидаты сейчас</div>',
                unsafe_allow_html=True)
    for i, m in enumerate(visible[:5], 1):
        st.markdown(candidate_card(i, m), unsafe_allow_html=True)

    st.markdown('<div class="section-title">Что изменилось</div>', unsafe_allow_html=True)
    if not diff:
        st.write("Существенных изменений нет." if prev_name else "—")
    else:
        lines = []
        for r in (new_c + up + down)[:10]:
            if r["status"] == "новая молекула":
                lines.append(f"🆕 <b>{esc(r['molecule'])}</b> — новый кандидат, "
                             f"{r['new']:g} баллов")
            else:
                arrow = "📈" if r["change"] > 0 else "📉"
                lines.append(f"{arrow} <b>{esc(r['molecule'])}</b> — {r['old']:g} → "
                             f"{r['new']:g}. <span class='soft'>{esc(r['reason'][:160])}</span>")
        st.markdown("<br>".join(lines), unsafe_allow_html=True)

# ================================================================ выпуск
with tabs[1]:
    by_country = {c: len({e["source_id"] for e in events if c in e["countries"]})
                  for c in ("США", "Япония", "Китай")}
    row1 = st.columns(4)
    for col, (label, value) in zip(row1, [
            ("Молекул", len(mols)), ("США · записей", by_country["США"]),
            ("Япония · записей", by_country["Япония"]),
            ("Китай · записей", by_country["Китай"])]):
        col.markdown(kpi(label, value), unsafe_allow_html=True)

    st.markdown("")
    only_new = st.toggle("Только конкретные новые продукты", value=True,
                         help="Скрывает описательные названия («CD19 CAR-T») и препараты, "
                              "одобренные 15+ лет назад (по данным ChEMBL)")
    f1, f2, f3 = st.columns(3)
    track_f = f1.multiselect("Трек", list(TRACKS.values()))
    area_f = f2.multiselect("Область", list(AREAS))
    country_f = f3.multiselect("Страна", ["США", "Япония", "Китай"])
    hidden_n = sum(1 for m in mols if m["hidden_reason"])
    view = [m for m in mols
            if (not only_new or not m["hidden_reason"])
            and (not track_f or m["best_track_name"] in track_f)
            and (not area_f or set(area_f) & set(m["areas"]))
            and (not country_f or set(country_f) & set(m["countries"]))]

    st.markdown('<div class="section-title">Лучшие кандидаты</div>', unsafe_allow_html=True)
    if only_new and hidden_n:
        st.markdown(f"<div class='soft'>Скрыто описательных названий и старых препаратов: "
                    f"{hidden_n}. Выключите переключатель выше, чтобы их увидеть.</div>",
                    unsafe_allow_html=True)
    if not view:
        st.info("С такими фильтрами ничего не найдено.")
    for i, m in enumerate(view[:5], 1):
        st.markdown(candidate_card(i, m), unsafe_allow_html=True)

    with st.expander(f"Все молекулы ({len(view)})"):
        table = pd.DataFrame([{
            "Молекула": m["display"], "Балл": m["score"], "Трек": m["best_track_name"],
            "Области": ", ".join(m["areas"]), "Страны": ", ".join(m["countries"]),
            "Фазы": ", ".join(m["phases"]), "Механизм": m["mechanism"],
            "Полнота, %": m["completeness"], "Почему": m["why"],
        } for m in view])
        st.dataframe(table, hide_index=True, column_config={
            "Балл": st.column_config.ProgressColumn("Балл", min_value=0, max_value=100,
                                                    format="%.0f")})
        st.download_button("Скачать выпуск (CSV)",
                           table.to_csv(index=False).encode("utf-8-sig"),
                           file_name="vypusk.csv", mime="text/csv")

# ================================================================ досье
with tabs[2]:
    if not mols:
        st.info("В срезе нет молекул.")
    else:
        pick = st.selectbox("Кандидат", [m["display"] for m in mols], key="dossier_pick")
        m = next(x for x in mols if x["display"] == pick)
        man, auto = m["manual"], m["auto"]
        st.markdown(candidate_card(1, m).replace('<span class="rank">1</span>', ""),
                    unsafe_allow_html=True)

        st.markdown('<div class="section-title">Из чего сложился балл</div>',
                    unsafe_allow_html=True)
        track = st.radio("Трек", [TRACKS[t] for t in m["tracks"]], horizontal=True,
                         index=list(m["tracks"]).index(m["best_track"]),
                         label_visibility="collapsed")
        key = next(k for k, v in TRACKS.items() if v == track)
        st.markdown(score_bar(m, key), unsafe_allow_html=True)
        st.markdown(criteria_table(m["tracks"][key]["criteria"]), unsafe_allow_html=True)
        extra = [f"Балл трека {m['tracks'][key]['score']:g}"]
        if m["bonus"]:
            extra.append(f"+{m['bonus']} {m['bonus_note']}")
        extra += [f"−{p} {n}" for n, p in m["penalties"]]
        st.markdown(f"<div class='soft' style='margin-top:8px'>{esc(' · '.join(extra))} · "
                    f"другие треки: {esc(', '.join(f'{t} {s:g}' for t, s in m['track_scores'].items()))}"
                    "</div>", unsafe_allow_html=True)

        c1, c2 = st.columns(2)
        with c1:
            st.markdown('<div class="section-title">Молекула</div>', unsafe_allow_html=True)
            st.markdown(f"**Тип:** {m['molecule_type'] or 'не определён'}  \n"
                        f"**Механизм:** {m['mechanism'] or '—'}  \n"
                        f"**Разработчик:** {esc(', '.join(x for x in (m['developer']['company'], m['developer']['city'], m['developer']['country']) if x) or '—')}"
                        f" <span class='soft'>({esc(m['developer']['basis'])})</span>  \n"
                        f"**Названия:** {', '.join(m['synonyms'][:8])}  \n"
                        f"**Как склеена:** {'; '.join(m['merge_reason'])}", unsafe_allow_html=True)
            if auto:
                links = []
                if auto.get("url"):
                    links.append(f"[ChEMBL]({auto['url']})")
                if auto.get("pubchem_url"):
                    links.append(f"[PubChem]({auto['pubchem_url']})")
                if links:
                    when = auto.get("fetched_at", "")[:10]
                    st.markdown(f"**Карточки:** {' · '.join(links)}"
                                + (f" (запрос {when})" if when else ""))
        with c2:
            st.markdown('<div class="section-title">Россия и права</div>',
                        unsafe_allow_html=True)
            st.markdown(f"**ГРЛС:** {m['grls_note']}  \n"
                        f"**Год возможного входа:** {m['entry']['year'] or '—'}  \n"
                        f"<span class='soft'>{esc(m['entry']['kind'])}: "
                        f"{esc(m['entry']['basis'])}</span>", unsafe_allow_html=True)
            if m["chem"]:
                ch = m["chem"]
                st.markdown(f"**Химия** ({ch['method']}): масса {ch['mw']}, "
                            f"стереоцентров {ch['stereocentres'] if ch['stereocentres'] is not None else '—'}, "
                            f"нарушений Липински {ch['lipinski_violations']}, "
                            f"{'кандидат в таблетку' if ch['oral_small_molecule'] else 'не таблетка'}")

        st.markdown('<div class="section-title">Где проверить и дополнить данные</div>',
                    unsafe_allow_html=True)
        st.markdown(links_block(search_links(m)), unsafe_allow_html=True)

        with st.expander("Исследования и регистрационные события"):
            st.dataframe(pd.DataFrame(m["trials"]), hide_index=True, column_config={
                "url": st.column_config.LinkColumn("Ссылка")})

        st.markdown('<div class="section-title">Решение</div>', unsafe_allow_html=True)
        val = lambda f: man.get(f, {}).get("value", "")  # noqa: E731
        actions = ["", "Разработка", "Лицензия", "Производство", "Наблюдать",
                   "Снизить приоритет"]
        with st.form("dossier_form"):
            a1, a2 = st.columns(2)
            cohort = a1.text_area("Когорта пациентов", val("cohort"),
                                  placeholder="mCRPC, после ARPI, BRCA1/2+")
            mech = a2.text_area("Мишень и механизм", val("mechanism") or m["mechanism"])
            action = st.selectbox("Рекомендуемое действие", actions,
                                  index=actions.index(val("dossier_action"))
                                  if val("dossier_action") in actions else 0)
            basis = st.text_input("Главное основание (одна фраза с числом)", val("dossier_basis"))
            risk = st.text_input("Основной риск", val("dossier_risk"))
            review = st.text_input("Условие пересмотра", val("dossier_review"))
            if st.form_submit_button("Сохранить досье"):
                n = 0
                for f, v in [("cohort", cohort), ("mechanism", mech), ("dossier_action", action),
                             ("dossier_basis", basis), ("dossier_risk", risk),
                             ("dossier_review", review)]:
                    if v != val(f):
                        n += manual.set_value(m["display"], f, v, source="команда")
                st.success(f"Сохранено, изменений: {n}")
                st.rerun()
        d1, d2 = st.columns(2)
        d1.download_button("Скачать досье (Word)",
                           dossier_doc.build(m, snapshot_label=f"срез {snapshots.human(choice)}",
                                             track_key=key),
                           file_name=f"dossier_{m['display']}.docx", type="primary",
                           mime="application/vnd.openxmlformats-officedocument."
                                "wordprocessingml.document")
        md = (f"# Досье: {m['display']}\n\nБалл {m['score']:g} · трек {m['best_track_name']}\n\n"
              f"{m['why']}\n\n## Когорта\n{val('cohort')}\n\n## Мишень и механизм\n"
              f"{val('mechanism') or m['mechanism']}\n\n## Исследования\n" +
              "\n".join(f"- {t['id']} ({t['registry']}), фаза {t['phase'] or '—'}, "
                        f"{t['event']}, {t['date'] or ''}: {t['url']}" for t in m["trials"]) +
              f"\n\n## Россия\n{m['grls_note']}\n\n## Права\nВход ~{m['entry']['year']}: "
              f"{m['entry']['basis']}\n\n## Решение\n1. Действие: {val('dossier_action')}\n"
              f"2. Основание: {val('dossier_basis')}\n3. Риск: {val('dossier_risk')}\n"
              f"4. Условие пересмотра: {val('dossier_review')}\n")
        d2.download_button("Скачать досье (Markdown)", md.encode("utf-8"),
                           file_name=f"dossier_{m['display']}.md")

# ================================================================ сравнение кандидатов
with tabs[3]:
    if len(visible) < 2:
        st.info("Нужно минимум два кандидата.")
    else:
        opts = [m["display"] for m in visible]
        s1, s2 = st.columns(2)
        n1 = s1.selectbox("Первый кандидат", opts, index=0, key="cmp1")
        n2 = s2.selectbox("Второй кандидат", opts, index=1, key="cmp2")
        A = next(m for m in visible if m["display"] == n1)
        B = next(m for m in visible if m["display"] == n2)
        b1, b2 = st.columns(2)
        for col, m in ((b1, A), (b2, B)):
            col.markdown(candidate_card(visible.index(m) + 1, m) + score_bar(m),
                         unsafe_allow_html=True)

        def num_row(label, a, b, fmt="{:g}", higher_better=True):
            wa = wb = ""
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and a != b:
                better_a = (a > b) == higher_better
                wa, wb = (" win", "") if better_a else ("", " win")
            sa = fmt.format(a) if isinstance(a, (int, float)) else (a or "—")
            sb = fmt.format(b) if isinstance(b, (int, float)) else (b or "—")
            return (f"<tr><td class='k'>{esc(label)}</td><td class='{wa.strip()}'>{esc(sa)}</td>"
                    f"<td class='{wb.strip()}'>{esc(sb)}</td></tr>")

        rows = [num_row("Итоговый балл", A["score"], B["score"]),
                num_row("Лучший трек", A["best_track_name"], B["best_track_name"])]
        for t in TRACKS.values():
            rows.append(num_row(f"Трек «{t}»", A["track_scores"].get(t, "—"),
                                B["track_scores"].get(t, "—")))
        rows += [num_row("Полнота данных, %", A["completeness"], B["completeness"]),
                 num_row("Тип", A["molecule_type"], B["molecule_type"]),
                 num_row("Механизм", A["mechanism"], B["mechanism"]),
                 num_row("Области", ", ".join(A["areas"]), ", ".join(B["areas"])),
                 num_row("Разработчик", ", ".join(x for x in (A["developer"]["company"], A["developer"]["city"], A["developer"]["country"]) if x),
                         ", ".join(x for x in (B["developer"]["company"], B["developer"]["city"], B["developer"]["country"]) if x)),
                 num_row("Страны исследований", ", ".join(A["countries"]),
                         ", ".join(B["countries"])),
                 num_row("Максимальная фаза", A["max_phase"] or 0, B["max_phase"] or 0),
                 num_row("Исследований", A["n_trials"], B["n_trials"]),
                 num_row("Пациентов (макс.)", A["max_enrollment"] or 0, B["max_enrollment"] or 0),
                 num_row("Рандомизированное", "да" if A["randomized"] else "нет",
                         "да" if B["randomized"] else "нет"),
                 num_row("ГРЛС", A["grls_note"], B["grls_note"]),
                 num_row("Год возможного входа", A["entry"]["year"] or "—",
                         B["entry"]["year"] or "—"),
                 num_row("Отрицательные события", len(A["penalties"]), len(B["penalties"]),
                         higher_better=False)]
        st.markdown(f"<table class='cmp'><tr><td class='k'></td><td><b>{esc(n1)}</b></td>"
                    f"<td><b>{esc(n2)}</b></td></tr>{''.join(rows)}</table>",
                    unsafe_allow_html=True)
        st.markdown("<div class='soft' style='margin-top:6px'>Подсвечено лучшее значение в строке. "
                    "Для отрицательных событий лучше меньше.</div>", unsafe_allow_html=True)

# ================================================================ расчёт
with tabs[4]:
    st.markdown("<div class='soft'>Помесячный расчёт: новые и продолжающие пациенты. "
                "Все числа — допущения, меняйте их и смотрите, как меняется вывод.</div>",
                unsafe_allow_html=True)
    sel = st.selectbox("Кандидат", ["— без привязки —"] + [m["display"] for m in mols])
    mol = next((m for m in mols if m["display"] == sel), None)
    default_launch = mol["entry"]["year"] if mol and mol["entry"]["year"] else today.year + 2
    c1, c2, c3 = st.columns(3)
    a = revenue.Assumptions(
        new_patients_year=c1.number_input("Подходящих пациентов в год", 10, 500000, 1000),
        access=c1.slider("Доступ к терапии, %", 5, 100, 60) / 100,
        share=c1.slider("Доля назначений, %", 1, 100, 20) / 100,
        monthly_retention=c2.slider("Продолжают лечение к след. месяцу, %", 50, 99, 85) / 100,
        max_months=c2.number_input("Макс. длительность терапии, мес.", 1, 60, 24),
        packs_per_month=c2.number_input("Упаковок в месяц", 0.25, 10.0, 1.0, step=0.25),
        price_rub=c3.number_input("Чистая цена упаковки, ₽", 100, 2_000_000, 40000, step=1000),
        launch_year=c3.number_input("Год запуска", today.year, today.year + 15,
                                    int(min(max(default_launch, today.year), today.year + 15))),
        launch_month=c3.slider("Месяц запуска", 1, 12, 1),
    )
    b1, b2, b3 = st.columns(3)
    a.year = b1.number_input("Год бюджета", a.launch_year, a.launch_year + 10, a.launch_year + 1)
    cost = b2.number_input("Затраты на вывод, ₽", 1_000_000, 10_000_000_000, 150_000_000,
                           step=10_000_000)
    window_end = b3.number_input("Окно продаж до, год", a.launch_year, a.launch_year + 20,
                                 a.launch_year + 7)
    sc = revenue.scenarios(a)
    k = st.columns(3)
    for col, (name, r) in zip(k, sc.items()):
        col.markdown(kpi(f"{name} сценарий, {a.year}",
                         f"{r['revenue_rub'] / 1e6:,.1f} млн ₽".replace(",", " ")),
                     unsafe_allow_html=True)
    verdict, reason = revenue.decision(sc["Базовый"]["revenue_rub"], window_end - a.launch_year,
                                       cost)
    prev = st.session_state.get("prev_verdict")
    st.markdown(f'<div class="card"><div class="name">Вывод: {esc(verdict)}</div>'
                f'<div class="why">{esc(reason)}</div></div>', unsafe_allow_html=True)
    if prev and prev != verdict:
        st.info(f"Вывод изменился: было «{prev}», стало «{verdict}».")
    st.session_state["prev_verdict"] = verdict

    st.markdown('<div class="section-title">Точка перелома: при каких значениях меняется вывод</div>',
                unsafe_allow_html=True)

    def fmt_lever(field, v):
        if v is None:
            return "недостижимо"
        if field == "price_rub":
            return f"{v:,.0f} ₽".replace(",", " ")
        if field in ("share", "access"):
            return f"{v * 100:.1f}%"
        if field == "new_patients_year":
            return f"{v:,.0f}".replace(",", " ")
        return f"{int(v)}"

    def cell(field, cur, need, launch=False):
        if need is None:
            return "<span class='soft'>недостижимо</span>"
        ok = cur <= need if launch else cur >= need
        txt = ("не позже " if launch else "от ") + fmt_lever(field, need)
        return f"<b>✓ уже</b> <span class='soft'>({txt})</span>" if ok else txt

    trs = []
    for t in revenue.thresholds(a, cost, window_end):
        launch = t["field"] == "launch_year"
        trs.append(f"<tr><td>{esc(t['label'])}</td><td>{fmt_lever(t['field'], t['current'])}</td>"
                   f"<td>{cell(t['field'], t['current'], t['take'], launch)}</td>"
                   f"<td>{cell(t['field'], t['current'], t['watch'], launch)}</td></tr>")
    st.markdown("<table class='flip'><tr><th>Допущение</th><th>Сейчас</th>"
                "<th>«Брать в работу» (≥ 1,5× затрат)</th><th>«Наблюдать» (≥ 1,0×)</th></tr>"
                + "".join(trs) + "</table>", unsafe_allow_html=True)
    st.markdown("<div class='soft' style='margin-top:6px'>Каждая строка — если менять только это "
                "допущение, а остальные оставить как сейчас.</div>", unsafe_allow_html=True)

    st.markdown('<div class="section-title">Что сильнее всего влияет на выручку за окно продаж</div>',
                unsafe_allow_html=True)
    st.markdown(tornado(revenue.sensitivity(a, window_end)), unsafe_allow_html=True)
    st.markdown("<div class='soft' style='margin-top:6px'>Изменение выручки за окно продаж "
                f"(база {revenue.cumulative(a, window_end) / 1e6:,.0f} млн ₽)".replace(",", " ")
                + ", если сдвинуть одно допущение. Сверху — самое влиятельное: его и стоит "
                "уточнять в первую очередь.</div>", unsafe_allow_html=True)

    rows = pd.DataFrame(revenue.monthly(a))
    st.markdown('<div class="section-title">Пациенты по месяцам</div>', unsafe_allow_html=True)
    st.bar_chart(rows.set_index("month")[["new", "continuing"]], height=230,
                 color=["#9DB6CE", "#3B6A96"])
    with st.expander("Помесячная таблица"):
        st.dataframe(rows.rename(columns={"month": "Месяц", "new": "Новые",
                                          "continuing": "Продолжающие",
                                          "on_therapy": "На терапии", "packs": "Упаковок",
                                          "revenue_rub": "Выручка, ₽"}), hide_index=True)
        st.download_button("Скачать допущения (CSV)",
                           pd.DataFrame([asdict(a)]).T.to_csv(header=False).encode("utf-8-sig"),
                           file_name="dopushcheniya.csv")

# ================================================================ ретроспектива
with tabs[5]:
    st.markdown("""
**Проверка гипотезы на реальных сделках.** Берём препараты, права на которые российские
компании действительно купили, и строим срез «как на дату» за 1 и 2 года до сделки:
только исследования, опубликованные до этой даты, без результатов и остановок, которые
случились позже. Если радар тогда поставил бы препарат высоко среди всех молекул —
методика выбирает то, что рынок потом действительно выбрал.
""")
    cases = backtest.load_cases()
    st.dataframe(pd.DataFrame([{
        "Препарат": c["drug"], "Разработчик": c["developer"], "Партнёр в РФ": c["partner_ru"],
        "Сделка": c["deal_date"].strftime("%d.%m.%Y"), "Область": c["area"], "Источник": c["source"],
    } for c in cases]), hide_index=True, column_config={
        "Источник": st.column_config.LinkColumn("Источник", display_text="новость")})
    r1, r2, r3 = st.columns(3)
    leads = r1.multiselect("За сколько лет до сделки", [1, 2, 3], default=[1, 2])
    window = r2.slider("Окно новых исследований, дней", 60, 365, 180, step=30)
    max_bg = r3.number_input("Максимум исследований фона", 500, 10000, 4000, step=500)
    if st.button("Запустить проверку", type="primary",
                 help="Нужен интернет. Первый запуск — 10–20 минут; потом срезы берутся "
                      "из data/backtest без сети"):
        bar = st.progress(0.0, text="Начинаю…")
        backtest.run_all(cases, tuple(sorted(leads)), window_days=int(window),
                         max_background=int(max_bg),
                         progress=lambda i, n, t: bar.progress((i - 1) / n, text=t))
        bar.progress(1.0, text="Готово")
        st.rerun()
    saved_bt = backtest.load_results()
    if saved_bt:
        res = saved_bt["results"]
        summ = backtest.summary(res)
        kk = st.columns(max(1, len(summ)))
        for col, (lead, s) in zip(kk, sorted(summ.items())):
            col.markdown(kpi(f"За {lead} г. до сделки: в топ-10%",
                             f"{s['top10']} из {s['total']}"), unsafe_allow_html=True)
        st.dataframe(pd.DataFrame([{
            "Препарат": r["drug"], "Партнёр": r["partner_ru"], "За, лет": r["lead_years"],
            "Срез на дату": r.get("cutoff", ""), "Место": r.get("rank"),
            "Из молекул": r.get("n"), "Топ, %": r.get("top_pct"), "Балл": r.get("score"),
            "Трек": r.get("track", ""), "Вывод": r["verdict"],
            "Почему такой балл": r.get("why", ""),
        } for r in res]), hide_index=True)
        st.markdown(f"<div class='soft'>Проверка от {esc(snapshots.human_dt(saved_bt['run_at']))}, "
                    f"окно {saved_bt['window_days']} дней. Срезы «как на дату» сохранены "
                    f"в data/backtest — повторный расчёт даёт тот же результат.</div>",
                    unsafe_allow_html=True)
    else:
        st.info("Проверка ещё не запускалась. Нажмите «Запустить проверку» "
                "или в консоли: python -m radar.backtest")
    with st.expander("Ограничения проверки (важно для защиты)"):
        st.markdown("""
- ClinicalTrials.gov отдаёт **текущую** версию записи: число пациентов могло измениться
  после даты отсечения. Статусы остановки и результаты, появившиеся позже, мы убираем.
- ГРЛС, патенты, рынок и ChEMBL не используются **ни для препарата, ни для фона** — все
  молекулы в равных условиях, но баллы ниже, чем в живом радаре.
- Японские и китайские реестры — только через ClinicalTrials.gov (как в мониторинге).
- Пять сделок — маленькая выборка: это проверка здравого смысла, а не статистика.
  Список дополняется в файле data/backtest_cases.csv.
""")

# ================================================================ как устроен радар
with tabs[6]:
    st.markdown('<div class="section-title">Путь данных</div>', unsafe_allow_html=True)
    st.graphviz_chart(DIAGRAM)
    st.markdown('<div class="section-title">Какие данные откуда и на что влияют</div>',
                unsafe_allow_html=True)
    st.markdown("""
| Источник | Что даёт | На какие критерии влияет | Как попадает |
|---|---|---|---|
| ClinicalTrials.gov | исследования США, Японии, Китая: фаза, статус, размер, рандомизация | клинические данные и зрелость, штрафы за отзыв и остановку | автоматически |
| WHO ICTRP | японские (jRCT, JPRN) и китайские (ChiCTR, CDE) исследования | то же | файл выгрузки |
| Drugs@FDA | одобрения и новые показания в США | клиническая зрелость | автоматически |
| ChEMBL | тип молекулы, механизм, мишень, показания, синонимы | технологичность, синтезируемость, область (бонус), склейка | кнопка или мониторинг |
| PubChem | масса, logP, доноры/акцепторы, стереоцентры | технологичность, синтезируемость | кнопка или мониторинг |
| ГРЛС | регистрация в РФ, число держателей РУ | права, свободная ниша, спрос на АФС | файл выгрузки |
| Роспатент / ЕАПВ, Orange Book | сроки и тип патентов | патентный горизонт, патент на способ | вручную / файл |
| ЕИС, «Курсор» | закупки в рублях | объём рынка РФ | вручную |
""")
    st.markdown('<div class="section-title">Четыре трека</div>', unsafe_allow_html=True)
    st.markdown("""
Каждая молекула получает балл 0–100 по каждому подходящему треку, в выпуск идёт лучший.
Клеточные продукты оцениваются только в клеточном треке, биопрепараты — без трека субстанции.

| Дженерик | Лицензия | Субстанция | Клеточный |
|---|---|---|---|
| Патентный горизонт 30 | Доступность прав 30 | Синтезируемость 30 | Близость к CAR-T 30 |
| Рынок РФ 25 | Клинические данные 25 | Спрос на АФС 25 | Клинические данные 25 |
| Технологичность 20 | Ниша в РФ 20 | Высокая активность 20 | Потребность в РФ 20 |
| Клиническая зрелость 15 | География 15 | Импортозависимость 15 | Доступность трансфера 15 |
| Свободная ниша 10 | Трансфер 10 | Патент на способ 10 | Регуляторика 10 |

**Бонус за область заказчика:** онкология и трансплантология +10; эндокринология,
кардиология, гематология, иммунология +5.
**Штрафы:** отзыв, остановка или приостановка исследования −15; отказ регулятора −20;
провал первичной конечной точки −25.
**Статусы:** данные — из источника; оценка — допущение; нет данных — пробел (0 баллов,
с подсказкой, чем заполнить); перераспределён — нет структуры, вес отдан остальным критериям.
""")

# ================================================================ ручные данные
with tabs[7]:
    st.markdown("<div class='soft'>То, чего нет в открытых API: патенты РФ/ЕАЭС, закупки, права. "
                "У каждого значения — источник, дата и тип. Молекула узнаётся по любому "
                "названию. Каждая правка пишется в журнал.</div>", unsafe_allow_html=True)
    from radar import github_sync
    if github_sync.enabled():
        st.markdown("<div class='soft'>Сайт работает в облаке: таблица общая для всей команды "
                    "и сохраняется в репозиторий на GitHub.</div>", unsafe_allow_html=True)
    edited = st.data_editor(
        manual_df, num_rows="dynamic", hide_index=True, key="manual_editor",
        column_config={
            "molecule": st.column_config.TextColumn("Молекула"),
            "field": st.column_config.SelectboxColumn("Поле", options=list(FIELDS)),
            "value": st.column_config.TextColumn("Значение"),
            "source": st.column_config.TextColumn("Источник"),
            "date": st.column_config.TextColumn("Дата"),
            "kind": st.column_config.SelectboxColumn("Тип", options=["наблюдение", "оценка"]),
        })
    if st.button("Сохранить ручные данные", type="primary"):
        try:
            st.success(f"Сохранено. Изменений в журнале: {manual.save(edited)}")
        except Exception as e:
            st.error(f"Сохранено на этом компьютере, но не отправлено на GitHub: {e}")
    with st.expander("Что можно вписать"):
        st.table(pd.DataFrame({"Поле": list(FIELDS), "Что вписать": list(FIELDS.values())}))

# ================================================================ сравнение срезов
with tabs[8]:
    if len(saved) < 2:
        st.info("Нужно минимум два сохранённых среза.")
    else:
        c1, c2 = st.columns(2)
        old_name = c1.selectbox("Старый срез", names, index=1, format_func=snapshots.human)
        new_name = c2.selectbox("Новый срез", names, index=0, format_func=snapshots.human)
        res = [compute_for(n)["molecules"] for n in (old_name, new_name)]
        diff_df = pd.DataFrame(compare_snapshots(*res))
        if diff_df.empty:
            st.write("Изменений нет.")
        else:
            st.dataframe(diff_df.rename(columns={"molecule": "Молекула", "status": "Что произошло",
                                                 "old": "Было", "new": "Стало",
                                                 "change": "Изменение", "reason": "Причина"}),
                         hide_index=True)

# ================================================================ качество
with tabs[9]:
    src = pd.DataFrame([{"Источник": k, "Состояние": v["status"], "Записей": v.get("n"),
                         "Время попытки": snapshots.human_dt(v.get("tried_at", "")),
                         "Догрузка": (f"с {v['incremental']['since']}" if v.get("incremental")
                                      else "полная"),
                         "Ошибка": v.get("error", "")}
                        for k, v in snap_meta.get("sources", {}).items()])
    st.dataframe(src, hide_index=True)
    merged = [m for m in mols if m["merge_reason"] != ["одно название"]]
    fuzzy = [m for m in merged if any("проверить" in r for r in m["merge_reason"])]
    with_auto = sum(1 for m in mols if m["auto"])
    q = st.columns(4)
    for col, (label, value) in zip(q, [("Время расчёта, с", result["seconds"]),
                                       ("Ручных правок", manual.log_count()),
                                       ("Склеено молекул", len(merged)),
                                       ("С данными ChEMBL/PubChem", with_auto)]):
        col.markdown(kpi(label, value), unsafe_allow_html=True)
    if fuzzy:
        st.warning("Склейки по схожести названий — проверьте: " +
                   ", ".join(f"{m['display']} ({', '.join(m['synonyms'][:4])})" for m in fuzzy))
    low = [m["display"] for m in mols[:20] if m["completeness"] < 50]
    if low:
        st.info("Мало данных у кандидатов из топ-20 (полнота < 50%): " + ", ".join(low) +
                ". Подсказки, чем заполнить, — на вкладке «Досье».")

# ================================================================ глобус
st.markdown('<div class="section-title" style="margin-top:28px">Где разработаны молекулы</div>',
            unsafe_allow_html=True)
pts = globe.points(mols)
on_globe, total_vis = globe.coverage(mols)
st.markdown(f"<div class='soft'>Точки — города разработчиков: красные — кандидаты из топ-5, "
            f"жёлтые — другие молекулы; высота столбика — сколько молекул из города. "
            f"Нажмите на точку, чтобы увидеть молекулы, компанию и откуда известен город. "
            f"Если несколько кандидатов из топ-5 разработаны в одном городе, красная точка одна, "
            f"а в подписи указано, сколько их. "
            f"На глобусе {on_globe} из {total_vis} молекул; у остальных город не определён — "
            f"впишите developer_city в ручные данные.</div>", unsafe_allow_html=True)
components.html(globe.html(pts), height=575)
