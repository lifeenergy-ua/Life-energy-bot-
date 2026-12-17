"""
Life Energy — Telegram sales bot
=================================
Handles the first-contact conversation with a lead: greets them, finds out
what they're interested in, recommends a package, books them for a free
diagnostic consultation, logs everything to Google Sheets, and hands the
lead off to a real person (Ірина / partner) for the live conversation.

The bot NEVER closes a sale or gives final pricing commitments by itself —
its only job is to qualify, inform, and schedule. Every "ready" lead is
pushed to the admin's Telegram chat so a human can take over.
"""
import asyncio
import logging
import os
import re
import traceback
from urllib.parse import quote
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta

from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from sheets import (
    INTEREST_LABELS, TIME_LABELS, find_contact, log_contact, log_lead, log_test, quest_start,
    quest_update, read_stats_rows, update_lead_status, update_test_button, update_test_event,
)
import quest_flow
import stats_flow
import test_flow

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
# httpx на рівні INFO пише в лог повну адресу запиту разом із токеном бота
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "1249711052")

# Посилання для фінансового тесту (можна змінити змінними середовища на Railway)
SITE_URL = os.environ.get("SITE_URL", "https://lifeenergy-ua.github.io/life-energy-site")
TEST_URL = os.environ.get("TEST_URL", SITE_URL + "/marathon.html#test")
MARATHON_URL = os.environ.get("MARATHON_URL", SITE_URL + "/marathon.html#marathon")
START_PAY_URL = os.environ.get("START_PAY_URL", "https://surl.li/jvuldg")
START_PAGE_URL = os.environ.get("START_PAGE_URL", SITE_URL + "/start.html")
IRINA_URL = os.environ.get("IRINA_URL", "https://t.me/IrinaDemydova")
GUIDE_URL = os.environ.get("GUIDE_URL", SITE_URL + "/guide.html")
KYIV = ZoneInfo("Europe/Kyiv")
TEST_REMINDER_AFTER = timedelta(days=2)
GATE_REMINDER_AFTER = timedelta(days=2)
QUEST_RESUME_AFTER = timedelta(hours=24)
QUEST_REMINDER_AFTER = timedelta(days=2)

# ---------------------------------------------------------------------------
# Conversation states
# ---------------------------------------------------------------------------
CHOOSING_INTEREST, ASK_TIME, ASK_NAME, ASK_CONTACT, DIRECT_SURVEY, ASK_SCORE = range(6)

# ---------------------------------------------------------------------------
# Copy — pulled directly from the Life Energy administrator playbook
# ---------------------------------------------------------------------------
WELCOME = (
    "Добрий день! 😊\n"
    "Дякуємо за ваш інтерес до екосистеми Life Energy.\n"
    "Підкажіть, будь ласка, що саме вас зацікавило?"
)

INTEREST_OPTIONS = [
    ("literacy", "🔹 Фінансова грамотність"),
    ("income", "🔹 Додатковий дохід"),
    ("career", "🔹 Нова професія"),
    ("invest", "🔹 Інвестування"),
    ("business", "🔹 Розвиток бізнесу"),
    ("unsure", "🤔 Ще не знаю, що обрати"),
]

INTEREST_REPLIES = {
    "unsure": (
        "Чудово.\nСаме для таких випадків ми проводимо безкоштовно "
        "«Діагностику фінансового потенціалу Life Energy».\n\n"
        "За 10–15 хвилин консультант допоможе:\n"
        "✔ оцінити вашу поточну фінансову ситуацію;\n"
        "✔ визначити ваші цілі;\n"
        "✔ підібрати програму, яка буде максимально корисною саме для вас.\n\n"
        "Консультація безкоштовна та ні до чого не зобов'язує."
    ),
    "literacy": (
        "Дякую.\nЯкраз для цього в екосистемі Life Energy є навчальна програма, яка допомагає:\n"
        "✔ навчитися керувати особистими фінансами;\n"
        "✔ планувати бюджет;\n"
        "✔ створювати фінансовий резерв;\n"
        "✔ формувати власний капітал.\n\n"
        "Щоб зрозуміти, чи саме ця програма буде для вас найкращою, пропонуємо коротку "
        "безкоштовну консультацію."
    ),
    "income": (
        "Чудово.\nБагато наших учасників починали саме з такого запиту.\n"
        "В екосистемі Life Energy є програма, яка допомагає опанувати професію фінансового "
        "консультанта та створити додаткове джерело доходу.\n\n"
        "Спочатку ми проводимо коротку консультацію, щоб зрозуміти, чи цей напрям відповідає "
        "вашим цілям."
    ),
    "career": (
        "Дякую за відповідь.\nВ екосистемі Life Energy є програма, яка допомагає опанувати "
        "професію фінансового консультанта та створити додаткове джерело доходу.\n\n"
        "На консультації ми розповімо:\n"
        "✔ як проходить навчання;\n"
        "✔ які компетенції отримують учасники;\n"
        "✔ як відбувається супровід;\n"
        "✔ які можливості професійного розвитку відкриває екосистема Life Energy."
    ),
    "invest": (
        "Дякую.\nІнвестиційний напрямок входить до наших програм «Фінансовий радник» та "
        "«Professional & Leader» — там є окремий модуль про фінансові інструменти, включно з "
        "інвестиціями та криптовалютою.\n\n"
        "Пропонуємо коротку безкоштовну консультацію, щоб підібрати правильний рівень."
    ),
    "business": (
        "Дякую.\nДля підприємців і керівників ми маємо окремий напрямок розвитку, який "
        "допомагає систематизувати фінанси, масштабувати діяльність та розвивати лідерські "
        "компетенції.\n\n"
        "Після короткої консультації зможемо рекомендувати програму, яка найбільше "
        "відповідатиме вашим цілям."
    ),
}

