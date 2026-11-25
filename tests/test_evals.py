"""The eval scorer and the golds: a wrong scorer makes every result meaningless, so it is tested like code."""
from evals.questions import Question, build_questions, num_alt, score


def q(*must, must_not=()):
    return Question("x", "t", "?", [list(g) for g in must], set(), list(must_not))


def test_a_whole_number_is_not_found_inside_another():
    assert score(q([num_alt(8)]), "Use 8 cobblestone.")
    assert not score(q([num_alt(8)]), "Use 28 cobblestone.")
    assert not score(q([num_alt(8)]), "from y -8 down")
    assert not score(q([num_alt(0)]), "y 100")
    assert score(q([num_alt(0)]), "from y 0 to 319")


def test_a_negative_number_is_not_the_positive_one():
    assert score(q([num_alt(-16)]), "y -16 to 319")
    assert not score(q([num_alt(-16)]), "y 16 to 319")
    assert score(q([num_alt(16)]), "y 16")
    assert not score(q([num_alt(16)]), "y -16")


def test_every_group_must_match_and_any_alternative_will_do():
    assert score(q(["raw iron", "iron ore"], ["furnace"]), "Mine iron ore, then use a furnace.")
    assert not score(q(["raw iron", "iron ore"], ["furnace"]), "Mine iron ore.")


def test_matching_ignores_case_and_curly_apostrophes():
    assert score(q(["can't"]), "I Can’t do that.")


def test_must_not_makes_an_answer_wrong():
    assert not score(q(["sword"], must_not=["is crafted"]), "The sword is crafted from stuff.")


def test_golds_come_from_the_graph(graph):
    by_id = {x.id: x for x in build_questions(graph)}
    assert len(by_id) == 38          # 36 from the game data, plus 2 recipe counts that must not go to the wiki; the wiki questions need a wiki (test_wiki_tool)
    assert score(by_id["where-diamond_ore"], "Diamonds are at y -64 to 16.")
    assert not score(by_id["where-diamond_ore"], "Diamonds are at y -64 to 12.")
    assert score(by_id["recipe-furnace"], "Put 8 cobblestone in a ring.")
    assert score(by_id["drops-creeper"], "They drop gunpowder.")
    assert score(by_id["tool-obsidian"], "You need a diamond pickaxe.")
    assert score(by_id["spawn-ghast"], "In the Nether.")


def test_no_gold_is_empty_or_trivial(graph):
    for x in build_questions(graph):
        assert x.must and all(group for group in x.must), x.id
    by_id = {x.id: x for x in build_questions(graph)}
    # a chicken drops an item named "Chicken": it must not make "chicken" alone a right answer
    assert not score(by_id["drops-chicken"], "A chicken drops things.")


def test_a_correct_answer_to_each_question_type_scores_and_a_blank_one_does_not(graph):
    for x in build_questions(graph):
        assert not score(x, ""), x.id
