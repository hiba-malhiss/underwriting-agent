import type { ReactNode } from "react";
import { AlertTriangleIcon, CheckIcon, GavelIcon } from "lucide-react";
import type { JudgeVerdict, Rule } from "@/api/rules";
import { Badge } from "@/components/ui/badge";
import { ConditionTree } from "../ConditionTree/ConditionTree";
import { OUTCOME_LABELS, type ParameterLookup } from "../ruleText";
import { SourceQuote } from "../SourceQuote/SourceQuote";

interface Props {
  rule: Rule;
  parameters: ParameterLookup;
  problems?: string[]; // found by code
  judgeVerdict?: JudgeVerdict | null; // the judge's verdict, on suggested rules
  before?: ReactNode; // e.g. the approve checkbox
  children?: ReactNode; // shown under the rule, e.g. an applicant's result for it
}

// One rule, like a rule engine shows it: IF [conditions] THEN [outcome], with the guideline
// sentence it comes from (click it to see it in the document)
export function RuleItem({
  rule,
  parameters,
  problems = [],
  judgeVerdict,
  before,
  children,
}: Props) {
  return (
    <li className="space-y-3 rounded-lg border bg-card p-4">
      <div className="flex items-start gap-3">
        {before}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">{rule.description}</span>
            {rule.rule_type === "judgment" && <Badge variant="outline">Underwriter decides</Badge>}
          </div>
          <code className="text-xs text-muted-foreground">{rule.name}</code>
        </div>
      </div>

      <dl className="grid grid-cols-[4.5rem_1fr] items-start gap-x-3 gap-y-3 text-sm">
        <Keyword>IF</Keyword>
        <dd className="min-w-0">
          {rule.conditions ? (
            <ConditionTree node={rule.conditions} parameters={parameters} />
          ) : (
            <span className="text-destructive">no conditions (applies to everyone)</span>
          )}
        </dd>

        <Keyword>THEN</Keyword>
        <dd>
          <Badge variant={rule.outcome === "decline" ? "destructive" : "secondary"}>
            {OUTCOME_LABELS[rule.outcome]}
          </Badge>
        </dd>

        <Keyword>SOURCE</Keyword>
        <dd className="min-w-0">
          <SourceQuote source={rule.source} />
        </dd>
      </dl>

      {problems.map((problem) => (
        <p key={problem} className="flex items-center gap-1 text-xs text-destructive">
          <AlertTriangleIcon className="size-3.5 shrink-0" /> {problem}
        </p>
      ))}

      {judgeVerdict && <JudgeVerdictNote judgeVerdict={judgeVerdict} />}

      {children}
    </li>
  );
}

// Incorrect and uncertain stand out; correct stays quiet (its reasoning on hover)
function JudgeVerdictNote({ judgeVerdict }: { judgeVerdict: JudgeVerdict }) {
  if (judgeVerdict.verdict === "correct") {
    return (
      <p
        className="flex items-center gap-1 text-xs text-muted-foreground"
        title={judgeVerdict.reasoning}
      >
        <CheckIcon className="size-3.5 shrink-0" /> The judge finds it correct
      </p>
    );
  }
  const isIncorrect = judgeVerdict.verdict === "incorrect";
  return (
    <p
      className={`flex items-start gap-1 text-xs ${isIncorrect ? "text-destructive" : "text-amber-700"}`}
    >
      <GavelIcon className="mt-0.5 size-3.5 shrink-0" />
      <span>
        <span className="font-medium">
          Judge: {isIncorrect ? "incorrect" : "not sure"}.
        </span>{" "}
        {judgeVerdict.reasoning}
      </span>
    </p>
  );
}

function Keyword({ children }: { children: ReactNode }) {
  return (
    <dt className="pt-1.5 text-[11px] font-semibold tracking-wider text-muted-foreground">
      {children}
    </dt>
  );
}