# Три окремі вкладки головного меню
MENU_MARATHON, MENU_PROGRAM, MENU_ANALYSIS = "menu_marathon", "menu_program", "menu_analysis"
MENU_OPTIONS = [
    (MENU_MARATHON, "🏁 Марафон «Фітнес-фінанс»"),
    (MENU_PROGRAM, "💡 Програма «Сам собі фінансовий радник»"),
    (MENU_ANALYSIS, "📊 Запис на фінансовий аналіз"),
]

MARATHON_TEXT = (
    "🏁 Марафон «Фітнес-фінанс»\n\n"
    "6 тижнів, по 6 маленьких дій на тиждень: побачити свої гроші, розібрати завали, "
    "відкласти першу суму і поставити ціль на рік. Трекер прогресу і Telegram-канал учасників.\n\n"
    "Вартість — 51 грн.\n"
    "1. Оплатіть 51 грн на сторінці марафону.\n"
    "2. Надішліть чек Ірині — у відповідь отримаєте код доступу й посилання на канал.\n"
    "3. Введіть код на сторінці — і марафон відкриється."
)

PROGRAM_TEXT = (
    "💡 Програма «Старт»: стань сам собі фінансовим радником\n\n"
    "За 1,5 місяця ви робите собі фінансовий аналіз, складаєте план закриття кредитів, "
    "рахуєте подушку безпеки й розбираєтеся, куди вкладати так, щоб не надурили. "
    "На виході — фінансовий календар на рік в Excel і сертифікат Life Energy.\n\n"
    "✔ 7 модулів, уроки в записі, жива зустріч щотижня\n"
    "✔ чат учасників і супровід куратора\n"
    "✔ бонус: «Фінансовий навігатор» на рік і перші кроки в професії фінансового радника\n\n"
    "Вартість — 1777 грн, доступ до матеріалів 3 місяці. На сторінці оплати «Life Energy» "
    "введіть суму 1777 грн і надішліть чек Ірині."
)

ANALYSIS_TEXT = (
    "📊 Особистий фінансовий аналіз\n\n"
    "Повна картина ваших фінансів: доходи, витрати, борги, заощадження, ризики й цілі — "
    "і план, що робити далі. Ірина Демидова робить фінансові аналізи з 2013 року, "
    "понад 2000 аналізів в Україні та Німеччині.\n\n"
    "Вартість — 1500 грн. Це 2 зустрічі приблизно по 1,5 години, онлайн або офлайн в Одесі. Можлива корекція через 6 місяців.\n\n"
    "Залиште контакт — і ми домовимося про зручний час."
)

TIME_OPTIONS = [
    ("today", "Сьогодні"),
    ("tomorrow", "Завтра"),
    ("week", "Цього тижня"),
    ("text", "Краще напишіть мені текстом"),
]

PRICE_ANSWER = (
    "Вартість залежить від програми, яка буде найбільш корисною саме для вас.\n"
    "Саме тому ми спочатку проводимо коротку консультацію, щоб зрозуміти ваші потреби та "
    "запропонувати оптимальний варіант. Після цього консультант детально розповість про "
    "програму, її наповнення та умови участі."
)

WHAT_IS_THIS_ANSWER = (
    "Life Energy — це освітня екосистема, яка допомагає людям розвивати фінансову "
    "грамотність, формувати здорові фінансові звички, опановувати сучасні фінансові "
    "компетенції та, за бажанням, розвиватися у професії фінансового консультанта."
)

# Simple keyword triggers checked on any free-text message outside the flow
PRICE_KEYWORDS = ("скільки коштує", "яка ціна", "вартість", "прайс", "ціна")
WHAT_KEYWORDS = ("що це", "що таке life energy", "розкажіть про", "що взагалі")
START_KEYWORD = "старт"


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    payload = context.args[0] if getattr(context, "args", None) else ""
    if payload.startswith("guide"):
        # Подарунок із сайту (8 монет) → гайд за номер телефону
        source = "гра на сайті: подарунок за 8 монет" if payload == "guide_game" else "сайт: подарунок за 8 монет"
        await guide_entry(update, context, source=source)
        return ConversationHandler.END
    if payload.startswith("quest"):
        await quest_intro(update, context, source=quest_flow.source_label(payload))
        return ConversationHandler.END
    if payload:
        # Прийшли з сайту з кодом тесту: /start t_21012_2
        result = test_flow.parse_code(payload)
        if result:
            await send_test_result(update, context, result,
                                   entry="посилання з гри" if result.from_game else "посилання")
            return ConversationHandler.END
        # Код з помилкою — просимо ввести бал вручну
        return await ask_score(update, context)

    context.user_data.clear()
    context.user_data["started_at"] = datetime.utcnow().isoformat()
    keyboard = [[InlineKeyboardButton(label, callback_data=key)] for key, label in MENU_OPTIONS]
    keyboard += [
        [InlineKeyboardButton(label, callback_data=key)] for key, label in INTEREST_OPTIONS
    ]
    keyboard.append([InlineKeyboardButton("🧭 Вже пройшли тест? Введіть бал", callback_data="enter_score")])
    keyboard.append([InlineKeyboardButton("📝 Безкоштовний тест «Де мої гроші?»", url=TEST_URL)])
    await update.message.reply_text(WELCOME, reply_markup=InlineKeyboardMarkup(keyboard))
    return CHOOSING_INTEREST


# ---------------------------------------------------------------------------
# Фінансовий тест «Де мої гроші?» (код t_… з сайту або ручний ввід бала)
# ---------------------------------------------------------------------------
async def ask_score(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("Пройти тест", url=TEST_URL)]])
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(test_flow.ASK_SCORE_TEXT, reply_markup=markup)
    else:
        await update.message.reply_text(test_flow.ASK_SCORE_TEXT, reply_markup=markup)
    return ASK_SCORE


