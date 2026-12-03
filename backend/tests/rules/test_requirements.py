"""Reading guidelines in 2 steps: requirements (with checked quotes), then rules for them, with a
coverage check. The LLM is replaced by fixed answers."""

import asyncio
from datetime import UTC, datetime

from app.rules.domain.models import Rulebook
from app.rules.generation.judge import JudgeAnswer
from app.rules.generation.prompts import build_requirements_prompt, build_rules_prompt
from app.rules.generation.requirements import (
    DraftRulebook,
    RequirementList,
    build_and_validate_rules,
    build_normal_rules,
    build_opposite_rules,
    find_requirements_to_repair,
    find_unanswered_requirements,
    validate_requirements,
    validate_rule_outcomes,
)
from app.rules.persistence.repository import RulebookVersion
from app.rules.service import RulesService
from tests.rules.sample import sample_rulebook
from tests.rules.test_extraction import BMI, GUIDE, TEXT

OVER_65 = "Applicants over 65 years of age are not eligible."
BMI_40 = "A BMI above 40 requires a medical report."  # runs from page 1 onto page 2
HEART = "Heart conditions are at the underwriter's discretion."


def lines_of(quote: str) -> tuple[int, int]:
    """The first and last line of TEXT that hold `quote` (lines 99–99, which don't exist, for a
    sentence that isn't in the text): what the LLM answers instead of writing the quote."""
    joined, line_starts = "", []  # the lines joined by spaces, and where each one starts
    for line in TEXT.lines:
        line_starts.append(len(joined))
        joined += line.text + " "
    start = joined.find(quote)
    if start == -1:
        return 99, 99
    end = start + len(quote) - 1
    numbers = [
        line.number
        for line, line_start in zip(TEXT.lines, line_starts, strict=True)
        if line_start <= end and start < line_start + len(line.text)
    ]
    return numbers[0], numbers[-1]


def requirements(*items: tuple) -> RequirementList:
    """(quote, stated outcome[, covered_by]) → the step 1 answer, pointing to the quote's lines."""
    return RequirementList.model_validate(
        {
            "requirements": [
                {
                    "first_line": lines_of(item[0])[0],
                    "last_line": lines_of(item[0])[1],
                    "summary": f"Summary of: {item[0]}",
                    "outcome": item[1],
                    "covered_by": item[2] if len(item) > 2 else None,
                }
                for item in items
            ]
        }
    )


def validate(answer: RequirementList, current: Rulebook | None = None):
    return validate_requirements(answer, TEXT, GUIDE, current, max_quote_lines=20)


AGE = {"name": "age", "kind": "application", "value_type": "number", "description": "Age"}


def acceptance(number: int, accepted_when: dict | None, about: dict | None = None) -> dict:
    """An accept line as the text says it; accepted_when None: no opposite."""
    if accepted_when is None:
        return {
            "requirement": number,
            "opposite_rule": None,
            "no_rule_reason": "the others are fine too",
        }
    return {
        "requirement": number,
        "opposite_rule": {
            "name": f"not_accepted_{number}",
            "description": "Declined when not accepted",
            "about": about,
            "accepted_when": accepted_when,
        },
        "no_rule_reason": "",
    }


def condition(parameter: str, operator: str, value) -> dict:
    return {
        "match": "all",
        "items": [{"parameter": parameter, "operator": operator, "value": value}],
    }


def draft(*rules: tuple, parameters=(BMI,), acceptances=()) -> DraftRulebook:
    """(name, requirement number[, outcome]) → the step 2 answer (outcome require_document by
    default). Each rule tests BMI greater than 39 + its requirement's number, so rules for
    different requirements aren't duplicates."""
    return DraftRulebook.model_validate(
        {
            "parameters": list(parameters),
            "acceptances": list(acceptances),
            "rules": [
                {
                    "requirement": number,
                    "name": name,
                    "description": "BMI above 40 needs a medical report",
                    "rule_type": "automatic",
                    "conditions": {
                        "match": "all",
                        "items": [
                            {"parameter": "bmi", "operator": "greater_than", "value": 39 + number}
                        ],
                    },
                    "outcome": rule[2] if len(rule) > 2 else "require_document",
                }
                for rule in rules
                for name, number in [rule[:2]]
            ],
        }
    )


