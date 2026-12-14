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
# Вкладка «Тест»: результати фінансового тесту з сайту
# ---------------------------------------------------------------------------
TEST_TAB = os.environ.get("TEST_SHEET_TAB", "Тест")
TEST_HEADER = [
    "Дата і час", "Telegram ID", "Username, ім'я", "Код",
    "Відповідь 1", "Відповідь 2", "Відповідь 3", "Відповідь 4", "Відповідь 5",
    "Бал", "Рівень", "Пріоритет", "Спосіб входу", "Натиснута кнопка",
]
TEST_ID_COL = 2
TEST_BUTTON_COL = len(TEST_HEADER)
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


def log_test(telegram_id: int, user_label: str, code: str, answers, score: int,
             level: str, priority: str, entry: str) -> None:
    """Новий рядок на кожне проходження тесту; старі рядки не змінюються."""
    answers = list(answers) if answers else [""] * 5
    row = [
        datetime.now(KYIV).strftime("%d.%m.%Y %H:%M"),
        str(telegram_id),
        user_label,
        code,
        *[str(a) for a in answers],
        score,
        level,
        priority,
        entry,
        "нічого",
    ]
    _test_worksheet().append_row(row, value_input_option="USER_ENTERED")


def update_test_button(telegram_id: int, button_label: str) -> None:
    """Записує натиснуту кнопку в останній рядок цієї людини у вкладці «Тест»."""
    ws = _test_worksheet()
    cells = ws.findall(str(telegram_id), in_column=TEST_ID_COL)
    if not cells:
        return
    row = max(c.row for c in cells)
    current = (ws.cell(row, TEST_BUTTON_COL).value or "").strip()
    if current in ("", "нічого"):
        new = button_label
    elif button_label in [x.strip() for x in current.split(",")]:
        return
    else:
        new = f"{current}, {button_label}"
    ws.update_cell(row, TEST_BUTTON_COL, new)