async def score_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    result = test_flow.parse_manual_score(update.message.text)
    if not result:
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("Пройти тест", url=TEST_URL)]])
        await update.message.reply_text(test_flow.ASK_SCORE_RETRY, reply_markup=markup)
        return ASK_SCORE
    await send_test_result(update, context, result, entry="ручний ввід")
    return ConversationHandler.END


async def send_test_result(update: Update, context: ContextTypes.DEFAULT_TYPE,
                           result: "test_flow.TestResult", entry: str) -> None:
    chat_id = update.effective_chat.id
    user = update.effective_user
    send = context.bot.send_message

    # Одразу — короткий результат; повний розбір (шкала, пам'ятка, наступний крок)
    # — після того, як людина поділиться номером (див. ask_gate / deliver_test).
    await send(chat_id=chat_id, text=test_flow.message_result(result))

    context.user_data["test_result"] = result
    context.user_data["test_level"] = result.level.name
    context.user_data["test_score"] = result.score
    context.user_data["test_code"] = result.code

    # Запис у CRM — новий рядок на кожне проходження
    label = _user_label(user)
    try:
        await asyncio.to_thread(
            log_test,
            telegram_id=user.id,
            user_label=label,
            code=result.code,
            answers=result.answers,
            score=result.score,
            level=result.level.name,
            priority=test_flow.PRIORITY_LABELS.get(result.priority, ""),
            entry=entry,
        )
    except Exception:
        logger.error("TEST_SHEET_WRITE_FAILED: %s", traceback.format_exc().replace("\n", " | "))

    await ask_gate(update, context, "test")


async def _test_reminder_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("Написати Ірині", url=IRINA_URL)]])
    await context.bot.send_message(chat_id=context.job.chat_id, text=test_flow.REMINDER_TEXT,
                                   reply_markup=markup)


async def test_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    key = query.data.split(":", 1)[1]
    user = update.effective_user
    chat_id = update.effective_chat.id

    if context.job_queue:
        for job in context.job_queue.get_jobs_by_name(f"test_reminder_{chat_id}"):
            job.schedule_removal()
    try:
        await asyncio.to_thread(update_test_button, user.id, test_flow.BUTTON_CRM_LABELS.get(key, key))
    except Exception:
        logger.error("TEST_SHEET_UPDATE_FAILED: %s", traceback.format_exc().replace("\n", " | "))

    if key == "marathon":
        text = ("Марафон «Фітнес-фінанс» — 51 грн, 6 тижнів.\n"
                "1. Оплатіть 51 грн на сторінці марафону.\n"
                "2. Надішліть чек Ірині — у відповідь отримаєте код доступу й посилання на канал марафону.\n"
                "3. Введіть код на сторінці — і марафон відкриється.")
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("Перейти до марафону", url=MARATHON_URL)]])
    elif key == "start":
        text = ("Програма «Старт» — 1777 грн: «Стань сам собі фінансовим радником» + бонусна частина "
                "про професію радника.\nНа сторінці оплати «Life Energy» введіть суму 1777 грн, "
                "а потім надішліть чек Ірині — вона відкриє доступ.")
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("Оплатити «Старт» — 1777 грн", url=START_PAY_URL)],
            [InlineKeyboardButton("Детальна програма", url=START_PAGE_URL)],
        ])
    else:
        text = "Напишіть Ірині особисто — вона відповість на ваші питання."
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("Написати Ірині", url=IRINA_URL)]])
    await query.message.reply_text(text, reply_markup=markup)

    if key in ("start", "irina"):
        await _notify_admin(
            context, user,
            {"raw_message": f"Тест: {context.user_data.get('test_code') or 'ручний ввід'}, "
                            f"бал {context.user_data.get('test_score', '?')}, "
                            f"рівень {context.user_data.get('test_level', '?')}"},
            note="Тест → натиснули «Старт»" if key == "start" else "Тест → «Запитати Ірину»",
        )


# ---------------------------------------------------------------------------
# Номер телефону за цінність: повний розбір тесту, гайд, повний профіль квесту.
# Людина одразу бачить коротку відповідь, а повну — після «📱 Поділитися номером».
# Номер із кнопки Telegram — справжній номер її акаунта («підтверджено»).
# ---------------------------------------------------------------------------
CONTACT_BTN = "📱 Поділитися номером"
DECLINE_BTN = "Ні, дякую"
PHONE_RE = re.compile(r"^\+?[\d\s\-()]{9,18}$")

GATE_LABELS = {"test": "тест «Де мої гроші?»", "guide": "гайд «Фінансова опора»",
               "quest": "квест «Куди поділися 20 000?»"}
GATE_TEXT = {
    "test": (
        "Хочете персональний розбір? 📋\n"
        "Пам'ятка з порадами саме під ваші відповіді, вся шкала рівнів і ваш наступний крок. "
        "Ірина особисто переглядає результати.\n\n"
        f"Натисніть «{CONTACT_BTN}» внизу — і розбір прийде одразу."
    ),
    "guide": (
        "🎁 Гайд «Фінансова опора: 7 кроків до порядку в грошах»\n\n"
        "7 кроків і робочі аркуші: можна заповнювати прямо на сторінці або зберегти в PDF.\n\n"
        "Гайд безкоштовний — натомість просимо поділитися номером, щоб ми могли запрошувати "
        "вас на безкоштовні ефіри й розбори.\n"
        f"Натисніть «{CONTACT_BTN}» внизу — і гайд прийде одразу."
    ),
    "quest": (
        "Хочете повний профіль і свій крок на цей тиждень?\n"
        f"Натисніть «{CONTACT_BTN}» внизу — і вони прийдуть одразу."
    ),
}
GATE_PRIVACY = "Номер бачить лише команда Life Energy."
DECLINE_TEXT = {
    "test": "Добре 🙂 Якщо передумаєте — напишіть «РОЗБІР», і я надішлю персональний розбір.",
    "guide": "Добре 🙂 Гайд відкривається після підтвердження номера. Якщо передумаєте — напишіть «ГАЙД».",
    "quest": "Добре 🙂 Якщо передумаєте — напишіть «ПРОФІЛЬ», і я надішлю повний профіль.",
}
GATE_REMINDER_TEXT = {
    "test": "Ваш персональний розбір тесту ще чекає на вас 🙂",
    "guide": "Гайд «Фінансова опора» ще чекає на вас 🙂",
    "quest": "Ваш повний фінансовий профіль ще чекає на вас 🙂",
}
GATE_REMINDER_BTN = {"test": "Отримати розбір", "guide": "Отримати гайд", "quest": "Отримати профіль"}
WRONG_CONTACT_TEXT = (
    f"Схоже, це чужий контакт. Натисніть кнопку «{CONTACT_BTN}» внизу — "
    "Telegram надішле саме ваш номер."
)


