"""The repair loops: ask the model, check its answer in code, and send the problems back to fix.

- ask_with_repairs (step 1, requirements): the whole answer goes back with its problems.
- ask_with_selective_repairs (step 2, rules): only the requirements that are wrong go back; the
  rest of the answer is frozen, and each fix is merged in and checked before it's accepted.

Like AUI's agent builder (validate → send the errors back → fix, at most 3 attempts). A plain
loop, no LangGraph: the flow is a straight line.

A repair NEVER removes items. Deleting a requirement or a rule also removes its problems, so
"fewest problems" would reward deleting what's hard to fix. An answer with fewer items than an
earlier one is never kept, and the model is told to send them back. What it can't fix stays,
with its problem, and the underwriter decides when reviewing.
"""

from collections.abc import Callable

from pydantic import BaseModel

from app.infrastructure.llm import LanguageModel, LanguageModelError, Message
from app.rules.domain.models import Rulebook
from app.rules.generation.extraction import Proposal
from app.rules.generation.prompts import (
    RULES_PROMPT,
    build_repair_prompt,
    build_rules_repair_prompt,
)
from app.rules.generation.requirements import (
    CheckedRequirement,
    DraftRulebook,
    answered_requirement_numbers,
    find_replaceable_parameters,
    find_requirements_to_repair,
    map_rules_to_requirements,
)

# Repair rounds after the first answer, so at most 3 model calls per step. Each call takes
# around 20-40 seconds, so more rounds would make the user wait too long.
MAX_REPAIRS = 2


async def ask_with_repairs[Answer: BaseModel, Checked](
    model: LanguageModel,
    system: str,
    prompt: str,
    output: type[Answer],
    check: Callable[[Answer], tuple[Checked, list[str]]],
    count: Callable[[Answer], int],
) -> tuple[Checked, int]:
    """The checked answer with the fewest problems that removed nothing (a repair can make things
    worse), and the repair round it came from (0 = the first answer). `check` returns the
    checked answer and its problems, written as "rule x: problem"; `count` how many items an
    answer has (requirements, rules)."""
    conversation = [Message("user", prompt)]
    best: tuple[Checked, int, int] | None = None  # checked answer, problem count, round
    most_items = 0

    for round_number in range(MAX_REPAIRS + 1):
        try:
            answer = await model.structured(system, conversation, output)
        except LanguageModelError as error:  # say which step and round, to find the cause
            when = "the first answer" if round_number == 0 else f"repair {round_number}"
            raise LanguageModelError(f"{error} [{output.__name__}, {when}]") from error
        checked, problems = check(answer)

        items = count(answer)
        if items < most_items:  # it deleted instead of fixing: never kept
            problems = [
                f"you removed items: an earlier answer had {most_items}, this one has {items}. "
                "Send every item back; keep the ones you can't fix as they are",
                *problems,
            ]
        else:
            most_items = items
            if best is None or len(problems) <= best[1]:
                best = (checked, len(problems), round_number)
        if not problems or round_number == MAX_REPAIRS:
            break

        # Show the model its own answer and what's wrong with it
        conversation += [
            Message("assistant", answer.model_dump_json(exclude_none=True)),
            Message("user", build_repair_prompt(problems)),
        ]

    checked, _, round_number = best
    return checked, round_number


async def ask_with_selective_repairs(
    model: LanguageModel,
    prompt: str,
    requirements: list[CheckedRequirement],
    check: Callable[[DraftRulebook], tuple[Proposal, list[str]]],
    current: Rulebook | None,
) -> tuple[Proposal, int]:
    """Step 2: one answer for every requirement, then up to MAX_REPAIRS rounds that send back only
    the requirements that are wrong. Each fix is merged into the draft and checked as a whole; it's
    kept only if it's no worse (see is_better). Returns the proposal and the last kept round."""
    draft = await _ask(model, prompt, "the first answer")
    proposal, problems = check(draft)
    kept_round = 0

    for round_number in range(1, MAX_REPAIRS + 1):
        targets = find_requirements_to_repair(draft, proposal, requirements)
        if not targets:
            break
        repair_prompt = build_rules_repair_prompt(targets, requirements, draft, proposal, current)
        repair = await _ask(model, repair_prompt, f"repair {round_number}")

        target_numbers = {target.number for target in targets}
        replaceable = find_replaceable_parameters(draft, proposal, target_numbers)
        candidate = merge_repair(draft, repair, target_numbers, replaceable)
        if candidate == draft:  # the repair changed nothing
            continue
        candidate_proposal, candidate_problems = check(candidate)
        if is_better(draft, proposal, problems, candidate, candidate_proposal, candidate_problems):
            draft, proposal, problems = candidate, candidate_proposal, candidate_problems
            kept_round = round_number

    return proposal, kept_round


def merge_repair(
    draft: DraftRulebook,
    repair: DraftRulebook,
    target_numbers: set[int],
    replaceable_parameters: set[str],
) -> DraftRulebook:
    """The draft with the repair's answers for the target requirements. A target the repair didn't
    answer keeps its old answer; anything the repair wrote for another requirement is ignored.
    Parameters: new names are added; an existing one is replaced only if it's replaceable."""
    repaired = answered_requirement_numbers(repair) & target_numbers

    rules = [rule for rule in draft.rules if rule.requirement not in repaired]
    rules += [rule for rule in repair.rules if rule.requirement in repaired]
    acceptances = [a for a in draft.acceptances if a.requirement not in repaired]
    acceptances += [a for a in repair.acceptances if a.requirement in repaired]

    parameters = {parameter.name: parameter for parameter in draft.parameters}
    for parameter in repair.parameters:
        if parameter.name not in parameters or parameter.name in replaceable_parameters:
            parameters[parameter.name] = parameter

    return DraftRulebook(parameters=list(parameters.values()), rules=rules, acceptances=acceptances)


def is_better(
    draft: DraftRulebook,
    proposal: Proposal,
    problems: list[str],
    candidate: DraftRulebook,
    candidate_proposal: Proposal,
    candidate_problems: list[str],
) -> bool:
    """A merged candidate is kept only if: every requirement answered before is still answered;
    every rule that was valid before still exists and is still valid; and it has no more problems
    overall."""
    if not answered_requirement_numbers(draft) <= answered_requirement_numbers(candidate):
        return False
    valid_before = {suggested.rule.name for suggested in proposal.rules if not suggested.problems}
    valid_after = {
        suggested.rule.name for suggested in candidate_proposal.rules if not suggested.problems
    }
    still_in_candidate = set(map_rules_to_requirements(candidate))
    if not (valid_before & still_in_candidate) <= valid_after:
        return False
    return len(candidate_problems) <= len(problems)


async def _ask(model: LanguageModel, prompt: str, when: str) -> DraftRulebook:
    try:
        return await model.structured(RULES_PROMPT, [Message("user", prompt)], DraftRulebook)
    except LanguageModelError as error:  # say which round, to find the cause
        raise LanguageModelError(f"{error} [DraftRulebook, {when}]") from error