# ---- Step 1 ----


def test_requirements_are_numbered_and_their_lines_copied_as_the_quote():
    checked_requirements, problems = validate(
        requirements((BMI_40, "require_document"), ("Made up sentence.", "require_document"))
    )
    assert [r.number for r in checked_requirements] == [1, 2]
    assert checked_requirements[0].source.quote == BMI_40  # the text's lines, copied exactly
    assert (
        checked_requirements[0].source.page,
        checked_requirements[0].source.last_page,
        checked_requirements[0].problems,
    ) == (1, 2, [])
    lines_problem = (
        "lines 99–99 aren't lines of the text, or are more than 20 lines: give the first and "
        "last line that state it"
    )
    assert checked_requirements[1].problems == [lines_problem]
    assert problems == [f"requirement 2: {lines_problem}"]


def test_code_decides_which_requirements_need_a_rule():
    checked_requirements, problems = validate(
        requirements(
            (BMI_40, "require_document"),
            (HEART, "accept"),  # its opposite is a rule too
            (OVER_65, "decline", "max_age"),  # a current rule already does it
        ),
        sample_rulebook(),
    )
    assert problems == []
    assert [r.needs_rule for r in checked_requirements] == [True, True, False]


def test_covered_by_must_name_a_current_rule():
    checked_requirements, problems = validate(
        requirements((OVER_65, "decline", "made_up_rule")), sample_rulebook()
    )
    assert problems == ["requirement 1: covered_by: there is no current rule 'made_up_rule'"]


# ---- Step 2 ----


def test_a_rule_gets_its_requirements_quote_and_page():
    checked_requirements, _ = validate(requirements((BMI_40, "require_document")))
    rulebook, problems_by_rule, rules_without_requirement = build_normal_rules(
        draft(("high_bmi_report", 1)), checked_requirements
    )
    assert (problems_by_rule, rules_without_requirement) == ({}, [])
    assert rulebook.rules[0].source.quote == BMI_40
    assert (rulebook.rules[0].source.page, rulebook.rules[0].source.last_page) == (1, 2)


def test_a_rule_pointing_to_no_requirement_is_left_out_and_reported():
    checked_requirements, _ = validate(requirements((BMI_40, "require_document")))
    rulebook, _, rules_without_requirement = build_normal_rules(
        draft(("high_bmi_report", 7)), checked_requirements
    )
    assert rulebook.rules == []
    assert rules_without_requirement == ["rule high_bmi_report: there is no requirement 7"]


def test_a_rule_must_have_its_requirements_outcome():
    checked_requirements, _ = validate(requirements((BMI_40, "accept_with_terms")))
    # Accept with terms is referred (no outcome for terms yet), so require_document is wrong
    assert validate_rule_outcomes(draft(("high_bmi_report", 1)), checked_requirements) == {
        "high_bmi_report": [
            "its outcome is require_document, but requirement 1 says accept_with_terms "
            "(so the outcome is refer)"
        ]
    }
    assert (
        validate_rule_outcomes(draft(("high_bmi_report", 1, "refer")), checked_requirements) == {}
    )


def test_coverage_finds_requirements_with_no_rule():
    checked_requirements, _ = validate(
        requirements((BMI_40, "require_document"), (OVER_65, "decline"), (HEART, "accept"))
    )
    not_handled = find_unanswered_requirements(draft(("high_bmi_report", 1)), checked_requirements)
    assert [r.number for r in not_handled] == [2, 3]  # an accept line needs an acceptance
    with_acceptance = draft(("high_bmi_report", 1), acceptances=[acceptance(3, None)])
    assert [
        r.number for r in find_unanswered_requirements(with_acceptance, checked_requirements)
    ] == [2]


def test_the_prompts_have_the_snapshot_the_text_and_the_numbered_requirements():
    first = build_requirements_prompt(GUIDE, TEXT, sample_rulebook())
    assert "File name: guidelines.pdf" in first
    assert "- max_age: IF age greater_than 65 THEN decline" in first
    assert "[page 2]\n[3] medical report." in first

    checked_requirements, _ = validate(requirements((BMI_40, "require_document")))
    second = build_rules_prompt(checked_requirements, sample_rulebook())
    assert (
        f'1. (page 1, outcome: require_document) Summary of: {BMI_40}\n   Text: "{BMI_40}"'
        in second
    )
    assert "- max_age: IF" in second