def _user_label(user) -> str:
    return ", ".join(x for x in [f"@{user.username}" if user.username else "", user.full_name] if x)


def _cancel_jobs(context: ContextTypes.DEFAULT_TYPE, name: str) -> None:
    if context.job_queue:
        for job in context.job_queue.get_jobs_by_name(name):
            job.schedule_removal()


def _schedule(context: ContextTypes.DEFAULT_TYPE, callback, when, chat_id: int, name: str, data=None) -> None:
    """Одне нагадування з таким ім'ям: попереднє скасовується."""
    if not context.job_queue:
        return
    _cancel_jobs(context, name)
    context.job_queue.run_once(callback, when=when, chat_id=chat_id, name=name, data=data)


async def _known_phone(context: ContextTypes.DEFAULT_TYPE, user_id: int):
    phone = context.user_data.get("contact_phone")
    if phone:
        return phone
    try:
        phone = await asyncio.to_thread(find_contact, user_id)
    except Exception:
        logger.error("CONTACT_LOOKUP_FAILED: %s", traceback.format_exc().replace("\n", " | "))
        return None
    if phone:
        context.user_data["contact_phone"] = phone
    return phone


def _gate_details(context: ContextTypes.DEFAULT_TYPE, kind: str) -> str:
    ud = context.user_data
    if kind == "test" and ud.get("test_result"):
        r = ud["test_result"]
        return (f"бал {r.score}, рівень {r.level.name}" + (f", код {r.code}" if r.code else "")
                + (", з гри на сайті" if r.from_game else ""))
    if kind == "quest" and ud.get("quest", {}).get("profile"):
        return f"профіль «{quest_flow.PROFILES[ud['quest']['profile']].name}»"
    if kind == "guide":
        return ud.get("guide_source", "")
    return ""


async def ask_gate(update: Update, context: ContextTypes.DEFAULT_TYPE, kind: str) -> None:
    """Просить номер; якщо номер уже є — одразу віддає повну версію."""
    chat_id = update.effective_chat.id
    context.user_data["gate"] = kind
    if await _known_phone(context, update.effective_user.id):
        context.user_data.pop("gate", None)
        if kind == "test":
            await _crm(update_test_event, update.effective_user.id, "номер: вже був")
        await GATE_DELIVER[kind](chat_id, context)
        return
    keyboard = ReplyKeyboardMarkup(
        [[KeyboardButton(CONTACT_BTN, request_contact=True)], [DECLINE_BTN]],
        one_time_keyboard=True, resize_keyboard=True,
    )
    await context.bot.send_message(chat_id=chat_id, text=f"{GATE_TEXT[kind]}\n\n{GATE_PRIVACY}",
                                   reply_markup=keyboard)
    if kind == "test":
        await _crm(update_test_event, update.effective_user.id, "попросили номер")


async def _crm(func, *args) -> None:
    try:
        await asyncio.to_thread(func, *args)
    except Exception:
        logger.error("SHEET_WRITE_FAILED %s: %s", func.__name__, traceback.format_exc().replace("\n", " | "))


async def _accept_phone(update: Update, context: ContextTypes.DEFAULT_TYPE, phone: str,
                        name: str, verified: bool) -> None:
    user = update.effective_user
    chat_id = update.effective_chat.id
    kind = context.user_data.pop("gate", None) or "без приводу"
    context.user_data["contact_phone"] = phone
    context.user_data["contact_name"] = name
    _cancel_jobs(context, f"gate_reminder_{chat_id}")

    details = _gate_details(context, kind)
    await _crm(log_contact, user.username or "", user.id, name, phone, verified,
               GATE_LABELS.get(kind, kind), details)
    if kind == "test":
        await _crm(update_test_event, user.id, "номер: " + ("підтверджено" if verified else "введено вручну"))
    if kind == "quest":
        await _crm(quest_update, context.user_data.get("quest", {}).get("row", 0), {"Номер": phone})

    first = name.split()[0] if name else ""
    await update.message.reply_text(f"Дякую{', ' + first if first else ''}! 🙌",
                                    reply_markup=ReplyKeyboardRemove())
    await _notify_admin(
        context, user,
        {"name": name, "phone": phone + ("" if verified else " (введено вручну, не підтверджено)"),
         "raw_message": details},
        note=f"Новий номер — {GATE_LABELS.get(kind, kind)}",
    )
    if kind in GATE_DELIVER:
        await GATE_DELIVER[kind](chat_id, context)


