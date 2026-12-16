import sheets


class FakeWs:
    def __init__(self):
        self.cells = {}

    def cell(self, row, col):
        return type("C", (), {"value": self.cells.get((row, col))})()

    def update_cell(self, row, col, value):
        self.cells[(row, col)] = value


def test_appended_row_parsing():
    assert sheets._appended_row({"updates": {"updatedRange": "'Квест'!A5:J5"}}) == 5
    assert sheets._appended_row({"updates": {"updatedRange": "Kontakty!A123:H123"}}) == 123
    assert sheets._appended_row(None) == 0


def test_quest_update_appends_buttons_once(monkeypatch):
    ws = FakeWs()
    monkeypatch.setattr(sheets, "_quest_worksheet", lambda: ws)
    sheets.quest_update(4, {"Профіль": "Стратегиня", "Дійшла до кінця": "так"})
    sheets.quest_update(4, {"Кнопка": "марафон"})
    sheets.quest_update(4, {"Кнопка": "гайд"})
    sheets.quest_update(4, {"Кнопка": "марафон"})
    col = sheets.QUEST_COLS
    assert ws.cells[(4, col["Профіль"])] == "Стратегиня"
    assert ws.cells[(4, col["Дійшла до кінця"])] == "так"
    assert ws.cells[(4, col["Кнопка"])] == "марафон, гайд"
    sheets.quest_update(0, {"Профіль": "x"})  # рядок невідомий — нічого не робимо
