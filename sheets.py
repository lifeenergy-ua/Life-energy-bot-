"""
Thin wrapper around gspread for writing leads into the existing Life Energy
Google Sheet CRM.

Expects a service-account JSON key, provided either as:
  - GOOGLE_CREDENTIALS_JSON: the full JSON key content pasted as one env var
    (used on Railway/hosting, where there's no file to upload), or
  - GOOGLE_CREDENTIALS_PATH: a path to the JSON key file (used when running
    locally with the file sitting next to bot.py).

The sheet must have a tab (default "Leads") with this header row in row 1:

  Timestamp | Telegram | Telegram ID | Ім'я | Телефон | Інтерес | Бажаний час | Статус
"""
import json
import os
from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

import gspread
from google.oauth2.service_account import Credentials

SPREADSHEET_ID = os.environ.get(
    "SPREADSHEET_ID", "1ypWOMACEJ01gB2JUQ3nF19BOJbcOpTFSZWD5RnLHkyU"
)
SHEET_TAB = os.environ.get("SHEET_TAB", "Leads")
CREDENTIALS_JSON = os.environ.get("GOOGLE_CREDENTIALS_JSON")
CREDENTIALS_PATH = os.environ.get("GOOGLE_CREDENTIALS_PATH", "google_credentials.json")

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

INTEREST_LABELS = {
    "literacy": "Фінансова грамотність",
    "income": "Додатковий дохід",
    "career": "Нова професія",
    "invest": "Інвестування",
    "business": "Розвиток бізнесу",
    "unsure": "Не визначився",
    "analysis": "Фінансовий аналіз",
}
TIME_LABELS = {
    "today": "Сьогодні",
    "tomorrow": "Завтра",
    "week": "Цього тижня",
    "text": "Текстом",
}


@lru_cache(maxsize=1)
def _spreadsheet():
    if CREDENTIALS_JSON:
        info = json.loads(CREDENTIALS_JSON)
        creds = Credentials.from_service_account_info(info, scopes=SCOPES)
    else:
        creds = Credentials.from_service_account_file(CREDENTIALS_PATH, scopes=SCOPES)
    client = gspread.authorize(creds)
    return client.open_by_key(SPREADSHEET_ID)


@lru_cache(maxsize=1)
def _worksheet():
    sheet = _spreadsheet()
    try:
        return sheet.worksheet(SHEET_TAB)
    except gspread.WorksheetNotFound:
        ws = sheet.add_worksheet(title=SHEET_TAB, rows=1000, cols=8)
        ws.append_row(
            ["Timestamp", "Telegram", "Telegram ID", "Ім'я", "Телефон", "Інтерес", "Бажаний час", "Статус"]
        )
        return ws


def log_lead(
    telegram_username: str,
    telegram_id: int,
    name: str,
    phone: str,
    interest: str,
    preferred_time: str,
    status: str,
) -> None:
    row = [
        datetime.utcnow().strftime("%Y-%m-%d %H:%M"),
        f"@{telegram_username}" if telegram_username else "",
        str(telegram_id),
        name,
        phone,
        INTEREST_LABELS.get(interest, interest),
        TIME_LABELS.get(preferred_time, preferred_time),
        status,
    ]
    _worksheet().append_row(row)


def update_lead_status(telegram_id: int, new_status: str) -> None:
    ws = _worksheet()
    cell = ws.find(str(telegram_id), in_column=3)
    if cell:
        ws.update_cell(cell.row, 8, new_status)


# ---------------------------------------------------------------------------
# Вкладка «Безкоштовний тест»: сюди ж пише тест із сайту (Apps Script),
# тому бот використовує ті самі колонки A–I.
# ---------------------------------------------------------------------------
TEST_TAB = os.environ.get("TEST_SHEET_TAB", "Безкоштовний тест")
TEST_HEADER = [
    "Дата (сервер)", "Ім'я", "Контакт", "Результат", "Бал",
    "Відповіді", "Джерело", "Дата (клієнт)", "Подія",
]
TEST_CONTACT_COL = 3   # «Контакт»: tg:<Telegram ID>
TEST_EVENT_COL = 9     # «Подія»
TEST_SOURCE = "telegram-bot"
KYIV = ZoneInfo("Europe/Kyiv")


@lru_cache(maxsize=1)
def _test_worksheet():
    sheet = _spreadsheet()
    try:
        return sheet.worksheet(TEST_TAB)
    except gspread.WorksheetNotFound:
        ws = sheet.add_worksheet(title=TEST_TAB, rows=1000, cols=len(TEST_HEADER))
        ws.append_row(TEST_HEADER)
        return ws


def _tg_contact(telegram_id: int) -> str:
    return f"tg:{telegram_id}"


def log_test(telegram_id: int, user_label: str, code: str, answers, score: int,
             level: str, priority: str, entry: str) -> None:
    """Новий рядок на кожне проходження тесту; старі рядки не змінюються."""
    answers = list(answers) if answers else []
    now = datetime.now(KYIV)
    answers_text = ",".join(str(a) for a in answers)
    details = f"{answers_text} · пріоритет: {priority} · код {code}".strip(" ·")
    row = [
        now.strftime("%d.%m.%Y %H:%M"),
        user_label,
        _tg_contact(telegram_id),
        level,
        score,
        details,
        TEST_SOURCE,
        now.isoformat(timespec="seconds"),
        f"test_result ({entry})",
    ]
    _test_worksheet().append_row(row, value_input_option="USER_ENTERED")


def update_test_button(telegram_id: int, button_label: str) -> None:
    """Дописує натиснуту кнопку в «Подію» останнього рядка цієї людини."""
    ws = _test_worksheet()
    cells = ws.findall(_tg_contact(telegram_id), in_column=TEST_CONTACT_COL)
    if not cells:
        return
    row = max(c.row for c in cells)
    current = (ws.cell(row, TEST_EVENT_COL).value or "").strip()
    mark = f"кнопка: {button_label}"
    if mark in current:
        return
    ws.update_cell(row, TEST_EVENT_COL, f"{current}; {mark}" if current else mark)
