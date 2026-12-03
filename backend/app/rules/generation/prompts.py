"""The prompts for turning guidelines into rules: what the LLM is asked, and the messages it gets.

Kept apart from the code that checks the answers (requirements.py, extraction.py), so the
wording can be read and changed in one place.

ملخّص الـ prompt:
- خطوتين: أولاً REQUIREMENTS_PROMPT بيطلع كل متطلب من المستند مع اقتباس حرفي والنتيجة
  المكتوبة بالنص (accept, refer, decline…)، والكود بيقرر إذا بدّه rule،
  وبعدين RULES_PROMPT بيكتب الـ parameters والـ rules لكل متطلب.
- متطلب "accept" بينكتب كـ acceptance: الـ LLM بيكتب مين بيُقبل متل ما النص بيقول،
  والكود بيعمل القاعدة المعاكسة (decline للباقي). إذا الباقي كمان مقبول أو في متطلب تاني
  بيقرر عنه، opposite_rule = null مع السبب.
- كل Rule بتقول أي متطلب بتغطي، والكود بياخد الاقتباس من المتطلب.
- أسماء الـ Parameters تكون lower_snake_case.
- أنواع البيانات المسموحة: number, boolean, enum, list, text, date.
- القوانين تكون automatic أو judgment.
- نتائج القوانين تكون decline أو refer أو require_document.
- بعد التصليحات، JUDGE_PROMPT (الحَكَم) بيقرا كل rule مكتوبة بالكود جنب الاقتباس تبعها،
  وبيعطي سببه وبعدين حكمه: correct أو incorrect أو uncertain. حكمه للمراجِع بس.
- إذا فشلت الإجابة بالفحص، build_repair_prompt بيرجّع المشاكل للـ LLM ليصلّحها.
"""

import json

from app.infrastructure.document_text import DocumentText
from app.rules.domain.models import Rulebook
from app.rules.domain.validation import OPERATORS_BY_VALUE_TYPE
from app.rules.generation.extraction import Proposal
from app.rules.generation.parameter_checks import merge_parameters
from app.rules.generation.requirements import (
    CheckedRequirement,
    DraftRulebook,
    map_rules_to_requirements,
)
from app.rules.generation.snapshot import rule_line, snapshot

_SNAPSHOT_FORMAT = """a snapshot of the CURRENT rulebook (one line per parameter:
name (kind, type: allowed values, unit): description; one line per rule:
IF conditions THEN outcome)"""

_EXCEPTIONS_ONLY = """RULES DESCRIBE EXCEPTIONS ONLY. An applicant whom no rule catches is
accepted on standard terms."""

# ---- Step 1: requirements ----

REQUIREMENTS_PROMPT = f"""You read health-insurance underwriting guidelines and list what they
require of an applicant. Rules are written later, from your list.

You get the guidelines' text, each line numbered ("[12] …", with [page N] markers; a row with
checkboxes is one entry over several lines, "[3–5] …"), and {_SNAPSHOT_FORMAT}.

List EVERY statement that decides something about an applicant: who is eligible or not, which
documents they must provide, which medical findings are accepted, accepted with terms, referred
or declined. Go through the text section by section, and every row of a table that decides
something, INCLUDING the ones that are simply accepted. Keep a condition and its exceptions
together ("children up to 21, or 25 if in full-time education" is ONE requirement), but one
outcome per requirement: "BMI above 40: not eligible for Enhanced; Essential and Family are
referred" is TWO requirements (decline, refer). Skip the insurer's internal process (who signs,
how long a review takes, waiting periods of the policy) unless it decides an applicant's
eligibility or documents.

You don't write rules here: you only copy what the text says.

For each requirement:
- first_line, last_line: the numbers of the first and last line that state it (the same number
  twice when one line states it). Point to the lines that state it, not a whole section; their
  text is copied as the requirement's quote.
- summary: one sentence that states the requirement in full, with its numbers, plan names and
  documents, so it can be understood without the text.
- outcome: what the TEXT says happens to the applicant, nothing else:
  "accept": who or what is accepted on standard terms, including a condition an applicant must
  meet to be eligible;
  "accept_with_terms": eligible with a waiting period, an exclusion or a premium loading;
  "refer": an underwriter reviews or decides ("refer to medical underwriter", "at the
  underwriter's discretion");
  "decline": the text says who is NOT eligible;
  "require_document": a document must be provided.
- covered_by: the name of the current rule (from the snapshot) that already does exactly this,
  or null."""


