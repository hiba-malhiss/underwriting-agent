import type { ReactNode } from "react";
import type { CheckResult, RuleResult, RuleStatus } from "@/api/applicants";
import type { Parameter } from "@/api/rules";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { RuleItem } from "@/components/rules/RuleItem/RuleItem";
import { readableCode } from "@/components/rules/ruleText";

interface Props {
  result: CheckResult;
  parameters: Parameter[]; // the rulebook's, to describe the rules and values
  filenames: Map<string, string>; // stored name → the name the user uploaded
}

// The order the statuses are shown in: what needs attention first
const STATUSES: RuleStatus[] = ["not_passed", "missing_data", "needs_judgment", "passed"];

const STATUS_LABELS: Record<RuleStatus, string> = {
  not_passed: "Not passed",
  missing_data: "Missing data",
  needs_judgment: "Underwriter decides",
  passed: "Passed",
};

const STATUS_STYLES: Record<RuleStatus, string> = {
  not_passed: "border-red-300 bg-red-50 text-red-800",
  missing_data: "border-amber-300 bg-amber-50 text-amber-800",
  needs_judgment: "border-sky-300 bg-sky-50 text-sky-800",
  passed: "border-emerald-300 bg-emerald-50 text-emerald-800",
};

// The result of checking the applicant: each rule's status with its explanation, the missing
// documents, and the values found in the documents (with their quotes)
export function CheckResults({ result, parameters, filenames }: Props) {
  const parameterLookup = new Map(parameters.map((p) => [p.name, p]));
  const byStatus = (status: RuleStatus) => result.results.filter((r) => r.status === status);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Result</CardTitle>
        <CardDescription>
          Checked with rulebook version {result.rulebook_version}. This is a recommendation: an
          underwriter decides.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap gap-2">
          {STATUSES.map((status) => (
            <StatusBadge key={status} status={status}>
              {STATUS_LABELS[status]}: {byStatus(status).length}
            </StatusBadge>
          ))}
        </div>

        {result.missing_documents.length > 0 && (
          <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
            <span className="font-medium">Missing documents:</span>{" "}
            {result.missing_documents.map(readableCode).join(", ")}
          </div>
        )}

        <Tabs defaultValue="rules">
          <TabsList>
            <TabsTrigger value="rules">Rules ({result.results.length})</TabsTrigger>
            <TabsTrigger value="values">Values ({result.values.length})</TabsTrigger>
          </TabsList>
          <TabsContent value="rules" className="space-y-5 pt-2">
            {STATUSES.map((status) =>
              byStatus(status).length === 0 ? null : (
                <section key={status} className="space-y-2">
                  <h3 className="text-sm font-medium">
                    {STATUS_LABELS[status]} ({byStatus(status).length})
                  </h3>
                  <ul className="space-y-3">
                    {byStatus(status).map((ruleResult) => (
                      <RuleItem
                        key={ruleResult.rule.name}
                        rule={ruleResult.rule}
                        parameters={parameterLookup}
                      >
                        <RuleOutcome ruleResult={ruleResult} />
                      </RuleItem>
                    ))}
                  </ul>
                </section>
              ),
            )}
          </TabsContent>
          <TabsContent value="values" className="space-y-3 pt-2">
            <DocumentValues documentValues={result.document_values} />
            <ValuesTable result={result} filenames={filenames} />
          </TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  );
}

function StatusBadge({ status, children }: { status: RuleStatus; children: ReactNode }) {
  return (
    <Badge variant="outline" className={STATUS_STYLES[status]}>
      {children}
    </Badge>
  );
}

// Under each rule: its status and why (e.g. "age is 62 (between 60, 64)")
function RuleOutcome({ ruleResult }: { ruleResult: RuleResult }) {
  return (
    <div className="flex flex-wrap items-center gap-2 border-t pt-3 text-sm">
      <StatusBadge status={ruleResult.status}>{STATUS_LABELS[ruleResult.status]}</StatusBadge>
      <span className="text-muted-foreground">{ruleResult.explanation}</span>
    </div>
  );
}

// The documents the applicant gave, from the types ticked for each file
function DocumentValues({ documentValues }: { documentValues: Record<string, string[]> }) {
  return (
    <>
      {Object.entries(documentValues).map(([parameter, types]) => (
        <p key={parameter} className="text-sm">
          <code className="font-medium">{parameter}</code>
          <span className="text-muted-foreground"> (from the types you ticked): </span>
          {types.length ? types.map(readableCode).join(", ") : "none"}
        </p>
      ))}
    </>
  );
}

// Each value found in the documents, with its quote and page; a value that can't be used (a
// conflict, a quote not found…) is shown as "not used", with why
function ValuesTable({ result, filenames }: Omit<Props, "parameters">) {
  if (result.values.length === 0) {
    return <p className="text-sm text-muted-foreground">No values were found in the documents.</p>;
  }
  return (
    <div className="rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Parameter</TableHead>
            <TableHead>Value</TableHead>
            <TableHead>Where it was found</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {result.values.map((value) => (
            <TableRow key={value.parameter}>
              <TableCell className="align-top">
                <code className="font-medium">{value.parameter}</code>
              </TableCell>
              <TableCell className="align-top">
                {value.value === null ? (
                  <span className="text-amber-700">not used</span>
                ) : (
                  showValue(value.value)
                )}
              </TableCell>
              <TableCell className="space-y-1 align-top whitespace-normal">
                {value.sources.map((source, index) => (
                  <p key={index} className="text-xs text-muted-foreground">
                    <span className="font-medium text-foreground">
                      {filenames.get(source.document) ?? source.document}
                    </span>
                    {source.page ? `, page ${source.page}` : ""}: “{source.quote}”
                  </p>
                ))}
                {value.problems.map((problem) => (
                  <p key={problem} className="text-xs text-amber-700">
                    {problem}
                  </p>
                ))}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function showValue(value: unknown): string {
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (Array.isArray(value)) return value.map(String).join(", ") || "none";
  return String(value);
}