async def gate_contact(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Людина натиснула «📱 Поділитися номером» (або надіслала контакт)."""
    contact = update.message.contact
    user = update.effective_user
    if contact.user_id and contact.user_id != user.id:
        await update.message.reply_text(WRONG_CONTACT_TEXT)
        return
    name = " ".join(x for x in [contact.first_name, contact.last_name] if x) or user.full_name
    await _accept_phone(update, context, contact.phone_number, name, verified=contact.user_id == user.id)


async def gate_text(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
    """Текст, поки чекаємо номер: «Ні, дякую» або номер, введений руками. True — оброблено."""
    kind = context.user_data.get("gate")
    if not kind:
        return False
    chat_id = update.effective_chat.id
    if text.strip() == DECLINE_BTN:
        context.user_data.pop("gate", None)
        if kind == "test":
            await _crm(update_test_event, update.effective_user.id, "номер: відмова")
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("Марафон «Фітнес-фінанс» — 51 грн", url=MARATHON_URL)]])
        await update.message.reply_text(DECLINE_TEXT[kind], reply_markup=ReplyKeyboardRemove())
        if kind == "quest":
            markup = _quest_final_keyboard()
        await update.message.reply_text(
            "А якщо хочеться не просто знати, а навести лад у грошах — подивіться марафон «Фітнес-фінанс»."
            if kind != "quest" else quest_flow.AFTER_PROFILE,
            reply_markup=markup)
        _schedule(context, _gate_reminder_job, GATE_REMINDER_AFTER, chat_id,
                  f"gate_reminder_{chat_id}", data=kind)
        return True
    if PHONE_RE.match(text.strip()):
        await _accept_phone(update, context, text.strip(), update.effective_user.full_name, verified=False)
        return True
    await update.message.reply_text(
        f"Щоб отримати {('розбір', 'гайд', 'профіль')[('test', 'guide', 'quest').index(kind)]}, "
        f"натисніть «{CONTACT_BTN}» внизу. Не хочете — натисніть «{DECLINE_BTN}»."
    )
    return True


async def _gate_reminder_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    kind = context.job.data
    markup = InlineKeyboardMarkup([[InlineKeyboardButton(GATE_REMINDER_BTN[kind], callback_data=f"gate:{kind}")]])
    await context.bot.send_message(chat_id=context.job.chat_id, text=GATE_REMINDER_TEXT[kind], reply_markup=markup)


async def gate_again(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Кнопка з нагадування «Отримати розбір / гайд / профіль»."""
    query = update.callback_query
    await query.answer()
    kind = query.data.split(":", 1)[1]
    if kind == "test" and not context.user_data.get("test_result"):
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("Пройти тест", url=TEST_URL)]])
        await query.message.reply_text("Пройдіть тест ще раз — це 2 хвилини.", reply_markup=markup)
        return
    if kind == "quest" and not context.user_data.get("quest", {}).get("profile"):
        await quest_intro(update, context, source="нагадування")
        return
    if kind == "guide":
        context.user_data.setdefault("guide_source", "нагадування")
    await ask_gate(update, context, kind)


# --- повні версії ---------------------------------------------------------
async def deliver_test(chat_id: int, context: ContextTypes.DEFAULT_TYPE) -> None:
    result = context.user_data.get("test_result")
    if not result:
        return
    send = context.bot.send_message
    await send(chat_id=chat_id, text=test_flow.message_scale(result))
    keyboard = [
        [InlineKeyboardButton(test_flow.BUTTONS[key], callback_data=f"tbtn:{key}")]
        for key in test_flow.button_order(result)
    ]
    await send(chat_id=chat_id, text=test_flow.message_next_step(result),
               reply_markup=InlineKeyboardMarkup(keyboard))
    # Одне нагадування через 2 дні, якщо жодну кнопку не натиснули
    _schedule(context, _test_reminder_job, TEST_REMINDER_AFTER, chat_id, f"test_reminder_{chat_id}")


async def deliver_guide(chat_id: int, context: ContextTypes.DEFAULT_TYPE) -> None:
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("📖 Відкрити гайд «Фінансова опора»", url=GUIDE_URL)]])
    await context.bot.send_message(
        chat_id=chat_id,
        text=("Ось ваш гайд 🎁\n\nЗаповнюйте робочі аркуші прямо на сторінці — усе збережеться у вашому "
              "браузері. Або натисніть «Зберегти PDF» угорі сторінки."),
        reply_markup=markup,
    )
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("Марафон «Фітнес-фінанс» — 51 грн", url=MARATHON_URL)]])
    await context.bot.send_message(
        chat_id=chat_id,
        text="А щоб пройти ці кроки не самій, а з підтримкою, — марафон «Фітнес-фінанс»: одна невелика дія на день, 6 тижнів.",
        reply_markup=markup,
    )


async def deliver_quest(chat_id: int, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = context.user_data.get("quest", {})
    if not q.get("profile"):
        return
    profile = quest_flow.PROFILES[q["profile"]]
    await context.bot.send_message(chat_id=chat_id, text=quest_flow.full_message(profile))
    await context.bot.send_message(chat_id=chat_id, text=quest_flow.AFTER_PROFILE,
                                   reply_markup=_quest_final_keyboard())
    _schedule(context, _quest_profile_reminder_job, QUEST_REMINDER_AFTER, chat_id,
              f"quest_reminder_{chat_id}", data=q["profile"])


GATE_DELIVER = {"test": deliver_test, "guide": deliver_guide, "quest": deliver_quest}


# ---------------------------------------------------------------------------
# Гайд «Фінансова опора» (подарунок за 8 монет на сайті, /guide, слово «ГАЙД»)
# ---------------------------------------------------------------------------
async def guide_entry(update: Update, context: ContextTypes.DEFAULT_TYPE, source: str = "бот") -> None:
    context.user_data["guide_source"] = source
    await ask_gate(update, context, "guide")


async def guide_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await guide_entry(update, context, source="команда /guide")


# ---------------------------------------------------------------------------
# Квест «Куди поділися 20 000?» (/start quest, /quest, слово «КВЕСТ»)
# ---------------------------------------------------------------------------
def _quest_final_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(quest_flow.BUTTONS[k], callback_data=f"q:b:{k}")]
        for k in ("marathon", "guide", "friend", "again")
    ])


async def quest_intro(update: Update, context: ContextTypes.DEFAULT_TYPE, source: str) -> None:
    context.user_data["quest_source"] = source
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔎 Почати розслідування", callback_data="q:go")]])
    await context.bot.send_message(chat_id=update.effective_chat.id, text=quest_flow.INTRO, reply_markup=markup)


