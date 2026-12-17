from datetime import datetime

import stats_flow as sf

TODAY = datetime(2026, 12, 20, 12, 0)

TEST_ROWS = [
    # рядки сайту (Apps Script) — події гри
    ["19.12.2026 10:00", "", "", "", "", "", "home-coin-game", "2026-12-19T10:00:00Z", "game_first_coin"],
    ["19.12.2026 10:01", "", "", "", "", "", "home-coin-game", "2026-12-19T10:01:00Z", "game_test_click"],
    ["01.12.2026 10:01", "", "", "", "", "", "home-coin-game", "2026-12-01T10:01:00Z", "game_test_click"],
    ["01.10.2026 10:01", "", "", "", "", "", "home-coin-game", "2026-10-01T10:01:00Z", "game_test_clicks"],
    ["19.12.2026 10:03", "", "", "", "", "", "test-v3", "2026-12-19T10:03:00Z", "test_result"],
    # рядки бота
    ["19.12.2026 10:05", "@olena", "tg:11", "Стабільний", 6, "2,1,0,1,2", "telegram-bot", "",
     "test_result (посилання з гри); попросили номер; номер: підтверджено"],
    ["19.12.2026 11:05", "@olena", "tg:11", "Стабільний", 6, "2,1,0,1,2", "telegram-bot", "",
     "test_result (посилання з гри); номер: вже був"],
    ["18.12.2026 10:05", "@ira", "tg:12", "Хаотичний", 2, "", "telegram-bot", "",
     "test_result (посилання з гри); попросили номер; номер: відмова"],
    ["18.12.2026 10:05", "@max", "tg:13", "Свідомий", 9, "", "telegram-bot", "", "test_result (посилання)"],
]
CONTACTS = [
    ["19.12.2026 10:06", "@olena", "11", "Олена", "+380671112233", "так", "тест «Де мої гроші?»",
     "бал 6, рівень Стабільний, з гри на сайті"],
    ["10.12.2026 09:00", "@n", "14", "Наталія", "+380501112233", "так", "гайд «Фінансова опора»",
     "гра на сайті: подарунок за 8 монет"],
    ["10.12.2026 09:00", "@q", "15", "Ірина", "+380931112233", "так", "квест «Куди поділися 20 000?»",
     "профіль «Стратегиня»"],
]
QUEST = [
    ["19.12.2026 09:00", "@q", "15", "група", "В, А", "", "", "ні (сцена 3)", "", ""],
    ["10.12.2026 09:00", "@q", "15", "група", "…", "3 / 0 / 0 / 3", "Стратегиня", "так", "гайд", "+380931112233"],
]


def test_row_date_formats():
    assert sf.row_date(["16.12.2026 19:40", "x"]) == datetime(2026, 12, 16)
    assert sf.row_date(["", "2026-12-16T19:40:00Z"]) == datetime(2026, 12, 16)
    assert sf.row_date(["немає дати"]) is None


def test_event_match_is_exact():
    assert sf.has_event(TEST_ROWS[1], "game_test_click")
    assert not sf.has_event(TEST_ROWS[3], "game_test_click")


def test_compute_periods():
    st = sf.compute(TEST_ROWS, CONTACTS, QUEST, TODAY)
    assert st["game"]["game_first_coin"] == [1, 1, 1]
    assert st["game"]["game_test_click"] == [1, 2, 2]
    assert st["bot"]["test"] == [2, 2, 2]          # унікальні люди з гри: tg:11, tg:12
    assert st["bot"]["test_phone"] == [1, 1, 1]    # лише tg:11 залишила номер
    assert st["bot"]["guide_phone"] == [0, 1, 1]
    assert st["bot"]["all_phones"] == [1, 2, 2]
    assert st["quest"] == {"start": [1, 2, 2], "done": [0, 1, 1], "phone": [0, 1, 1]}
    assert st["phones"] == [1, 3, 3]


def test_message_text():
    text = sf.message(sf.compute(TEST_ROWS, CONTACTS, QUEST, TODAY))
    assert "Натиснули «Пройти тест»: 1 · 2 · 2" in text
    assert "Отримали результат тесту: 2 · 2 · 2" in text
    assert "Подій гри в таблиці поки немає" not in text
    empty = sf.message(sf.compute([], [], [], TODAY))
    assert "Подій гри в таблиці поки немає" in empty