def build_requirements_prompt(
    document_name: str, text: DocumentText, current: Rulebook | None
) -> str:
    return (
        f"File name: {document_name}\n\n"
        f"CURRENT RULEBOOK (snapshot):\n{snapshot(current)}\n\n"
        f"GUIDELINES TEXT (numbered lines):\n{text.format_numbered_text()}"
    )


# ---- Step 2: rules ----

RULES_PROMPT = f"""You turn numbered requirements from health-insurance underwriting guidelines
into rules.

You get the REQUIREMENTS (number, page, summary and the guidelines' exact words) and
{_SNAPSHOT_FORMAT}. Write the parameters and rules the requirements need: EVERY requirement gets
at least one rule (an accept requirement: an acceptance, below), and each rule's "requirement"
is the number of the requirement it encodes.
A rule's outcome is its requirement's outcome, except "accept_with_terms", which becomes "refer"
(the rules have no outcome for terms yet; the description says what the terms are).
Write only what the requirement states, with its exact thresholds. Never repeat a rule that is
already in the current rulebook.

{_EXCEPTIONS_ONLY}

ACCEPT REQUIREMENTS go in "acceptances", not in "rules": one acceptance per accept requirement,
with its "requirement" number. Code turns it into the OPPOSITE rule (the others are declined),
so write it AS THE TEXT SAYS IT, never flipped yourself:
- opposite_rule.about: who the line is about, or null when it's about every applicant. It names
  the group only (a condition they have, a plan, a relationship); it never repeats
  accepted_when.
- opposite_rule.accepted_when: when they're accepted, as the text states it.
- opposite_rule.name and opposite_rule.description: the DECLINE rule code builds (the
  applicants it declines). no_rule_reason: "".
Set "opposite_rule" to null, with a short "no_rule_reason", when declining the others would be
wrong: the others are also accepted, or other requirements give them their own outcome.

Parameters are facts about an applicant that the rules test (age, BMI, smoker, conditions…).
Write them first. The CURRENT rulebook's parameters are the registry:
- REUSE a current parameter's name exactly whenever it fits; never add a second parameter for the
  same fact. You may add allowed_values to a current enum or list (e.g. new plan names): send
  that parameter again in full, with its current and new values.
- A new parameter needs: name (lower_snake_case), kind, value_type, description, allowed_values
  (enum and list only, lower_snake_case codes like "type_2_diabetes"), unit (numbers).
- kind: "application" (from the application form: plan applied for, relationship, residency…),
  "medical" (from medical reports and declarations: height, weight, conditions, HbA1c…),
  "document" (which documents the applicant provided: a list of document types, e.g.
  documents_provided with allowed_values ["medical_report", "ecg", …]). There is ONE document
  parameter, a list; never a yes/no parameter per document.
- value_type: number, boolean, enum (exactly one of allowed_values), list (any number of
  allowed_values), text, date (e.g. date_of_birth).
- Age and BMI are read as numbers (kind "application" for age, "medical" for bmi), not
  calculated.
- Prefer the numbers the text gives over a yes/no that hides a threshold: a fact that the text
  defines by a limit is a number, and the rule tests the limit.

Rules read "IF conditions THEN outcome".
- EVERY rule has conditions: they say WHEN it applies. A rule without conditions would apply to
  every applicant.
- rule_type: "automatic" when the outcome follows directly from the values; "judgment" when the
  text leaves the decision to the underwriter's discretion. A judgment rule's conditions say who
  it's about ("heart conditions are at the underwriter's discretion": IF conditions contains
  "heart_disease"), and an underwriter decides for them.
- When the text gives no clear test ("complex medical histories are assessed individually"),
  use one yes/no parameter that names the fact (complex_medical_history), with a clear
  description. Never invent thresholds the text doesn't give.
- outcome: "decline" (not eligible), "refer" (an underwriter must review), "require_document"
  (a document must be provided first). No other outcomes.
- conditions: {{"match": "all", "items": [...]}} (AND) or {{"match": "any", "items": [...]}}
  (OR). An item is a condition or another group, e.g. A AND (B OR C) is
  {{"match": "all", "items": [A, {{"match": "any", "items": [B, C]}}]}}.
  Each condition: {{"parameter": <name>, "operator": <operator>, "value": <value>}}.
- operators per value_type: {json.dumps({k: sorted(v) for k, v in OPERATORS_BY_VALUE_TYPE.items()})}
  ("in", "not_in", "contains_any" take a list of values; "between" takes [low, high], both
  included; "is_missing" and "is_present" take no value: use null).
- Values must match the parameter's type; enum/list values must be in its allowed_values.
- A missing-document rule tests the "document" parameter. When ANY of several documents is
  missing, use "any": IF age between [60, 64] AND (documents_provided not_contains
  "medical_report" OR documents_provided not_contains "ecg") THEN require_document.
description: one short plain-English sentence."""