async def quest_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await quest_intro(update, context, source="команда /quest")


async def _send_scene(chat_id: int, context: ContextTypes.DEFAULT_TYPE, i: int) -> None:
    sc = quest_flow.SCENES[i]
    keyboard = [[InlineKeyboardButton(o.label, callback_data=f"q:a:{i}:{j}")] for j, o in enumerate(sc.options)]
    await context.bot.send_message(chat_id=chat_id, text=quest_flow.scene_message(i),
                                   reply_markup=InlineKeyboardMarkup(keyboard))


async def quest_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    parts = query.data.split(":")
    action = parts[1]
    chat_id = update.effective_chat.id
    user = update.effective_user
    q = context.user_data.get("quest")

    if action == "go":
        source = context.user_data.get("quest_source", "бот")
        q = context.user_data["quest"] = {"answers": [], "row": 0, "profile": None, "source": source}
        try:
            q["row"] = await asyncio.to_thread(quest_start, _user_label(user), user.id, source)
        except Exception:
            logger.error("QUEST_SHEET_FAILED: %s", traceback.format_exc().replace("\n", " | "))
        _cancel_jobs(context, f"quest_reminder_{chat_id}")
        await _send_scene(chat_id, context, 0)
        _schedule(context, _quest_resume_job, QUEST_RESUME_AFTER, chat_id, f"quest_resume_{chat_id}")
        return

    if action == "b":
        await _quest_final_button(update, context, parts[2])
        return

    if not q:  # бот перезапускали або кнопка зі старого повідомлення
        await quest_intro(update, context, source=context.user_data.get("quest_source", "бот"))
        return

    if action == "a":
        i, j = int(parts[2]), int(parts[3])
        if i != len(q["answers"]) or q.get("profile"):
            return  # повторне натискання на вже відповідену сцену
        q["answers"].append(j)
        sc = quest_flow.SCENES[i]
        try:
            await query.edit_message_text(f"{quest_flow.scene_message(i)}\n\n✔ {sc.options[j].label}")
        except Exception:
            pass
        n = len(q["answers"])
        await _crm(quest_update, q["row"], {
            "Відповіді": quest_flow.letters(q["answers"]),
            "Дійшла до кінця": f"ні (сцена {n + 1})" if n < len(quest_flow.SCENES) else "ні (фінал)",
        })
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("Далі →", callback_data="q:n")]])
        await context.bot.send_message(chat_id=chat_id, text=quest_flow.reaction(i, j), reply_markup=markup)
        _schedule(context, _quest_resume_job, QUEST_RESUME_AFTER, chat_id, f"quest_resume_{chat_id}")
        return

    if action in ("n", "resume"):
        if q.get("profile"):
            return
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass
        n = len(q["answers"])
        if n < len(quest_flow.SCENES):
            await _send_scene(chat_id, context, n)
            return
        await _quest_finish(update, context)


async def _quest_finish(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    q = context.user_data["quest"]
    profile = quest_flow.profile_for(q["answers"])
    q["profile"] = profile.key
    _cancel_jobs(context, f"quest_resume_{chat_id}")
    await _crm(quest_update, q["row"], {
        "Відповіді": quest_flow.letters(q["answers"]),
        "К / П / З / Ц": quest_flow.scores_text(q["answers"]),
        "Профіль": profile.name,
        "Дійшла до кінця": "так",
    })
    await context.bot.send_message(chat_id=chat_id, text=quest_flow.FINALE)
    await context.bot.send_message(chat_id=chat_id, text=quest_flow.teaser_message(profile))
    await ask_gate(update, context, "quest")


async def _quest_final_button(update: Update, context: ContextTypes.DEFAULT_TYPE, key: str) -> None:
    query = update.callback_query
    chat_id = update.effective_chat.id
    q = context.user_data.get("quest") or {}
    labels = {"marathon": "марафон", "guide": "гайд", "friend": "подруга", "again": "ще раз"}
    _cancel_jobs(context, f"quest_reminder_{chat_id}")
    await _crm(quest_update, q.get("row", 0), {"Кнопка": labels.get(key, key)})

    if key == "marathon":
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("Перейти до марафону — 51 грн", url=MARATHON_URL)]])
        await query.message.reply_text(
            "Марафон «Фітнес-фінанс» — 51 грн, 6 тижнів.\n"
            "1. Оплатіть 51 грн на сторінці марафону.\n"
            "2. Надішліть чек Ірині — у відповідь отримаєте код доступу й посилання на канал марафону.\n"
            "3. Введіть код на сторінці — і марафон відкриється.",
            reply_markup=markup,
        )
    elif key == "guide":
        await guide_entry(update, context, source="квест")
    elif key == "friend":
        link = f"https://t.me/{context.bot.username}?start=quest_friend"
        share = f"https://t.me/share/url?url={quote(link)}&text={quote(quest_flow.FRIEND_TEXT)}"
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("📨 Обрати подругу", url=share)]])
        await query.message.reply_text("Надішліть квест подрузі — їй теж буде цікаво 🙂", reply_markup=markup)
    elif key == "again":
        context.user_data["quest_source"] = (q.get("source") or "бот")
        await quest_intro(update, context, source=context.user_data["quest_source"])


async def _quest_resume_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("Продовжити розслідування", callback_data="q:resume")]])
    await context.bot.send_message(chat_id=context.job.chat_id, text=quest_flow.RESUME_TEXT, reply_markup=markup)


async def _quest_profile_reminder_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    profile = quest_flow.PROFILES[context.job.data]
    markup = InlineKeyboardMarkup([[InlineKeyboardButton(quest_flow.BUTTONS["marathon"], callback_data="q:b:marathon")]])
    await context.bot.send_message(chat_id=context.job.chat_id, text=profile.reminder, reply_markup=markup)


