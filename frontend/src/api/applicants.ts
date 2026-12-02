import { useMutation } from "@tanstack/react-query";
import { http } from "./http";
import type { Rule } from "./rules";

// ---- Shapes: mirror backend applicants/schemas.py ----

// A file to check, with the document types the user gave it (several for a combined file)
export interface ApplicantDocument {
  name: string; // StoredDocument.name
  types: string[];
}

export interface ValueSource {
  document: string;
  page: number | null; // null when the quote wasn't found
  quote: string;
}

// One parameter's value from all documents; null when it can't be used (problems, a conflict)
export interface ApplicantValue {
  parameter: string;
  value: unknown;
  sources: ValueSource[];
  problems: string[];
}

export type RuleStatus = "passed" | "not_passed" | "missing_data" | "needs_judgment";

export interface RuleResult {
  rule: Rule;
  status: RuleStatus;
  explanation: string;
  missing_parameters: string[];
}

export interface CheckResult {
  rulebook_version: number;
  document_values: Record<string, string[]>; // the document parameters, from the types given
  values: ApplicantValue[];
  results: RuleResult[];
  missing_documents: string[];
}

// ---- HTTP ----

// Slow (10–30 s per document): each one is read and its values found by the LLM. Nothing saved.
export async function checkApplicant(applicantId: string, documents: ApplicantDocument[]) {
  const response = await http.post<CheckResult>(`/applicants/${applicantId}/check`, {
    documents,
  });
  return response.data;
}

// ---- TanStack Query ----

// A check changes nothing on the server, so there's nothing to invalidate
export function useCheckApplicant(applicantId: string) {
  return useMutation({
    mutationFn: (documents: ApplicantDocument[]) => checkApplicant(applicantId, documents),
  });
}
