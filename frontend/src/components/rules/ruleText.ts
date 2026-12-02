import type { Condition, ConditionGroup, Outcome, Parameter, Scalar, Source } from "@/api/rules";

export const OUTCOME_LABELS: Record<Outcome, string> = {
  decline: "Decline",
  refer: "Refer to underwriter",
  require_document: "Ask for a document",
};

export const KIND_LABELS: Record<Parameter["kind"], string> = {
  application: "Application form",
  medical: "Medical",
  document: "Documents",
};

export const VALUE_TYPE_LABELS: Record<Parameter["value_type"], string> = {
  number: "Number",
  boolean: "Yes / no",
  enum: "One of",
  list: "List of",
  text: "Text",
  date: "Date",
};

export type ParameterLookup = Map<string, Parameter>;

// The document types a file can have: the allowed values of the document parameters
// (mirrors backend applicants/domain/values.py → get_document_types)
export function documentTypes(parameters: Parameter[]): string[] {
  const types = parameters
    .filter((parameter) => parameter.kind === "document")
    .flatMap((parameter) => parameter.allowed_values ?? []);
  return [...new Set(types)];
}

// A code like "medical_report" as words: "Medical report"
export function readableCode(code: string): string {
  const words = code.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function isCondition(node: Condition | ConditionGroup): node is Condition {
  return "parameter" in node;
}

// "type_2_diabetes" → "type 2 diabetes"
export function humanize(value: Scalar): string {
  if (typeof value === "boolean") return value ? "yes" : "no";
  return String(value).replaceAll("_", " ");
}

// The operator field of a condition row: [Age] [is at least] [65]
export const OPERATOR_LABELS: Record<Condition["operator"], string> = {
  greater_than: "is more than",
  greater_or_equal: "is at least",
  less_than: "is less than",
  less_or_equal: "is at most",
  equals: "is",
  not_equals: "is not",
  in: "is one of",
  not_in: "is none of",
  contains: "includes",
  not_contains: "doesn't include",
  contains_any: "includes any of",
  between: "is between",
  is_missing: "is missing",
  is_present: "is provided",
};

// A condition's value as separate values (a list shows each one; none for is_missing / is_present)
export function conditionValues(condition: Condition): Scalar[] {
  const value = condition.value;
  if (value === null || value === undefined) return [];
  return Array.isArray(value) ? value : [value];
}

export function pagesText(source: Source): string {
  if (!source.page) return "page not found";
  return source.last_page ? `pages ${source.page}–${source.last_page}` : `page ${source.page}`;
}

// Every parameter a rule's conditions use
export function usedParameters(node: Condition | ConditionGroup | null | undefined, into = new Set<string>()) {
  if (!node) return into;
  if (isCondition(node)) return into.add(node.parameter);
  node.items.forEach((item) => usedParameters(item, into));
  return into;
}
