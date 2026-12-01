"""The repair loop: problems in the model's answer go back to it with its own answer, at most
MAX_REPAIRS times, and the answer with the fewest problems is kept."""

import asyncio

from pydantic import BaseModel

from app.rules.domain.models import Parameter
from app.rules.generation.extraction import (
    Proposal,
    SuggestedParameter,
    SuggestedRule,
    problems_to_fix,
)
from app.rules.generation.repair import MAX_REPAIRS, ask_with_repairs, is_better, merge_repair
from tests.rules.sample import sample_rulebook
from tests.rules.test_requirements import BMI, draft


class Answer(BaseModel):
    words: list[str]


class ScriptedModel:
    """Gives its answers in order (the last one again if asked more), and keeps every
    conversation it was sent."""

    def __init__(self, *answers: list[str]):
        self.answers = [Answer(words=a) for a in answers]
        self.conversations = []

    async def structured(self, system, messages, output):
        self.conversations.append(list(messages))
        return self.answers[min(len(self.conversations), len(self.answers)) - 1]


def no_bad_words(answer: Answer):
    """The check: every "bad" word is a problem."""
    return answer.words, [f"word {i}: bad" for i, w in enumerate(answer.words) if w == "bad"]


def ask(model: ScriptedModel):
    return asyncio.run(
        ask_with_repairs(
            model, "system", "first prompt", Answer, no_bad_words, count=lambda a: len(a.words)
        )
    )


def test_a_clean_answer_needs_no_repair():
    model = ScriptedModel(["good"])
    assert ask(model) == (["good"], 0)
    assert len(model.conversations) == 1


def test_problems_go_back_to_the_model_with_its_own_answer():
    model = ScriptedModel(["bad", "good"], ["good", "good"])
    assert ask(model) == (["good", "good"], 1)

    first, its_answer, repair = model.conversations[1]
    assert first.content == "first prompt"
    assert (its_answer.role, its_answer.content) == ("assistant", '{"words":["bad","good"]}')
    assert repair.role == "user" and "- word 0: bad" in repair.content


def test_it_stops_after_max_repairs_and_keeps_the_problems():
    model = ScriptedModel(["bad"])
    assert ask(model) == (["bad"], MAX_REPAIRS)
    assert len(model.conversations) == 1 + MAX_REPAIRS


def test_a_worse_repair_is_not_kept():
    model = ScriptedModel(["bad"], ["bad", "bad"])
    assert ask(model) == (["bad"], 0)


# Deleting a bad item would also delete its problem: never kept, the underwriter decides instead
def test_a_repair_that_deletes_items_is_never_kept():
    model = ScriptedModel(["bad", "good"], ["good"])  # "fixes" the problem by deleting it
    assert ask(model) == (["bad", "good"], 0)  # the first answer, with its problem, for review

    repair = model.conversations[2][-1].content
    assert "- you removed items: an earlier answer had 2, this one has 1." in repair


def test_items_brought_back_after_a_deletion_are_kept():
    model = ScriptedModel(["bad", "good"], ["good"], ["good", "good"])
    assert ask(model) == (["good", "good"], 2)


def test_new_allowed_values_are_a_note_for_the_reviewer_not_a_problem_to_fix():
    plan = Parameter(
        name="plan",
        kind="application",
        value_type="enum",
        description="Plan",
        allowed_values=["basic", "gold"],
    )
    proposal = Proposal(
        based_on_version=1,
        document="guidelines.pdf",
        parameters=[SuggestedParameter(plan, ["new allowed values: gold", "not used by any rule"])],
        rules=[],
        already_exist=[],
    )
    assert problems_to_fix(proposal) == ["parameter plan: not used by any rule"]


# ---- Selective repair (step 2): merging a repair, and keeping only better candidates ----


SMOKER = {"name": "smoker", "kind": "medical", "value_type": "boolean", "description": "Smokes"}


def names(answer) -> list[str]:
    return [rule.name for rule in answer.rules]


def test_a_target_is_replaced_and_a_target_the_repair_skipped_keeps_its_answer():
    old = draft(("rule_one", 1), ("rule_two", 2), ("rule_three", 3))
    repair = draft(("fixed_two", 2))  # answers 2, says nothing about 3
    merged = merge_repair(old, repair, target_numbers={2, 3}, replaceable_parameters=set())
    assert names(merged) == ["rule_one", "rule_three", "fixed_two"]


def test_a_repair_answer_for_a_frozen_requirement_is_ignored():
    old = draft(("rule_one", 1), ("rule_two", 2))
    repair = draft(("rewritten_one", 1), ("fixed_two", 2))
    merged = merge_repair(old, repair, target_numbers={2}, replaceable_parameters=set())
    assert names(merged) == ["rule_one", "fixed_two"]


def test_parameters_used_by_frozen_rules_are_protected_broken_ones_replaced_new_ones_added():
    old = draft(("rule_one", 1), parameters=(BMI, SMOKER))
    changed_bmi = {**BMI, "description": "Changed"}
    changed_smoker = {**SMOKER, "description": "Fixed"}
    new_age = {"name": "age", "kind": "application", "value_type": "number", "description": "Age"}
    repair = draft(parameters=(changed_bmi, changed_smoker, new_age))
    merged = merge_repair(old, repair, target_numbers={2}, replaceable_parameters={"smoker"})
    by_name = {parameter.name: parameter for parameter in merged.parameters}
    assert by_name["bmi"] == Parameter.model_validate(BMI)  # protected: kept as it was
    assert by_name["smoker"].description == "Fixed"  # broken and unused: replaced
    assert "age" in by_name  # new: added


class Checked:
    """A stand-in for a checked proposal: rule names with or without problems."""

    def __init__(self, valid: list[str], broken: list[str] = ()):
        rule = sample_rulebook().rules[0]
        self.rules = [SuggestedRule(rule.model_copy(update={"name": n})) for n in valid]
        self.rules += [
            SuggestedRule(rule.model_copy(update={"name": n}), problems=["bad"]) for n in broken
        ]


def test_a_candidate_that_loses_an_answered_requirement_is_not_kept():
    before = draft(("rule_one", 1), ("rule_two", 2))
    after = draft(("rule_one", 1), ("rule_three", 3))  # requirement 2 lost
    assert not is_better(
        before,
        Checked(["rule_one", "rule_two"]),
        [],
        after,
        Checked(["rule_one", "rule_three"]),
        [],
    )


def test_a_candidate_that_breaks_a_valid_rule_is_not_kept():
    before = draft(("rule_one", 1), ("rule_two", 2))
    after = draft(("rule_one", 1), ("rule_two", 2), ("rule_three", 3))
    assert not is_better(
        before,
        Checked(["rule_one", "rule_two"]),
        [],
        after,
        Checked(["rule_two"], ["rule_one"]),
        [],
    )


def test_a_candidate_with_more_problems_is_not_kept_and_a_fix_is():
    before = draft(("rule_one", 1))
    after = draft(("rule_one", 1), ("rule_two", 2))
    assert not is_better(
        before, Checked(["rule_one"]), ["p"], after, Checked(["rule_one", "rule_two"]), ["p", "q"]
    )
    assert is_better(
        before, Checked(["rule_one"]), ["p"], after, Checked(["rule_one", "rule_two"]), []
    )
