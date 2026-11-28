"""Профиль «Изварино Фарма» как конфигурация радара.

Все числа здесь — настройки, их можно менять на странице. Источники фактов о компании —
в README (раздел «Профиль заказчика»).
"""
from __future__ import annotations

import re

# Области: основные (ядро компании) и смежные (портфель и близкие компетенции).
AREAS = {
    "Онкология": {"level": "core", "pattern":
        r"cancer|carcinoma|tumou?r|neoplas|lymphoma|leuka?emia|myeloma|sarcoma|melanoma|"
        r"glioma|glioblastoma|metasta|malignan|nsclc|sclc|oncolog|рак|опухол|лимфом|лейкоз"},
    "Трансплантология": {"level": "core", "pattern":
        r"transplant|graft|gvhd|rejection|трансплант"},
    "Эндокринология": {"level": "adjacent", "pattern":
        r"diabet|obesity|thyroid|endocrin|cushing|acromegal|hypogonad|osteopor|диабет|ожирен"},
    "Кардиология": {"level": "adjacent", "pattern":
        r"heart|cardi|hypertens|atrial|stroke|thrombo|coronary|myocard|dyslipid|"
        r"hypercholesterol|сердц|инсульт|гипертон"},
    "Гематология": {"level": "adjacent", "pattern":
        r"an(a)?emia|thrombocytopeni|\bitp\b|hemophil|haemophil|myelodysplas|neutropeni|"
        r"анеми|тромбоцитопен"},
    "Иммунология и аутоиммунные": {"level": "adjacent", "pattern":
        r"lupus|rheumatoid|psoria|crohn|colitis|sclerosis|autoimmun|vasculitis|"
        r"волчанк|ревмат|псориаз"},
}

DEFAULT_BONUS = {"core": 10, "adjacent": 5}

# Штрафы применяются к итоговому баллу любого трека (спецификация, блок 8).
DEFAULT_PENALTIES = {
    "withdrawn": 15,          # отзыв исследования
    "stopped": 15,            # остановка (terminated)
    "suspended": 15,          # приостановка
    "refusal": 20,            # отказ регулятора или отзыв заявки
    "primary_failed": 25,     # отрицательный результат по первичной конечной точке
}

# Высокоактивные субстанции: у компании есть лицензия — это плюс.
HIGH_ACTIVITY_AREAS = {"Онкология", "Трансплантология"}

# Каналы трансфера: у компании действующий канал из Китая (CAR-T, Cygenta).
DEVELOPER_GEO_POINTS = {"Китай": 15, "Япония": 10, "США": 5}


def detect_areas(conditions: list[str]) -> list[str]:
    text = " ".join(conditions).lower()
    return [name for name, a in AREAS.items() if re.search(a["pattern"], text)]


def area_bonus(areas: list[str], bonus: dict | None = None) -> tuple[int, str]:
    """Бонус за область заказчика: берётся наибольший, не суммируется."""
    b = {**DEFAULT_BONUS, **(bonus or {})}
    core = [a for a in areas if AREAS[a]["level"] == "core"]
    adjacent = [a for a in areas if AREAS[a]["level"] == "adjacent"]
    if core:
        return b["core"], f"основная область ({', '.join(core)})"
    if adjacent:
        return b["adjacent"], f"смежная область ({', '.join(adjacent)})"
    return 0, ""
