"""Справочные файлы, которые лежат в репозитории и подхватываются сами — и сайтом, и ботом.

    data/grls.xlsx (или .xls, .csv)        — выгрузка ГРЛС с grls.rosminzdrav.ru
    data/orange_book/patent.txt, products.txt — FDA Orange Book

Положите файл один раз (обновлять раз в месяц достаточно), сделайте git add / commit / push —
и критерии «Свободная ниша», «Права», «Патентный горизонт» перестанут быть «нет данных»
у всех: на сайте, у бота на GitHub и у сокомандников."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import snapshots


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
