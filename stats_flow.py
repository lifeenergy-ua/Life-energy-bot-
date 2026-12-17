"""
Статистика для адміна (/stats): гра з монетками на сайті → тест → бот, гайд, квест, номери.

Лише чисті функції над рядками Google-таблиці (списки рядків без заголовка),
щоб їх легко було перевірити (tests/test_stats_flow.py).

Звідки дані:
- вкладка «Безкоштовний тест»: рядки сайту (Apps Script) — серед них події гри з
  джерелом home-coin-game — і рядки бота (telegram-bot) з подією «test_result (посилання з гри)»;
- вкладка «Контакти»: номери, які залишили в боті (тест, гайд, квест);
- вкладка «Квест»: одне проходження — один рядок.
"""
import re
from datetime import datetime, timedelta
from typing import Iterable, List, Optional, Sequence

GAME_SOURCE = "home-coin-game"
GAME_EVENTS = [
    ("game_first_coin", "Почали збирати монетки"),
    ("game_all_coins", "Зібрали всі 8"),
    ("game_final_shown", "Дійшли до фіналу"),
    ("game_test_click", "Натиснули «Пройти тест»"),
    ("game_test_opened", "Відкрили тест із гри"),
    ("game_test_done", "Пройшли тест із гри"),
    ("game_test_to_bot", "Перейшли з тесту в Telegram"),
    ("game_gift_click", "Натиснули «Гайд у Telegram»"),
]
FROM_GAME_RE = re.compile(r"з гри|гра на сайті", re.IGNORECASE)
PHONE_LEFT_RE = re.compile(r"номер: (підтверджено|введено вручну)")
DATE_RES = [
    (re.compile(r"\b(\d{2})\.(\d{2})\.(\d{4})\b"), lambda m: (int(m[3]), int(m[2]), int(m[1]))),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})"), lambda m: (int(m[1]), int(m[2]), int(m[3]))),
]
PERIODS = [7, 30, None]  # днів; None — увесь час


def row_date(row: Sequence[str]) -> Optional[datetime]:
    """Перша дата в рядку: 16.12.2026 19:40 або 2026-12-16T19:40…"""
    for cell in row:
        text = str(cell)
        for rx, parts in DATE_RES:
            m = rx.search(text)
            if m:
                try:
                    return datetime(*parts(m))
                except ValueError:
                    continue
    return None


def in_period(row: Sequence[str], days: Optional[int], today: datetime) -> bool:
    if days is None:
        return True
    d = row_date(row)
    return d is not None and d.date() > (today - timedelta(days=days)).date()


def _joined(row: Sequence[str]) -> str:
    return " | ".join(str(c) for c in row)


def has_event(row: Sequence[str], event: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(event)}(?![\w])", _joined(row)) is not None


def game_rows(test_rows: Iterable[Sequence[str]]) -> List[Sequence[str]]:
    return [r for r in test_rows if GAME_SOURCE in _joined(r)]


def bot_test_rows_from_game(test_rows: Iterable[Sequence[str]]) -> List[Sequence[str]]:
    return [r for r in test_rows if "telegram-bot" in _joined(r) and "посилання з гри" in _joined(r)]


def _tg_ids(rows: Iterable[Sequence[str]]) -> set:
    ids = set()
    for r in rows:
        m = re.search(r"tg:(\d+)", _joined(r))
        ids.add(m.group(1) if m else _joined(r))
    return ids


def _count(rows, pred, days, today) -> int:
    return sum(1 for r in rows if in_period(r, days, today) and pred(r))


def compute(test_rows, contact_rows, quest_rows, today: datetime) -> dict:
    """Числа для кожного періоду з PERIODS."""
    games = game_rows(test_rows)
    bot_game = bot_test_rows_from_game(test_rows)
    out = {"game": {}, "bot": {}, "quest": {}, "phones": []}
    for ev, _ in GAME_EVENTS:
        out["game"][ev] = [_count(games, lambda r, e=ev: has_event(r, e), d, today) for d in PERIODS]

    def per(rows):
        return [len(_tg_ids([r for r in rows if in_period(r, d, today)])) for d in PERIODS]

    out["bot"]["test"] = per(bot_game)
    out["bot"]["test_phone"] = per([r for r in bot_game if PHONE_LEFT_RE.search(_joined(r))])
    guide_game = [r for r in contact_rows if "гайд" in _joined(r) and FROM_GAME_RE.search(_joined(r))]
    out["bot"]["guide_phone"] = [_count(guide_game, lambda r: True, d, today) for d in PERIODS]
    phones_game = [r for r in contact_rows if FROM_GAME_RE.search(_joined(r))]
    out["bot"]["all_phones"] = [_count(phones_game, lambda r: True, d, today) for d in PERIODS]

    def col(r, i):
        return str(r[i]).strip() if len(r) > i else ""

    out["quest"]["start"] = [_count(quest_rows, lambda r: True, d, today) for d in PERIODS]
    out["quest"]["done"] = [_count(quest_rows, lambda r: col(r, 7) == "так", d, today) for d in PERIODS]
    out["quest"]["phone"] = [_count(quest_rows, lambda r: bool(col(r, 9)), d, today) for d in PERIODS]
    out["phones"] = [_count(contact_rows, lambda r: True, d, today) for d in PERIODS]
    return out


def _line(label: str, values: Sequence[int]) -> str:
    return f"{label}: {values[0]} · {values[1]} · {values[2]}"


def message(stats: dict) -> str:
    g, b, q = stats["game"], stats["bot"], stats["quest"]
    lines = ["📊 Статистика", "(7 днів · 30 днів · увесь час)", "", "🎮 Гра з монетками на сайті"]
    lines += [_line(label, g[ev]) for ev, label in GAME_EVENTS]
    lines += [
        "",
        "🤖 У боті — люди, які прийшли з гри",
        _line("Отримали результат тесту", b["test"]),
        _line("Залишили номер після тесту", b["test_phone"]),
        _line("Залишили номер за гайд", b["guide_phone"]),
        _line("Усього номерів із гри", b["all_phones"]),
        "",
        "🔎 Квест «Куди поділися 20 000?»",
        _line("Почали", q["start"]),
        _line("Дійшли до кінця", q["done"]),
        _line("Залишили номер", q["phone"]),
        "",
        _line("📱 Нових номерів у боті загалом", stats["phones"]),
        "",
        "ℹ️ «Гра на сайті» — це натискання, а не унікальні люди. "
        "«У боті» — унікальні люди за Telegram ID.",
    ]
    if not any(any(v) for v in g.values()):
        lines.append("Подій гри в таблиці поки немає: або ще ніхто не грав, або скрипт таблиці "
                     "не записує події гри (джерело home-coin-game).")
    return "\n".join(lines)
