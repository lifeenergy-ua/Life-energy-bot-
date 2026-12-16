import pytest

import quest_flow as qf


def pick(*labels):
    """Індекси варіантів за шкалами по сценах; None — варіант без балу."""
    out = []
    for i, want in enumerate(labels):
        opts = qf.SCENES[i].options
        out.append(next(j for j, o in enumerate(opts) if o.scale == want))
    return out


def test_seven_scenes_and_option_limits():
    assert len(qf.SCENES) == 7
    for sc in qf.SCENES:
        assert 2 <= len(sc.options) <= 4
        for o in sc.options:
            assert len(o.label) <= 64, o.label  # кнопка Telegram має бути читабельною


def test_max_scores_per_scale_match_spec():
    maxes = {k: sum(any(o.scale == k for o in sc.options) for sc in qf.SCENES) for k in qf.SCALES}
    assert maxes == {"К": 4, "П": 3, "З": 2, "Ц": 3}


def test_every_option_has_reaction():
    for i, sc in enumerate(qf.SCENES):
        for j in range(len(sc.options)):
            assert qf.reaction(i, j)


def test_no_route_when_two_points_or_less():
    assert qf.profile_for(pick(None, None, None, None, None, None, "К")).name == "Гроші без маршруту"
    assert qf.profile_for(pick("К", None, None, None, None, None, "К")).name == "Гроші без маршруту"


def test_clear_winners():
    assert qf.profile_for(pick("К", "К", "К", None, None, None, "П")).name == "Бухгалтерка родини"
    assert qf.profile_for(pick("П", None, None, "П", None, None, "П")).name == "Хранителька запасу"
    assert qf.profile_for(pick(None, None, None, None, "Ц", "Ц", "Ц")).name == "Стратегиня"
    assert qf.profile_for(pick("П", None, None, "З", None, None, "З")).name == "Захисниця"


def test_tie_broken_by_scene_7():
    # К = 2, П = 2 → у сцені 7 обрано К
    assert qf.profile_for(pick("П", "К", None, "П", None, None, "К")).name == "Бухгалтерка родини"
    # К = 2, Ц = 2, у сцені 7 — Ц
    assert qf.profile_for(pick("К", "К", None, None, "Ц", None, "Ц")).name == "Стратегиня"


def test_tie_fallback_order_when_scene_7_not_in_tie():
    # К = 2, П = 2, З = 1 (сцена 7 — З, не в нічиї) → порядок П, К, З, Ц → П
    answers = pick("П", "К", "К", "П", None, None, "З")
    assert qf.scores(answers) == {"К": 2, "П": 2, "З": 1, "Ц": 0}
    assert qf.profile_for(answers).name == "Хранителька запасу"


def test_needs_all_answers():
    with pytest.raises(ValueError):
        qf.profile_for([0, 0, 0])


def test_messages_and_crm_helpers():
    p = qf.PROFILES["Ц"]
    assert "Стратегиня" in qf.teaser_message(p) and p.step not in qf.teaser_message(p)
    assert "Крок на цей тиждень: Запишіть" in qf.full_message(p)
    assert qf.letters([2, 0, 1, 3, 1, 1, 2]) == "В, А, Б, Г, Б, Б, В"
    assert qf.scores_text(pick("К", "К", None, None, "Ц", None, "Ц")) == "2 / 0 / 0 / 2"
    assert qf.source_label("quest") == "бот"
    assert qf.source_label("quest_friend") == "від подруги"
    assert qf.source_label("quest_group") == "група"