async def _reply(update: Update, text: str, markup=None) -> None:
    """Відповідь і на натискання кнопки, і на команду з меню."""
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.message.reply_text(text, reply_markup=markup)
    else:
        await update.message.reply_text(text, reply_markup=markup)


async def menu_marathon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("Перейти до марафону — 51 грн", url=MARATHON_URL)],
        [InlineKeyboardButton("Надіслати чек Ірині", url=IRINA_URL)],
    ])
    await _reply(update, MARATHON_TEXT, markup)
    return CHOOSING_INTEREST


async def menu_program(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("Оплатити «Старт» — 1777 грн", url=START_PAY_URL)],
        [InlineKeyboardButton("Детальна програма на сайті", url=START_PAGE_URL)],
        [InlineKeyboardButton("Поставити питання Ірині", url=IRINA_URL)],
    ])
    await _reply(update, PROGRAM_TEXT, markup)
    return CHOOSING_INTEREST


async def menu_analysis(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Запис на фінансовий аналіз: далі звичайний сценарій — час, ім'я, телефон, CRM, адміну."""
    context.user_data["interest"] = "analysis"
    keyboard = [[InlineKeyboardButton(label, callback_data=key)] for key, label in TIME_OPTIONS]
    await _reply(update, ANALYSIS_TEXT)
    target = update.callback_query.message if update.callback_query else update.message
    await target.reply_text("Коли вам буде зручно поспілкуватися?",
                            reply_markup=InlineKeyboardMarkup(keyboard))
    return ASK_TIME


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/stats — лише для адміна: гра на сайті → тест → бот, гайд, квест, номери."""
    if str(update.effective_chat.id) != str(ADMIN_CHAT_ID):
        await update.message.reply_text("Ця команда доступна лише адміністратору Life Energy.")
        return
    await update.message.reply_text("Рахую… ⏳")
    try:
        test_rows, contact_rows, quest_rows = await asyncio.to_thread(read_stats_rows)
    except Exception:
        logger.error("STATS_READ_FAILED: %s", traceback.format_exc().replace("\n", " | "))
        await update.message.reply_text("Не вдалося прочитати Google-таблицю. Спробуйте ще раз за хвилину.")
        return
    numbers = stats_flow.compute(test_rows, contact_rows, quest_rows, datetime.now(KYIV))
    await update.message.reply_text(stats_flow.message(numbers))


async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Utility command so the admin can find their own chat_id once."""
    await update.message.reply_text(f"Ваш chat_id: {update.effective_chat.id}")


async def interest_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    interest_key = query.data
    context.user_data["interest"] = interest_key
    reply_text = INTEREST_REPLIES.get(interest_key, INTEREST_REPLIES["unsure"])

    keyboard = [[InlineKeyboardButton(label, callback_data=key)] for key, label in TIME_OPTIONS]
    await query.edit_message_text(reply_text)
    await query.message.reply_text(
        "Коли вам буде зручно поспілкуватися?", reply_markup=InlineKeyboardMarkup(keyboard)
    )
    return ASK_TIME


async def time_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    time_key = query.data
    context.user_data["preferred_time"] = time_key

    if time_key == "text":
        await query.edit_message_text(
            "Добре! Напишіть, будь ласка, кілька слів про вашу ситуацію — і консультант "
            "відповість вам особисто найближчим часом."
        )
        context.user_data["status"] = "escalated_to_text"
        await _notify_admin(context, update.effective_user, context.user_data, note="Хоче написати текстом")
        return ConversationHandler.END

    await query.edit_message_text("Чудово! Як до вас звертатися?")
    return ASK_NAME


async def name_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["name"] = update.message.text.strip()
    contact_button = ReplyKeyboardMarkup(
        [[{"text": "📱 Надіслати номер телефону", "request_contact": True}]],
        one_time_keyboard=True,
        resize_keyboard=True,
    )
    await update.message.reply_text(
        "Дякуємо! Надішліть, будь ласка, номер телефону — консультант зв'яжеться з вами у "
        "визначений час.",
        reply_markup=contact_button,
    )
    return ASK_CONTACT


async def contact_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if update.message.contact:
        phone = update.message.contact.phone_number
    else:
        phone = update.message.text.strip()
    context.user_data["phone"] = phone
    context.user_data["status"] = "diagnostic_booked"

    user = update.effective_user
    is_analysis = context.user_data.get("interest") == "analysis"
    status = "analysis_booked" if is_analysis else "diagnostic_booked"
    try:
        log_lead(
            telegram_username=user.username or "",
            telegram_id=user.id,
            name=context.user_data.get("name", ""),
            phone=phone,
            interest=context.user_data.get("interest", ""),
            preferred_time=context.user_data.get("preferred_time", ""),
            status=status,
        )
    except Exception:
        err_text = traceback.format_exc().replace("\n", " | ")
        logger.error("SHEET_WRITE_FAILED: %s", err_text)

    if is_analysis:
        confirm = ("Записали вас на фінансовий аналіз. 📊\n"
                   "Ірина зв'яжеться з вами у визначений час. Дякуємо за довіру до Life Energy!")
        note = "Запис на фінансовий аналіз"
    else:
        confirm = ("Записали вас на безкоштовну діагностику фінансового потенціалу. 🌿\n"
                   "Наш консультант зв'яжеться з вами у визначений час. Дякуємо за довіру до Life Energy!")
        note = "Готовий(-а) до діагностики"
    await update.message.reply_text(confirm, reply_markup=ReplyKeyboardRemove())
    await _notify_admin(context, user, context.user_data, note=note)

    if context.job_queue and context.user_data.get("preferred_time") == "week":
        context.job_queue.run_once(
            _followup_job,
            when=timedelta(hours=24),
            chat_id=update.effective_chat.id,
            name=f"followup_{update.effective_chat.id}",
        )
    return ConversationHandler.END


async def _followup_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    await context.bot.send_message(
        chat_id=context.job.chat_id,
        text="Добрий день! 😊 Чи все ще актуальна тема фінансового розвитку? "
        "Буду рада допомогти призначити зручний час для консультації.",
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text(
        "Дякую за вашу відповідь. Рішення про навчання завжди має бути усвідомленим. "
        "Якщо виникнуть будь-які запитання — я із задоволенням допоможу.",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ConversationHandler.END


async def free_text_fallback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text.lower()

    if await gate_text(update, context, update.message.text):
        return

    if "квест" in text:
        await quest_intro(update, context, source="слово КВЕСТ")
        return

    if "гайд" in text:
        await guide_entry(update, context, source="слово ГАЙД")
        return

    if "розбір" in text and context.user_data.get("test_result"):
        await ask_gate(update, context, "test")
        return

    if "профіль" in text and context.user_data.get("quest", {}).get("profile"):
        await ask_gate(update, context, "quest")
        return

    if START_KEYWORD in text:
        await start(update, context)
        return

    if any(k in text for k in PRICE_KEYWORDS):
        await update.message.reply_text(PRICE_ANSWER)
        return

    if any(k in text for k in WHAT_KEYWORDS):
        await update.message.reply_text(WHAT_IS_THIS_ANSWER)
        return

    await update.message.reply_text(
        "Дякую за повідомлення! Я передала його консультанту Life Energy — з вами зв'яжуться "
        "найближчим часом. Якщо хочете, можу одразу записати вас на безкоштовну діагностику: "
        "напишіть слово «СТАРТ»."
    )
    await _notify_admin(
        context, update.effective_user, {"raw_message": update.message.text}, note="Незрозуміле повідомлення — потрібна людина"
    )


async def _notify_admin(context: ContextTypes.DEFAULT_TYPE, user, data: dict, note: str) -> None:
    if not ADMIN_CHAT_ID:
        logger.warning("ADMIN_CHAT_ID не встановлено — сповіщення не надіслано")
        return
    lines = [f"🔔 {note}", f"Від: @{user.username or user.id} ({user.full_name})"]
    for key, label in (
        ("interest", "Інтерес"),
        ("preferred_time", "Бажаний час"),
        ("name", "Ім'я"),
        ("phone", "Телефон"),
        ("raw_message", "Повідомлення"),
    ):
        if data.get(key):
            labels = {"interest": INTEREST_LABELS, "preferred_time": TIME_LABELS}.get(key, {})
            value = labels.get(data[key], data[key])
            lines.append(f"{label}: {value}")
    await context.bot.send_message(chat_id=ADMIN_CHAT_ID, text="\n".join(lines))


BOT_COMMANDS = [
    BotCommand("start", "Головне меню"),
    BotCommand("marathon", "Марафон «Фітнес-фінанс» — 51 грн"),
    BotCommand("program", "Програма «Сам собі фінансовий радник»"),
    BotCommand("analysis", "Запис на фінансовий аналіз"),
    BotCommand("quest", "Квест «Куди поділися 20 000?»"),
    BotCommand("guide", "Гайд «Фінансова опора»"),
]


async def _post_init(app: Application) -> None:
    """Пункти меню команд Telegram (кнопка «Меню» біля поля введення)."""
    try:
        await app.bot.set_my_commands(BOT_COMMANDS)
    except Exception:
        logger.warning("Не вдалося оновити меню команд: %s", traceback.format_exc())


def build_app() -> Application:
    app = Application.builder().token(BOT_TOKEN).post_init(_post_init).build()

    interest_pattern = "^(" + "|".join(k for k, _ in INTEREST_OPTIONS) + ")$"
    time_pattern = "^(" + "|".join(k for k, _ in TIME_OPTIONS) + ")$"
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CommandHandler("marathon", menu_marathon),
            CommandHandler("program", menu_program),
            CommandHandler("analysis", menu_analysis),
            CallbackQueryHandler(menu_marathon, pattern=f"^{MENU_MARATHON}$"),
            CallbackQueryHandler(menu_program, pattern=f"^{MENU_PROGRAM}$"),
            CallbackQueryHandler(menu_analysis, pattern=f"^{MENU_ANALYSIS}$"),
            MessageHandler(filters.Regex(r"(?i)старт"), start),
        ],
        states={
            CHOOSING_INTEREST: [
                CallbackQueryHandler(menu_marathon, pattern=f"^{MENU_MARATHON}$"),
                CallbackQueryHandler(menu_program, pattern=f"^{MENU_PROGRAM}$"),
                CallbackQueryHandler(menu_analysis, pattern=f"^{MENU_ANALYSIS}$"),
                CallbackQueryHandler(interest_chosen, pattern=interest_pattern),
                CallbackQueryHandler(ask_score, pattern="^enter_score$"),
            ],
            ASK_TIME: [CallbackQueryHandler(time_chosen, pattern=time_pattern)],
            ASK_SCORE: [MessageHandler(filters.TEXT & ~filters.COMMAND, score_received)],
            ASK_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, name_received)],
            ASK_CONTACT: [
                MessageHandler(filters.CONTACT, contact_received),
                MessageHandler(filters.TEXT & ~filters.COMMAND, contact_received),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,  # /start t_… з сайту працює навіть посеред іншої розмови
    )

    app.add_handler(CommandHandler("whoami", whoami))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("quest", quest_command))
    app.add_handler(CommandHandler("guide", guide_command))
    app.add_handler(CallbackQueryHandler(test_button, pattern=r"^tbtn:"))
    app.add_handler(CallbackQueryHandler(quest_callback, pattern=r"^q:"))
    app.add_handler(CallbackQueryHandler(gate_again, pattern=r"^gate:(test|guide|quest)$"))
    app.add_handler(conv)
    app.add_handler(MessageHandler(filters.CONTACT, gate_contact))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, free_text_fallback))
    return app


if __name__ == "__main__":
    application = build_app()
    logger.info("Life Energy bot запущено — очікую повідомлення...")
    application.run_polling()
