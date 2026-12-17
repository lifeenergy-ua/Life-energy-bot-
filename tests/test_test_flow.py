import test_flow as tf


def test_parse_example_from_spec():
    r = tf.parse_code("t_21012_2")
    assert r.answers == [2, 1, 0, 1, 2]
    assert r.priority == 2
    assert r.score == 6
    assert r.level.name == "Стабільний"


def test_all_first_and_all_third():
    assert tf.parse_code("t_22222_1").score == 10
    assert tf.parse_code("t_22222_1").level.name == "Свідомий"
    assert tf.parse_code("t_00000_1").score == 0
    assert tf.parse_code("t_00000_1").level.name == "Хаотичний"


def test_level_boundaries():
    assert [tf.level_for(s).name for s in (0, 3, 4, 7, 8, 10)] == [
        "Хаотичний", "Хаотичний", "Стабільний", "Стабільний", "Свідомий", "Свідомий"]


def test_bad_codes():
    for bad in ["", "t_2101_2", "t_21013_2", "t_21012_4", "t_21012", "x_21012_2", "t_21012_2_extra", "test_B_debt_yes"]:
        assert tf.parse_code(bad) is None, bad


def test_manual_score():
    assert tf.parse_manual_score(" 7 ").score == 7
    assert tf.parse_manual_score("0").level.name == "Хаотичний"
    for bad in ["11", "-1", "сім", "7.5", "", "100"]:
        assert tf.parse_manual_score(bad) is None, bad


def test_memo_only_weak_max_three_zeros_first():
    tips = tf.memo_tips([1, 0, 1, 0, 1])
    assert tips == [tf.TIPS["подушка"], tf.TIPS["відкладання"], tf.TIPS["облік"]]
    assert tf.memo_tips([2, 2, 1, 2, 2]) == [tf.TIPS["план"]]
    assert tf.memo_tips([2, 2, 2, 2, 2]) == []


def test_scale_message():
    assert tf.ALL_GOOD_TIP in tf.message_scale(tf.parse_code("t_22222_1"))
    assert "пам'ятка" not in tf.message_scale(tf.parse_manual_score("5"))
    assert "пам'ятка" in tf.message_scale(tf.parse_code("t_21012_2"))


def test_button_order():
    assert tf.button_order(tf.parse_code("t_21012_2")) == ["marathon", "start", "irina"]
    assert tf.button_order(tf.parse_code("t_21012_3")) == ["start", "marathon", "irina"]
    assert tf.button_order(tf.parse_code("t_22222_1")) == ["start", "marathon", "irina"]
    assert tf.START_NOTE in tf.message_next_step(tf.parse_code("t_21012_3"))
    assert tf.START_NOTE not in tf.message_next_step(tf.parse_code("t_21012_1"))
    assert tf.button_order(tf.parse_manual_score("9"))[0] == "start"


def test_code_from_game():
    r = tf.parse_code("t_21012_2_g")
    assert r.score == 6 and r.from_game
    assert not tf.parse_code("t_21012_2").from_game
    assert tf.parse_code("t_21012_2_x") is None
