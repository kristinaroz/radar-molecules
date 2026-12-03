"""Интерактивный бот: топ-5/10, «следить», только мой список, карточки, доступ, фильтр рассылки."""
from types import SimpleNamespace

from radar import bot, digest

STATE = {f"Drug{i}": {"score": 100 - i * 5, "track": "Лицензия", "areas": ["онкология"],
                      "events": [], "url": "", "synonyms": [f"drug{i}", f"code-{i}"],
                      "hidden": False} for i in range(1, 13)}
STATE["Hidden"] = {"score": 99, "track": "x", "areas": [], "events": [], "url": "",
                   "synonyms": [], "hidden": True}
GROUP = "-100500"


class FakeTG:
    def __init__(self, updates=None, member="member"):
        self.calls, self.updates, self.member = [], list(updates or []), member

    def call(self, method, files=None, **params):
        self.calls.append((method, params, files))
        if method == "getUpdates":
            return self.updates.pop(0) if self.updates else []
        if method == "getChatMember":
            return {"status": self.member}
        return {"message_id": 1}

    def sent(self, method="sendMessage"):
        return [p for m, p, _ in self.calls if m == method]


def msg(text, chat_id=GROUP, type_="supergroup", user=7):
    return {"update_id": 1, "message": {"chat": {"id": int(chat_id), "type": type_, "title": "Команда"},
                                        "from": {"id": user}, "text": text}}


def cb(data, chat_id=GROUP):
    return {"update_id": 2, "callback_query": {"id": "q", "data": data, "from": {"id": 7},
                                               "message": {"message_id": 5,
                                                           "chat": {"id": int(chat_id), "type": "supergroup"}}}}


def run(update, st, tg=None):
    tg = tg or FakeTG()
    bot.handle(update, tg, st, bot.ranking(STATE), {}, [GROUP])
    return tg


def test_ranking_skips_hidden_and_sorts():
    items = bot.ranking(STATE)
    assert [it["name"] for it in items[:2]] == ["Drug1", "Drug2"]
    assert "Hidden" not in [it["name"] for it in items]


def test_top5_shows_five_with_toggle_buttons():
    st = {"offset": 0, "chats": {}}
    tg = run(msg("/top5@radar_bot"), st)
    p = tg.sent()[0]
    assert "Топ-5" in p["text"] and "Drug5" in p["text"] and "Drug6" not in p["text"]
    datas = [b["callback_data"] for row in p["reply_markup"]["inline_keyboard"] for b in row]
    assert f"t:5:{bot.key('Drug1')}" in datas and "wt:5" in datas


def test_toggle_watch_switches_to_only_my_list_and_back():
    st = {"offset": 0, "chats": {}}
    tg = run(cb(f"t:5:{bot.key('Drug2')}"), st)
    cs = st["chats"][GROUP]
    assert cs["watch"] == ["Drug2"] and cs["mode"] == "watch"
    assert tg.sent("editMessageText") and "⭐" in tg.sent("editMessageText")[0]["text"]
    run(cb(f"t:5:{bot.key('Drug2')}"), st)                     # второе нажатие — убрать
    assert cs["watch"] == [] and cs["mode"] == "all"


def test_watch_whole_top10_and_all_command_keeps_list():
    st = {"offset": 0, "chats": {}}
    run(cb("wt:10"), st)
    cs = st["chats"][GROUP]
    assert len(cs["watch"]) == 10 and cs["mode"] == "watch"
    run(msg("/all"), st)
    assert cs["mode"] == "all" and len(cs["watch"]) == 10        # опцию можно выключить
    run(msg("/only"), st)
    assert cs["mode"] == "watch"
    run(msg("/clear"), st)
    assert cs["watch"] == [] and cs["mode"] == "all"


def test_watch_by_name_synonym_and_unwatch():
    st = {"offset": 0, "chats": {}}
    run(msg("/watch code-3"), st)
    assert st["chats"][GROUP]["watch"] == ["Drug3"]
    run(msg("/unwatch drug3"), st)
    assert st["chats"][GROUP]["watch"] == []