# ---- The whole flow ----


class FakeStore:
    async def download(self, name):
        return b"%PDF"


class FakeReader:
    async def read(self, data):
        return TEXT


class FakeRepository:
    def __init__(self, current: Rulebook | None):
        self.current = current

    async def get_current(self):
        return RulebookVersion(3, datetime.now(UTC), None, self.current) if self.current else None


class StepModel:
    """Answers each step from its own list, in order (the last one again if asked more)."""

    def __init__(self, step_1: list, step_2: list, judge: list | None = None):
        self.answers = {
            RequirementList: step_1,
            DraftRulebook: step_2,
            JudgeAnswer: judge or [JudgeAnswer(verdicts=[])],
        }
        self.calls = {output: [] for output in self.answers}

    async def structured(self, system, messages, output):
        self.calls[output].append(list(messages))
        answers = self.answers[output]
        return answers[min(len(self.calls[output]), len(answers)) - 1]


def propose(model: StepModel, current: Rulebook | None = None):
    service = RulesService(
        FakeStore(), FakeReader(), model, FakeRepository(current), max_quote_lines=20
    )
    return asyncio.run(service.propose_from_guideline(GUIDE))


def test_both_steps_give_a_proposal():
    model = StepModel(
        [requirements((BMI_40, "require_document"), (OVER_65, "decline", "max_age"))],
        [draft(("high_bmi_report", 1))],
    )
    proposal = propose(model, sample_rulebook())

    assert proposal.based_on_version == 3
    assert [r.rule.name for r in proposal.rules] == ["high_bmi_report"]
    assert proposal.rules[0].problems == []
    assert (proposal.not_handled, proposal.repair_rounds) == ([], 0)
    # Step 2 only got the requirement that needs a rule (not the one a current rule covers)
    assert "1. (page 1, outcome: require_document)" in model.calls[DraftRulebook][0][0].content
    assert OVER_65 not in model.calls[DraftRulebook][0][0].content


def test_a_not_handled_requirement_goes_back_to_the_model():
    model = StepModel(
        [requirements((BMI_40, "require_document"), (OVER_65, "decline"))],
        [draft(("high_bmi_report", 1)), draft(("high_bmi_report", 1), ("too_old", 2, "decline"))],
    )
    proposal = propose(model)

    repair = model.calls[DraftRulebook][1][-1].content
    to_fix = repair.split("REQUIREMENTS TO FIX:")[1]
    # Only the unanswered requirement goes back; the valid rule is shown as kept, not to fix
    assert f"2. (page 1, outcome: decline) Summary of: {OVER_65}" in to_fix
    assert "Your answer: none. Problem: no rule written for it" in to_fix
    assert "1. (page" not in to_fix
    assert "- high_bmi_report: IF bmi greater_than 40 THEN require_document" in repair
    assert [r.rule.name for r in proposal.rules] == ["high_bmi_report", "too_old"]
    assert (proposal.not_handled, proposal.repair_rounds) == ([], 1)


def test_a_requirement_still_not_handled_after_the_repairs_is_shown_to_the_reviewer():
    model = StepModel(
        [requirements((BMI_40, "require_document"), (OVER_65, "decline"))],
        [draft(("high_bmi_report", 1))],
    )
    proposal = propose(model)
    assert proposal.not_handled == [f"requirement 2 (page 1): Summary of: {OVER_65}"]


def test_no_new_requirements_means_no_second_call():
    model = StepModel([requirements((OVER_65, "decline", "max_age"))], [])
    proposal = propose(model, sample_rulebook())
    assert model.calls[DraftRulebook] == []
    assert proposal.rules == []


# ---- Accept lines: their opposite rule, built by code ----


def test_an_accept_line_becomes_a_decline_rule_built_by_code():
    model = StepModel(
        [requirements((OVER_65, "accept"))],  # read as "must be 18 to 64"
        [
            draft(
                parameters=[AGE],
                acceptances=[acceptance(1, condition("age", "between", [18, 64]))],
            )
        ],
    )
    proposal = propose(model)

    [suggested] = proposal.rules
    assert suggested.problems == []
    assert suggested.rule.outcome == "decline"
    assert suggested.rule.source.quote == OVER_65  # the requirement's checked quote
    assert suggested.rule.conditions.model_dump() == {
        "match": "any",
        "items": [
            {"parameter": "age", "operator": "less_than", "value": 18},
            {"parameter": "age", "operator": "greater_than", "value": 64},
        ],
    }


