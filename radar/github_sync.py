"""Общие ручные данные для сайта в облаке (Streamlit Community Cloud).

Диск облачного сайта временный: после перезапуска всё, что вписали на сайте, пропало бы.
Поэтому в облаке ручные данные читаются из репозитория на GitHub и при сохранении
записываются туда же (коммитом через GitHub API). Так у всей команды одна таблица.

Включается тремя настройками (в Streamlit Cloud: Settings → Secrets):
    RADAR_GITHUB_TOKEN = "github_pat_..."     # fine-grained токен: Contents — Read and write
    RADAR_GITHUB_REPO  = "kristinaroz/radar-molecules"
    RADAR_GITHUB_BRANCH = "master"
На своём компьютере эти настройки не нужны: там работает обычный git pull / push.
"""
from __future__ import annotations

import base64
import os

import requests

API = "https://api.github.com"
KEYS = ("RADAR_GITHUB_TOKEN", "RADAR_GITHUB_REPO", "RADAR_GITHUB_BRANCH")


def config() -> dict:
    cfg = {k: os.environ.get(k, "") for k in KEYS}
    if not (cfg["RADAR_GITHUB_TOKEN"] and cfg["RADAR_GITHUB_REPO"]):
        try:                                   # Streamlit Cloud кладёт настройки в st.secrets
            import streamlit as st
            for k in KEYS:
                cfg[k] = cfg[k] or str(st.secrets.get(k, ""))
        except Exception:                      # нет streamlit или нет secrets.toml
            pass
    cfg["RADAR_GITHUB_BRANCH"] = cfg["RADAR_GITHUB_BRANCH"] or "master"
    return cfg


def enabled() -> bool:
    c = config()
    return bool(c["RADAR_GITHUB_TOKEN"] and c["RADAR_GITHUB_REPO"])


def _headers(c: dict) -> dict:
    return {"Authorization": f"Bearer {c['RADAR_GITHUB_TOKEN']}",
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}


def get_file(path: str, timeout: int = 20) -> tuple[str | None, str | None]:
    """Текст файла из репозитория и его sha (нужен для записи). (None, None) — файла нет."""
    c = config()
    r = requests.get(f"{API}/repos/{c['RADAR_GITHUB_REPO']}/contents/{path}",
                     params={"ref": c["RADAR_GITHUB_BRANCH"]}, headers=_headers(c),
                     timeout=timeout)
    if r.status_code == 404:
        return None, None
    r.raise_for_status()
    data = r.json()
    return base64.b64decode(data["content"]).decode("utf-8"), data["sha"]


def put_file(path: str, text: str, message: str, timeout: int = 30) -> None:
    """Записывает файл коммитом. Если кто-то успел изменить его — берёт свежий sha и повторяет."""
    c = config()
    for attempt in range(2):
        _, sha = get_file(path)
        body = {"message": message, "branch": c["RADAR_GITHUB_BRANCH"],
                "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}
        if sha:
            body["sha"] = sha
        r = requests.put(f"{API}/repos/{c['RADAR_GITHUB_REPO']}/contents/{path}",
                         json=body, headers=_headers(c), timeout=timeout)
        if r.status_code == 409 and attempt == 0:
            continue
        r.raise_for_status()
        return