def test_card_command_sends_only_pdf():
    st = {"offset": 0, "chats": {}}
    tg = run(msg("/card HMPL-306"), st)
    assert tg.sent() == []                                    # без текста карточки в чате
    doc = [(p, f) for m, p, f in tg.calls if m == "sendDocument"]
    name, data, mime = doc[0][1]["document"]
    assert name.endswith(".pdf") and data[:4] == b"%PDF" and mime == "application/pdf"


def test_private_chat_needs_group_membership():
    st = {"offset": 0, "chats": {}}
    tg = run(msg("/top5", chat_id="42", type_="private"), st, FakeTG(member="left"))
    assert "Нет доступа" in tg.sent()[0]["text"] and "42" not in st["chats"]
    tg = run(msg("/top5", chat_id="42", type_="private"), st, FakeTG(member="member"))
    assert "Топ-5" in tg.sent()[0]["text"] and st["chats"]["42"]["private"] is True


def test_group_ignores_plain_text_private_chat_searches():
    st = {"offset": 0, "chats": {}}
    assert run(msg("просто разговор"), st).calls == []
    tg = run(msg("drug4", chat_id="42", type_="private"), st)
    assert "Нашёл" in tg.sent()[-1]["text"]


def test_poll_once_processes_and_confirms(tmp_path, monkeypatch):
    real = bot.ranking
    monkeypatch.setattr(bot, "ranking", lambda state=None: real(STATE))
    path = tmp_path / "subs.json"
    upd = [dict(msg("/top5"), update_id=10), dict(cb("wt:5"), update_id=11)]
    tg = FakeTG(updates=[upd, []])
    n = bot.poll(tg, [GROUP], once=True, log=lambda *_: None, state_path=path)
    st = bot.load_state(path)
    assert n == 2 and st["offset"] == 12 and len(st["chats"][GROUP]["watch"]) == 5
    assert [p["offset"] for m, p, _ in tg.calls if m == "getUpdates"] == [0, 12]


def test_poll_exits_quietly_if_bot_runs_elsewhere(tmp_path):
    class Busy(FakeTG):
        def call(self, method, files=None, **params):
            raise RuntimeError("Telegram getUpdates: 409 Conflict")
    assert bot.poll(Busy(), [GROUP], once=True, log=lambda *_: None,
                    state_path=tmp_path / "s.json") == 0


def test_digest_filters_changes_by_watchlist_and_synonyms():
    ch = {"new": [{"name": "Drug1"}, {"name": "Drug9"}], "up": [{"name": "Drug2"}],
          "down": [], "alerts": [{"name": "Drug3"}]}
    out = digest.filter_changes(ch, ["Drug1", "Drug3"], STATE)
    assert [i["name"] for i in out["new"]] == ["Drug1"] and out["up"] == []
    assert [i["name"] for i in out["alerts"]] == ["Drug3"]
    renamed = dict(STATE, DrugX={**STATE["Drug2"]})             # переименование после склейки
    assert digest.filter_changes({"up": [{"name": "DrugX"}]}, ["Drug2"], renamed)["up"]


def test_recipients_groups_plus_private_subscribers():
    st = {"offset": 0, "chats": {GROUP: {"mode": "watch", "watch": ["Drug1"]},
                                 "42": {"mode": "all", "watch": [], "private": True}}}
    rec = dict(bot.recipients([GROUP], st))
    assert rec[GROUP]["watch"] == ["Drug1"] and "42" in rec


def test_monitor_message_only_for_watchlist():
    import monitor
    args = SimpleNamespace(days=30, top=5, site_url="")
    ch = {"new": [{"name": "Drug1", "score": 95, "track": "Лицензия", "areas": [], "url": "",
                   "reason": ""}], "up": [{"name": "Drug7", "score": 65, "track": "Лицензия",
                                            "areas": [], "url": "", "reason": "", "old": 50}],
          "down": [], "alerts": []}
    text = monitor.message_for(ch, STATE, ["Drug1"], args, ["США"], 12, {})
    assert "ваш список" in text and "Drug1" in text and "Drug7" not in text
    assert "Ваш список" in text and "Топ-5" not in text
    full = monitor.message_for(ch, STATE, [], args, ["США"], 12, {})
    assert "Drug7" in full and "топ-5" in full
