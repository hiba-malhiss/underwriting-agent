"""The opposite of a rule's conditions, built by code so the logic can't slip.

Used for "accept" lines: the text says who IS accepted, and the rule needs the opposite (who
is declined). The LLM writes the conditions as the text says them; code builds their opposite.
Flipping conditions by hand is where AND/OR and < / <= go wrong.

The opposite of "A AND B" is "NOT A OR NOT B", and the opposite of "A OR B" is "NOT A AND NOT B"
(De Morgan); each single condition gets its opposite operator. This also holds with the
evaluator's missing values (unknown stays unknown), so a missing value never becomes "passed".
"""

from app.rules.domain.models import Condition, ConditionGroup, Operator

# Each operator and its exact opposite (greater_than ↔ less_or_equal: the limit itself changes
# side). between and contains_any have no single opposite: _opposite_of_item handles them.
OPPOSITE_OPERATORS: dict[Operator, Operator] = {
    "greater_than": "less_or_equal",
    "less_or_equal": "greater_than",
    "greater_or_equal": "less_than",
    "less_than": "greater_or_equal",
    "equals": "not_equals",
    "not_equals": "equals",
    "in": "not_in",
    "not_in": "in",
    "contains": "not_contains",
    "not_contains": "contains",
    "is_missing": "is_present",
    "is_present": "is_missing",
}


def opposite_of(conditions: ConditionGroup) -> ConditionGroup:
    """The conditions that are true exactly when `conditions` are false."""
    join = "any" if conditions.match == "all" else "all"  # AND ↔ OR
    items = []
    for item in map(_opposite_of_item, conditions.items):
        # A OR (B OR C) is A OR B OR C: easier to read on the review page
        same_join = isinstance(item, ConditionGroup) and item.match == join
        items += item.items if same_join else [item]
    return ConditionGroup(match=join, items=items)


def _opposite_of_item(item: Condition | ConditionGroup) -> Condition | ConditionGroup:
    if isinstance(item, ConditionGroup):
        return opposite_of(item)
    if item.operator == "between" and _is_low_high_pair(item.value):  # below OR above
        low, high = item.value
        return ConditionGroup(
            match="any",
            items=[
                Condition(parameter=item.parameter, operator="less_than", value=low),
                Condition(parameter=item.parameter, operator="greater_than", value=high),
            ],
        )
    if item.operator == "contains_any" and isinstance(item.value, list):  # contains none
        return ConditionGroup(
            match="all",
            items=[
                Condition(parameter=item.parameter, operator="not_contains", value=value)
                for value in item.value
            ],
        )
    if item.operator not in OPPOSITE_OPERATORS:
        # A badly shaped between / contains_any: kept as it is, and validation reports it (a
        # rule that fails validation can't be approved)
        return item
    return Condition(
        parameter=item.parameter, operator=OPPOSITE_OPERATORS[item.operator], value=item.value
    )


def _is_low_high_pair(value) -> bool:
    return isinstance(value, list) and len(value) == 2
