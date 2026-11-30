"""The judge reads the final rules once and puts its verdicts on the proposal, for the reviewer.
The LLM is replaced by a fixed answer."""

import asyncio

from app.rules.generation.extraction import JudgeVerdict, Proposal, SuggestedRule
from app.rules.generation.judge import NO_VERDICT, JudgeAnswer, judge_proposal
from tests.rules.sample import sample_rulebook
from tests.rules.test_extraction import GUIDE

MAX_AGE, SMOKER_REVIEW = sample_rulebook().rules[:2]
NO_RULE_LINE = "requirement 3 (page 1): Smokers are eligible. (no rule: the others are too)"


class FixedJudge:
    """Gives one fixed answer, and keeps the prompt it was sent."""

    def __init__(self, *verdicts: tuple[str, str, str]):
        self.answer = JudgeAnswer.model_validate(
            {
                "verdicts": [
                    {"about": about, "reasoning": reasoning, "verdict": verdict}
                    for about, verdict, reasoning in verdicts
                ]
            }
        )
        self.prompts = []

    async def structured(self, system, messages, output):
        self.prompts.append(messages[0].content)
        return self.answer


def proposal() -> Proposal:
    return Proposal(
        based_on_version=None,
        document=GUIDE,
        parameters=[],
        rules=[SuggestedRule(MAX_AGE), SuggestedRule(SMOKER_REVIEW)],
        already_exist=[],
        requirement_without_rules=[NO_RULE_LINE],
    )


def judge(model: FixedJudge) -> Proposal:
    return asyncio.run(judge_proposal(model, [], proposal(), sample_rulebook()))


def test_each_rule_gets_its_verdict_and_a_skipped_rule_is_uncertain():
    judged = judge(FixedJudge(("max_age", "correct", "As the text says.")))
    assert judged.rules[0].judge_verdict == JudgeVerdict(
        verdict="correct", reasoning="As the text says."
    )
    assert judged.rules[1].judge_verdict == NO_VERDICT


def test_doubts_about_accept_lines_left_without_a_rule_become_notes():
    judged = judge(
        FixedJudge(
            ("requirement 3", "incorrect", "Only these applicants are eligible."),
            ("requirement 4", "uncertain", "The text doesn't say."),
            ("requirement 5", "correct", "Fine."),
            ("made_up_rule", "incorrect", "Something."),
        )
    )
    assert judged.judge_notes == [
        "requirement 3: judge (incorrect): Only these applicants are eligible.",
        "requirement 4: judge (uncertain): The text doesn't say.",
    ]
    assert [r.judge_verdict for r in judged.rules] == [NO_VERDICT, NO_VERDICT]


def test_the_judge_sees_each_rule_as_code_writes_it_with_its_words():
    model = FixedJudge()
    judge(model)
    [prompt] = model.prompts
    assert "- max_age: IF age greater_than 65 THEN decline" in prompt
    assert f'Words: "{MAX_AGE.source.quote}"' in prompt
    assert f"- {NO_RULE_LINE}" in prompt
