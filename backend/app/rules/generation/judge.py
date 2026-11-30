"""The judge: an LLM that reads the final rules and says whether each MEANS what its words say.

The code checks catch what code can see (a quote not in the text, an unknown parameter, the
wrong outcome). They can't see a rule that is well formed but wrong in meaning. So after the
repairs, the judge reads each rule as code writes it ("IF … THEN …"), next to its words and the
other requirements, and the accept lines left without a rule. For each it gives its reasoning,
then a verdict: correct, incorrect or uncertain.

The judge only advises the reviewer: its verdicts are shown on the page, never sent back to the
LLM, and it never changes or removes anything. A rule it skipped is "uncertain".
"""

from dataclasses import replace

from app.infrastructure.llm import LanguageModel, Message
from app.rules.domain.models import Rulebook, Strict
from app.rules.generation.extraction import JudgeVerdict, Proposal, VerdictKind
from app.rules.generation.parameter_checks import merge_parameters
from app.rules.generation.prompts import JUDGE_PROMPT, build_judge_prompt
from app.rules.generation.requirements import CheckedRequirement

NO_VERDICT = JudgeVerdict(verdict="uncertain", reasoning="The judge gave no verdict on this rule.")


class Verdict(Strict):
    about: str  # a rule's name, or "requirement N" for an accept line left without a rule
    reasoning: str  # first, so the verdict follows from it
    verdict: VerdictKind


class JudgeAnswer(Strict):
    verdicts: list[Verdict]


async def judge_proposal(
    model: LanguageModel,
    requirements: list[CheckedRequirement],
    proposal: Proposal,
    current: Rulebook | None,
) -> Proposal:
    """The proposal with the judge's verdict on each rule, and its doubts about the accept lines
    left without a rule in `judge_notes`."""
    current = current or Rulebook(parameters=[], rules=[])
    new_parameters = [suggested.parameter for suggested in proposal.parameters]
    rulebook = Rulebook(
        parameters=merge_parameters(current.parameters, new_parameters), rules=current.rules
    )
    prompt = build_judge_prompt(requirements, proposal, rulebook)
    answer = await model.structured(JUDGE_PROMPT, [Message("user", prompt)], JudgeAnswer)

    verdicts_by_about = {}
    for verdict in answer.verdicts:
        verdicts_by_about.setdefault(verdict.about.strip(), verdict)

    rules = []
    for suggested in proposal.rules:
        verdict = verdicts_by_about.get(suggested.rule.name)
        if verdict is None:
            judge_verdict = NO_VERDICT
        else:
            judge_verdict = JudgeVerdict(verdict=verdict.verdict, reasoning=verdict.reasoning)
        rules.append(replace(suggested, judge_verdict=judge_verdict))

    judge_notes = []
    for about, verdict in verdicts_by_about.items():
        if about.startswith("requirement ") and verdict.verdict != "correct":
            judge_notes.append(f"{about}: judge ({verdict.verdict}): {verdict.reasoning}")

    return replace(proposal, rules=rules, judge_notes=judge_notes)