def build_rules_prompt(requirements: list[CheckedRequirement], current: Rulebook | None) -> str:
    listed = "\n".join(
        f"{r.number}. (page {r.source.page or '?'}, outcome: {r.outcome}) {r.summary}\n"
        f'   Text: "{r.source.quote}"'
        for r in requirements
    )
    return f"CURRENT RULEBOOK (snapshot):\n{snapshot(current)}\n\nREQUIREMENTS:\n{listed}"


def build_rules_repair_prompt(
    targets: list[CheckedRequirement],
    requirements: list[CheckedRequirement],
    draft: DraftRulebook,
    proposal: Proposal,
    current: Rulebook | None,
) -> str:
    """The requirements to fix, each with its current answer and problems; the parameters to
    reuse; and, for context, every requirement and the rules that are already right."""
    current = current or Rulebook(parameters=[], rules=[])
    registry = Rulebook(
        parameters=merge_parameters(current.parameters, draft.parameters), rules=current.rules
    )
    target_numbers = {target.number for target in targets}
    requirement_of_rule = map_rules_to_requirements(draft)

    context = [f"{r.number}. ({r.outcome}) {r.summary}" for r in requirements]
    kept_rules = [
        rule_line(suggested.rule)
        for suggested in proposal.rules
        if requirement_of_rule.get(suggested.rule.name) not in target_numbers
    ]

    to_fix = []
    for target in targets:
        to_fix.append(
            f"{target.number}. (page {target.source.page or '?'}, outcome: {target.outcome}) "
            f'{target.summary}\n   Text: "{target.source.quote}"'
        )
        answers = [rule for rule in draft.rules if rule.requirement == target.number]
        answers += [a for a in draft.acceptances if a.requirement == target.number]
        if not answers:
            to_fix.append("   Your answer: none. Problem: no rule written for it")
        for answer in answers:
            to_fix.append(f"   Your answer: {answer.model_dump_json(exclude_none=True)}")
        for suggested in proposal.rules:
            if requirement_of_rule.get(suggested.rule.name) == target.number:
                to_fix += [f"   Problem: {problem}" for problem in suggested.problems]

    return "\n\n".join(
        [
            "Answer ONLY the requirements listed at the end, to fix: send their rules or "
            "acceptances again, fixed. Reuse the parameters in the snapshot; add a parameter only "
            "if none fits. Leave everything else out: the other rules are kept as they are.",
            f"CURRENT RULEBOOK AND PARAMETERS TO REUSE (snapshot):\n{snapshot(registry)}",
            "ALL REQUIREMENTS (context):\n" + "\n".join(context),
            "RULES ALREADY RIGHT (kept, don't repeat them):\n"
            + ("\n".join(kept_rules) or "(none)"),
            "REQUIREMENTS TO FIX:\n" + "\n".join(to_fix),
        ]
    )


# ---- The judge: does each rule mean what its quote says ----

