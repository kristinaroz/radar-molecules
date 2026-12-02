"""Справочные файлы, которые лежат в репозитории и подхватываются сами — и сайтом, и ботом.

    data/grls.xlsx (или .xls, .csv)        — выгрузка ГРЛС с grls.rosminzdrav.ru
    data/orange_book/patent.txt, products.txt — FDA Orange Book

Положите файл один раз (обновлять раз в месяц достаточно), сделайте git add / commit / push —
и критерии «Свободная ниша», «Права», «Патентный горизонт» перестанут быть «нет данных»
у всех: на сайте, у бота на GitHub и у сокомандников."""
from __future__ import annotations

import io
import zipfile
from datetime import datetime
from pathlib import Path

import requests

from . import snapshots

ORANGE_BOOK_URL = "https://www.fda.gov/media/76860/download?attachment"   # FDA: Orange Book Data Files


def grls_file() -> Path | None:
    for ext in ("xlsx", "xls", "csv"):
        p = snapshots.DATA_DIR / f"grls.{ext}"
        if p.exists():
            return p
    return None


def orange_files() -> tuple[Path, Path] | None:
    d = snapshots.DATA_DIR / "orange_book"
    pat, prod = d / "patent.txt", d / "products.txt"
    return (pat, prod) if pat.exists() and prod.exists() else None


def file_date(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime).strftime("%d.%m.%Y")


def orange_age_days() -> float | None:
    got = orange_files()
    if not got:
        return None
    return (datetime.now() - datetime.fromtimestamp(got[1].stat().st_mtime)).total_seconds() / 86400


def download_orange_book(url: str = ORANGE_BOOK_URL, session=None, timeout: int = 90) -> tuple[Path, Path]:
    """Скачивает свежий архив Orange Book с сайта FDA и раскладывает patent.txt и products.txt
    в data/orange_book/ — ручная загрузка файлов больше не нужна. FDA обновляет архив раз в месяц."""
    http = session or requests
    r = http.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (radar-molecules)"})
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        names = {Path(n).name.lower(): n for n in z.namelist()}
        if "patent.txt" not in names or "products.txt" not in names:
            raise ValueError("в архиве FDA нет patent.txt и products.txt")
        d = snapshots.DATA_DIR / "orange_book"
        d.mkdir(parents=True, exist_ok=True)
        for fname in ("patent.txt", "products.txt"):
            (d / fname).write_bytes(z.read(names[fname]))
    return d / "patent.txt", d / "products.txt"