def test_who_the_accept_line_is_about_is_kept_as_it_is():
    model = StepModel(
        [requirements((HEART, "accept"))],
        [
            draft(
                parameters=[],
                acceptances=[
                    acceptance(
                        1,
                        condition("smoker", "equals", False),
                        about=condition("conditions", "contains", "heart_disease"),
                    )
                ],
            )
        ],
    )
    [suggested] = propose(model, sample_rulebook()).rules
    assert suggested.problems == []
    assert suggested.rule.conditions.model_dump() == {
        "match": "all",
        "items": [
            condition("conditions", "contains", "heart_disease"),
            condition("smoker", "not_equals", False) | {"match": "any"},
        ],
    }


def test_an_accept_line_with_no_opposite_rule_is_listed_for_the_reviewer():
    model = StepModel([requirements((HEART, "accept"))], [draft(acceptances=[acceptance(1, None)])])
    proposal = propose(model, sample_rulebook())
    assert (proposal.rules, proposal.not_handled, proposal.repair_rounds) == ([], [], 0)
    assert proposal.requirement_without_rules == [
        f"requirement 1 (page 2): Summary of: {HEART} (no rule: the others are fine too)"
    ]


def test_a_plain_rule_for_an_accept_line_is_flagged():
    checked_requirements, _ = validate(requirements((BMI_40, "accept")))
    rulebook, problems_by_rule, _ = build_normal_rules(
        draft(("high_bmi_report", 1)), checked_requirements
    )
    assert len(rulebook.rules) == 1  # never deleted
    assert problems_by_rule == {
        "high_bmi_report": [
            "requirement 1 is an accept line: answer it under acceptances (as the text says "
            "it), not as a rule"
        ]
    }


def test_an_acceptance_for_another_kind_of_requirement_is_flagged():
    checked_requirements, _ = validate(requirements((BMI_40, "refer")))
    rules, _, problems = build_opposite_rules(
        draft(acceptances=[acceptance(1, condition("bmi", "less_than", 40))]), checked_requirements
    )
    assert rules == []
    assert problems == [
        "acceptance for requirement 1: there is not an accept requirement 1; acceptances are "
        "only for accept requirements"
    ]


def test_an_age_opposite_next_to_a_document_rule_for_60_to_64_is_fine():
    checked_requirements, _ = validate(
        requirements((OVER_65, "accept"), (BMI_40, "require_document"))
    )
    ecg = {
        "requirement": 2,
        "name": "ecg_60_to_64",
        "description": "60 to 64 need an ECG",
        "rule_type": "automatic",
        "conditions": {
            "match": "all",
            "items": [
                {"parameter": "age", "operator": "between", "value": [60, 64]},
                {"parameter": "documents_provided", "operator": "not_contains", "value": "ecg"},
            ],
        },
        "outcome": "require_document",
    }
    answer = DraftRulebook.model_validate(
        {
            "parameters": [
                AGE,
                {
                    "name": "documents_provided",
                    "kind": "document",
                    "value_type": "list",
                    "description": "The documents the applicant provided",
                    "allowed_values": ["ecg"],
                },
            ],
            "rules": [ecg],
            "acceptances": [acceptance(1, condition("age", "between", [18, 64]))],
        }
    )
    proposal, problems = build_and_validate_rules(answer, checked_requirements, None, GUIDE, None)
    assert problems == []
    assert len(proposal.rules) == 2


def test_a_repair_cannot_touch_requirements_that_were_right():
    # Requirement 3 is unanswered. The repair answers it, but also rewrites requirement 1 (valid,
    # so frozen): that part is ignored, and requirement 1 keeps its rule
    first = draft(("high_bmi_report", 1), acceptances=[acceptance(2, None)])
    repair = draft(("rewritten_rule", 1), ("too_old", 3, "decline"))
    model = StepModel(
        [requirements((BMI_40, "require_document"), (HEART, "accept"), (OVER_65, "decline"))],
        [first, repair],
    )
    proposal = propose(model)
    assert [r.rule.name for r in proposal.rules] == ["high_bmi_report", "too_old"]
    assert proposal.not_handled == []