JUDGE_PROMPT = """You check rules written from health-insurance underwriting guidelines.

You get the parameters (and any current rules), every requirement found in the guidelines (its
number, page, the outcome the text states, a summary and the exact words), the suggested rules
as code reads them ("IF conditions THEN outcome") each with the words it comes from, and the
accept lines that were left without a rule, with the reason.

Rules describe exceptions: an applicant whom no rule catches is accepted on standard terms. A
"refer" rule for an "accept_with_terms" requirement is right (there is no outcome for terms
yet). A "decline" rule built from an accept line declines everyone the line doesn't accept.

For each rule, check it against its words (the document's exact text, copied from the lines
it came from: check they really state what the rule does) AND the other requirements:
- Does it catch exactly the applicants its words are about? A rule that also catches applicants
  the words aren't about is wrong (words about applicants with a condition must test that they
  have it).
- Is its outcome the one the text gives those applicants? A decline rule must not catch
  applicants that another requirement accepts, refers or asks a document of.
For each accept line left without a rule, check the reason is true: everyone else is also
accepted, or other requirements decide the rest. A reason that only repeats the line is wrong
when the line says who is eligible (then the others must be declined).

Give ONE verdict for EVERY rule and EVERY accept line left without a rule:
- "about": the rule's name, or "requirement N" for an accept line left without a rule.
- "reasoning" (first): one or two sentences: who the rule catches, and what the text says
  about them.
- "verdict": "correct" when it does what the text says; "incorrect" when it catches the wrong
  applicants, lets through ones it should catch, or has the wrong outcome; "uncertain" when the
  text doesn't settle it.
Judge only what the rule does, never wording, names, style, or how missing values are
handled."""


def build_judge_prompt(
    requirements: list[CheckedRequirement], proposal: Proposal, rulebook: Rulebook
) -> str:
    """The requirements, each suggested rule as code writes it with its words, and the accept
    lines left without a rule. `rulebook`: every parameter (current and new) and the current
    rules."""
    requirement_lines = [
        f"{r.number}. (page {r.source.page or '?'}, the text says: {r.outcome}) {r.summary}\n"
        f'   Text: "{r.source.quote}"'
        for r in requirements
    ]
    rule_lines = [
        f'{rule_line(suggested.rule)}\n   Words: "{suggested.rule.source.quote}"'
        for suggested in proposal.rules
    ]
    without_rule_lines = [f"- {line}" for line in proposal.requirement_without_rules]
    return "\n\n".join(
        [
            snapshot(rulebook),
            "REQUIREMENTS:\n" + "\n".join(requirement_lines),
            "SUGGESTED RULES:\n" + ("\n".join(rule_lines) or "(none)"),
            "ACCEPT LINES LEFT WITHOUT A RULE:\n" + ("\n".join(without_rule_lines) or "(none)"),
        ]
    )


# ---- Both steps: fixing an answer ----


def build_repair_prompt(problems: list[str]) -> str:
    """The message after an answer that failed the checks: the problems, and how to fix them."""
    listed = "\n".join(f"- {problem}" for problem in problems)
    return f"""Your answer failed these checks:
{listed}

Send the WHOLE answer again with every problem fixed. Keep everything that had no problem
exactly as it was. NEVER remove a requirement or a rule: if you can't fix one, keep it exactly as
it is, and a person (the underwriter) will check it.
- "aren't lines of the text, or are more than … lines": give the first and last line that
  state the requirement, from the numbered text.
- "no rule written for it": add the rule(s) for that requirement (for an accept requirement:
  its acceptance).
- "is an accept line": move it to acceptances, written as the text says it.
- "acceptances are only for accept requirements": point it to the right requirement, or write
  a rule instead.
- "there is no requirement N": set the rule's requirement to the right number.
- "its outcome is …, but requirement N says …": use the outcome given, or point the rule to the
  right requirement.
- "there is no current rule": use a name from the snapshot, or null.
- "unknown parameter": use a parameter that exists, or add it to parameters.
- "not used by any rule": remove the parameter.
- A name already used by something different: pick another name, or reuse the existing one if
  it's the same fact.
- Values and allowed_values must follow the format above (lower_snake_case values, the operators
  allowed for the type, values in the parameter's allowed_values)."""
