"""Каждый тест работает в своей временной папке данных — реальные срезы и кеш не трогаются."""
import pytest

from radar import ai_agent, bot, digest, enrich, evidence_store, manual, snapshots, telegram


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshots, "DATA_DIR", tmp_path)
    monkeypatch.setattr(snapshots, "SNAPSHOT_DIR", tmp_path / "snapshots")
    monkeypatch.setattr(enrich, "DATA_DIR", tmp_path)
    monkeypatch.setattr(enrich, "CACHE", tmp_path / "enrich_cache.json")
    monkeypatch.setattr(digest, "STATE", tmp_path / "monitor" / "state.json")
    monkeypatch.setattr(manual, "DATA_DIR", tmp_path)
    monkeypatch.setattr(manual, "STORE", tmp_path / "manual_inputs.csv")
    monkeypatch.setattr(manual, "LOG", tmp_path / "manual_log.csv")
    monkeypatch.setattr(evidence_store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(evidence_store, "STORE", tmp_path / "evidence.csv")
    monkeypatch.setattr(evidence_store, "LOG", tmp_path / "evidence_log.csv")
    monkeypatch.setattr(telegram, "ENV_FILE", tmp_path / ".env")   # настоящий .env не читаем
    monkeypatch.setattr(bot, "STATE", tmp_path / "bot" / "subscriptions.json")
    monkeypatch.setattr(bot, "CARDS", tmp_path / "cards" / "cards.json")
    monkeypatch.setattr(ai_agent, "AI_DIR", tmp_path / "ai")          # демо-находки остаются видны
    monkeypatch.delenv("YANDEX_API_KEY", raising=False)
    monkeypatch.delenv("RADAR_LLM_API_KEY", raising=False)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    for k in ("RADAR_GITHUB_TOKEN", "RADAR_GITHUB_REPO", "RADAR_GITHUB_BRANCH"):
        monkeypatch.delenv(k, raising=False)
    yield tmp_path
