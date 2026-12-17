"""
Фінансовий тест «Де мої гроші?» — логіка для бота.

Сайт (marathon.html#test) відкриває бота посиланням
    https://t.me/LifeEnergyUA_bot?start=t_<5 цифр>_<пріоритет>
де 5 цифр — бали за запитання 1–5 (кожна 2, 1 або 0), а пріоритет — відповідь
на 6-те запитання (1, 2 або 3). Приклад: t_21012_2 → бал 6, «Стабільний».

Тут лише чисті функції без Telegram і без Google Sheets, щоб їх було легко
перевіряти (див. tests/test_test_flow.py).
"""
import re
from dataclasses import dataclass
from typing import List, Optional

# Необов'язковий хвіст _g — людина прийшла на тест із гри з монетками на головній
CODE_RE = re.compile(r"^t_([0-2]{5})_([1-3])(?:_(g))?$")

QUESTION_KEYS = ["облік", "подушка", "план", "відкладання", "впевненість"]

PRIORITY_LABELS = {
    1: "Навести лад у своїх грошах",
    2: "Відкладати й інвестувати",
    3: "Професія фінансового радника",
}


@dataclass(frozen=True)
class Level:
    name: str
    low: int
    high: int
    description: str


LEVELS = [
    Level(
        "Хаотичний", 0, 3,
        "Гроші «зникають», і незрозуміло куди. Витрати без плану, резерву немає, частину "
        "доходу можуть забирати кредити. Так буває у багатьох, і це не вирок. "
        "Перший крок — побачити свої гроші.",
    ),
    Level(
        "Стабільний", 4, 7,
        "На життя вистачає, але гроші поки не працюють на вас: подушки мало, плану немає. "
        "Це найчастіша точка старту. Перший крок — відкладати системно, а не те, що лишилося.",
    ),
    Level(
        "Свідомий", 8, 10,
        "У вас є облік, подушка і план. Наступний крок — захистити сім'ю від втрати доходу "
        "і розумно інвестувати.",
    ),
]

SCALE_TEXT = (
    "Уся шкала:\n"
    "0–3 · Хаотичний. Витрати без плану, резерву немає.\n"
    "4–7 · Стабільний. Доходи й витрати збалансовані, накопичень мало.\n"
    "8–10 · Свідомий. Є план, дисципліна, гроші розділені на два рахунки.\n\n"
    "Рівень — це не оцінка вас. Це карта: з чого почати."
)

TIPS = {
    "облік": "Запишіть усі витрати за 7 днів, навіть каву. У неділю розкладіть їх на 5 груп: "
             "житло, їжа, транспорт, кредити, інше.",
    "подушка": "Порахуйте, скільки вам треба на 1 місяць життя: це перша ціль. У день доходу "
               "переказуйте хоча б 5% на окрему картку.",
    "план": "На одному аркуші запишіть 3 цілі на рік, суму для кожної і скільки на неї "
            "відкладати щомісяця.",
    "відкладання": "Відкладайте в день зарплати, а не те, що лишилося в кінці місяця. "
                   "Налаштуйте автопереказ на окремий рахунок.",
    "впевненість": "Тривога меншає, коли є цифри. Почніть з обліку й подушки: вони дають "
                   "відчуття опори.",
}
ALL_GOOD_TIP = "Тримайте курс. Наступний крок — захист доходу й довгострокові інвестиції малими сумами."

NEXT_STEP_TEXT = (
    "Хочете перевірити, як це працює на практиці? Марафон «Фітнес-фінанс»: 6 тижнів, "
    "щодня одна проста дія і трекер прогресу."
)
START_NOTE = "«Старт» — це основи фінансової грамотності і знайомство з професією радника."

ASK_SCORE_TEXT = "Введіть ваш бал із тесту, число від 0 до 10. Ще не проходили тест?"
ASK_SCORE_RETRY = "Будь ласка, надішліть лише число від 0 до 10 — ваш бал із тесту."

REMINDER_TEXT = "Встигли спробувати пораду з пам'ятки? Якщо є питання — напишіть Ірині."

# Кнопки наступного кроку: ключ → підпис
BUTTONS = {
    "marathon": "Спробувати марафон — 51 грн",
    "start": "Програма «Старт» — 1777 грн",
    "irina": "Запитати Ірину",
}
BUTTON_CRM_LABELS = {"marathon": "марафон", "start": "Старт", "irina": "Ірина"}


@dataclass
class TestResult:
    answers: Optional[List[int]]  # None, якщо бал введено вручну
    priority: Optional[int]       # None, якщо невідомо
    score: int
    level: Level
    code: str = ""
    from_game: bool = False


def level_for(score: int) -> Level:
    for lvl in LEVELS:
        if lvl.low <= score <= lvl.high:
            return lvl
    raise ValueError(f"score out of range: {score}")


def parse_code(code: str) -> Optional[TestResult]:
    """t_21012_2 → TestResult; будь-що інше → None."""
    m = CODE_RE.match((code or "").strip())
    if not m:
        return None
    answers = [int(c) for c in m.group(1)]
    priority = int(m.group(2))
    score = sum(answers)
    return TestResult(answers, priority, score, level_for(score), code.strip(), from_game=bool(m.group(3)))


def parse_manual_score(text: str) -> Optional[TestResult]:
    t = (text or "").strip()
    if not re.fullmatch(r"\d{1,2}", t):
        return None
    score = int(t)
    if not 0 <= score <= 10:
        return None
    return TestResult(None, None, score, level_for(score))


def memo_tips(answers: List[int]) -> List[str]:
    """Поради лише за слабкими запитаннями (0 або 1 бал), не більше трьох, спершу ті, де 0."""
    weak = [(a, i) for i, a in enumerate(answers) if a < 2]
    weak.sort(key=lambda x: (x[0], x[1]))
    return [TIPS[QUESTION_KEYS[i]] for _, i in weak[:3]]


def message_result(r: TestResult) -> str:
    return f"Ваш бал — {r.score} із 10. Ваш рівень — {r.level.name}.\n\n{r.level.description}"


def message_scale(r: TestResult) -> str:
    text = SCALE_TEXT
    if r.answers is None:
        return text
    tips = memo_tips(r.answers)
    text += "\n\nВаша пам'ятка:\n"
    if tips:
        text += "\n".join(f"{n}. {tip}" for n, tip in enumerate(tips, 1))
    else:
        text += ALL_GOOD_TIP
    return text


def start_first(r: TestResult) -> bool:
    return r.level.name == "Свідомий" or r.priority == 3


def message_next_step(r: TestResult) -> str:
    return NEXT_STEP_TEXT + ("\n\n" + START_NOTE if start_first(r) else "")


def button_order(r: TestResult) -> List[str]:
    """За замовчуванням марафон перший; «Свідомий» або пріоритет 3 — «Старт» перший."""
    return ["start", "marathon", "irina"] if start_first(r) else ["marathon", "start", "irina"]