def test_a_repair_that_answers_nothing_keeps_the_old_answer():
    # The repair sends nothing for the requirement to fix: the old (flagged) rule stays
    first = draft(("too_old", 1, "refer"))  # wrong outcome: decline
    model = StepModel([requirements((OVER_65, "decline"))], [first, draft()])
    proposal = propose(model)
    assert [r.rule.name for r in proposal.rules] == ["too_old"]
    assert proposal.rules[0].problems  # still flagged for the reviewer
    assert proposal.repair_rounds == 0  # no repair was kept


# ---- Every problem shown on its rule ----


def test_problems_found_in_step_2_are_on_the_rule_and_sent_to_the_model():
    checked_requirements, _ = validate(requirements((BMI_40, "accept_with_terms")))
    proposal, problems = build_and_validate_rules(
        draft(("high_bmi_report", 1)), checked_requirements, None, GUIDE, None
    )
    wrong_outcome = (
        "its outcome is require_document, but requirement 1 says accept_with_terms "
        "(so the outcome is refer)"
    )
    assert proposal.rules[0].problems == [wrong_outcome]  # for the reviewer
    assert f"rule high_bmi_report: {wrong_outcome}" in problems  # and for the repair loop


def test_a_problem_still_there_after_the_repairs_stays_on_the_rule():
    # The model keeps writing a plain rule for an accept line: the problem reaches the reviewer
    model = StepModel([requirements((BMI_40, "accept"))], [draft(("high_bmi_report", 1))])
    proposal = propose(model)
    assert len(model.calls[DraftRulebook]) == 3  # the first answer and 2 repairs
    assert proposal.rules[0].problems == [
        "requirement 1 is an accept line: answer it under acceptances (as the text says it), "
        "not as a rule"
    ]


# ---- The judge: reads the final rules once, for the reviewer ----


def test_the_judge_reads_the_final_rules_once_and_its_verdict_is_not_sent_back():
    model = StepModel(
        [requirements((OVER_65, "decline"))],
        [draft(("too_old", 1, "decline"))],
        [
            JudgeAnswer.model_validate(
                {
                    "verdicts": [
                        {"about": "too_old", "reasoning": "Wrong limit.", "verdict": "incorrect"}
                    ]
                }
            )
        ],
    )
    proposal = propose(model)

    assert len(model.calls[DraftRulebook]) == 1  # no repair because of the judge
    assert len(model.calls[JudgeAnswer]) == 1
    assert proposal.rules[0].judge_verdict.verdict == "incorrect"
    assert proposal.rules[0].problems == []  # the judge's view isn't a code problem


def test_no_judge_when_there_is_nothing_to_judge():
    model = StepModel([requirements((OVER_65, "decline", "max_age"))], [])
    propose(model, sample_rulebook())
    assert model.calls[JudgeAnswer] == []


# ---- Selective repair: what goes back, and what is kept ----


def test_only_unanswered_and_wrong_requirements_are_sent_back():
    checked_requirements, _ = validate(
        requirements((BMI_40, "require_document"), (OVER_65, "decline"), (HEART, "refer"))
    )
    answer = draft(("high_bmi_report", 1), ("too_old", 2, "refer"))  # 2: wrong outcome; 3: none
    proposal, _ = build_and_validate_rules(answer, checked_requirements, None, GUIDE, None)
    targets = find_requirements_to_repair(answer, proposal, checked_requirements)
    assert [target.number for target in targets] == [2, 3]


def test_a_worse_merged_candidate_is_not_kept():
    # The repair keeps requirement 2's wrong outcome and adds an unknown parameter: more problems
    # than before, so the first answer is kept
    first = draft(("high_bmi_report", 1), ("too_old", 2, "refer"))
    broken = draft(("too_old", 2, "refer"))
    broken.rules[0].conditions.items[0].parameter = "made_up_parameter"
    model = StepModel(
        [requirements((BMI_40, "require_document"), (OVER_65, "decline"))], [first, broken]
    )
    proposal = propose(model)
    assert proposal.repair_rounds == 0
    assert [r.rule.outcome for r in proposal.rules] == ["require_document", "refer"]
