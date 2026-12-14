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
import traceback
from datetime import datetime, timedelta

from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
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

from sheets import INTEREST_LABELS, TIME_LABELS, log_lead, log_test, update_lead_status, update_test_button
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
TEST_REMINDER_AFTER = timedelta(days=2)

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
    if payload:
        # Прийшли з сайту з кодом тесту: /start t_21012_2
        result = test_flow.parse_code(payload)
        if result:
            await send_test_result(update, context, result, entry="посилання")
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

    # 1. Результат  2. Шкала (+ пам'ятка, якщо є відповіді)  3. Наступний крок
    await send(chat_id=chat_id, text=test_flow.message_result(result))
    await send(chat_id=chat_id, text=test_flow.message_scale(result))
    keyboard = [
        [InlineKeyboardButton(test_flow.BUTTONS[key], callback_data=f"tbtn:{key}")]
        for key in test_flow.button_order(result)
    ]
    await send(chat_id=chat_id, text=test_flow.message_next_step(result),
               reply_markup=InlineKeyboardMarkup(keyboard))

    context.user_data["test_level"] = result.level.name
    context.user_data["test_score"] = result.score
    context.user_data["test_code"] = result.code

    # Запис у CRM — новий рядок на кожне проходження
    label = ", ".join(x for x in [f"@{user.username}" if user.username else "", user.full_name] if x)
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

    # Одне нагадування через 2 дні, якщо жодну кнопку не натиснули
    if context.job_queue:
        for job in context.job_queue.get_jobs_by_name(f"test_reminder_{chat_id}"):
            job.schedule_removal()
        context.job_queue.run_once(
            _test_reminder_job, when=TEST_REMINDER_AFTER, chat_id=chat_id,
            name=f"test_reminder_{chat_id}",
        )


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
    app.add_handler(CallbackQueryHandler(test_button, pattern=r"^tbtn:"))
    app.add_handler(conv)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, free_text_fallback))
    return app


if __name__ == "__main__":
    application = build_app()
    logger.info("Life Energy bot запущено — очікую повідомлення...")
    application.run_polling()
