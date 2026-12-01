import { useMemo, useState } from "react";
import { SaveIcon } from "lucide-react";
import type {
  Parameter,
  Proposal,
  Rule,
  RuleReview,
  SuggestedRule,
} from "@/api/rules";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { JsonView } from "../JsonView/JsonView";
import { ParameterTable } from "../ParameterTable/ParameterTable";
import { RuleItem } from "../RuleItem/RuleItem";
import { usedParameters } from "../ruleText";

interface Props {
  proposal: Proposal;
  currentParameters: Parameter[]; // to describe rules that use existing parameters
  saving: boolean;
  // the approved rules, the parameters they use, and the decision on every suggested rule
  onSave: (
    rules: Rule[],
    parameters: Parameter[],
    reviews: RuleReview[],
  ) => Promise<unknown>;
  onCancel: () => void;
}

// The LLM's suggestions: a human approves or rejects each rule, then saves
export function ProposalReview({
  proposal,
  currentParameters,
  saving,
  onSave,
  onCancel,
}: Props) {
  // Rules nothing was found against start approved; the others start rejected
  const [approved, setApproved] = useState<Set<string>>(
    () =>
      new Set(
        proposal.rules.filter(looksRight).map((suggested) => suggested.rule.name),
      ),
  );

  const toggle = (name: string) =>
    setApproved((current) => {
      const next = new Set(current);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });

  const parameters = useMemo(
    () =>
      new Map(
        [
          ...currentParameters,
          ...proposal.parameters.map((p) => p.parameter),
        ].map((p) => [p.name, p]),
      ),
    [currentParameters, proposal.parameters],
  );
  const approvedRules = proposal.rules
    .filter((r) => approved.has(r.rule.name))
    .map((r) => r.rule);
  // Suggested parameters are saved only if an approved rule uses them
  const neededParameters = useMemo(() => {
    const used = new Set<string>();
    approvedRules.forEach((rule) => usedParameters(rule.conditions, used));
    return proposal.parameters
      .map((p) => p.parameter)
      .filter((p) => used.has(p.name));
  }, [approvedRules, proposal.parameters]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Suggested rules · {proposal.document}</CardTitle>
        <CardDescription>
          The AI suggests, you decide. Check each rule against its quote, then
          save. Rules with problems, or that the judge finds incorrect, start
          unticked.
          {proposal.based_on_version !== null &&
            ` Saving adds them to version ${proposal.based_on_version} (nothing is removed).`}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Tabs defaultValue="rules">
          <TabsList>
            <TabsTrigger value="rules">Rules ({proposal.rules.length})</TabsTrigger>
            <TabsTrigger value="parameters">
              Parameters ({neededParameters.length})
            </TabsTrigger>
            <TabsTrigger value="code">Code</TabsTrigger>
          </TabsList>
          <TabsContent value="rules" className="space-y-4 pt-2">
            {proposal.rules.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No new rules found in this document.
              </p>
            ) : (
              <ul className="space-y-3">
                {proposal.rules.map(({ rule, problems, judge_verdict }) => (
                  <RuleItem
                    key={rule.name}
                    rule={rule}
                    parameters={parameters}
                    problems={problems}
                    judgeVerdict={judge_verdict}
                    before={
                      <input
                        type="checkbox"
                        className="mt-1 size-4 accent-primary"
                        aria-label={`Approve ${rule.description}`}
                        checked={approved.has(rule.name)}
                        onChange={() => toggle(rule.name)}
                      />
                    }
                  />
                ))}
              </ul>
            )}

            {proposal.not_handled.length > 0 && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                <p className="font-medium">
                  The guidelines require these, but no rule was written for them
                  ({proposal.not_handled.length})
                </p>
                <ul className="mt-1 list-disc pl-5">
                  {proposal.not_handled.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            )}

            {proposal.requirement_without_rules.length > 0 && (
              <details className="text-sm text-muted-foreground">
                <summary className="cursor-pointer">
                  Accepted, no rule needed ({proposal.requirement_without_rules.length})
                </summary>
                <ul className="mt-1 list-disc pl-5">
                  {proposal.requirement_without_rules.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </details>
            )}

            {proposal.judge_notes.length > 0 && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                <p className="font-medium">
                  The judge doubts these "no rule" reasons ({proposal.judge_notes.length})
                </p>
                <ul className="mt-1 list-disc pl-5">
                  {proposal.judge_notes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              </div>
            )}

            {proposal.already_exist.length > 0 && (
              <details className="text-sm text-muted-foreground">
                <summary className="cursor-pointer">
                  Already in the rules ({proposal.already_exist.length})
                </summary>
                <ul className="mt-1 list-disc pl-5">
                  {proposal.already_exist.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </details>
            )}
          </TabsContent>
          <TabsContent value="parameters" className="space-y-2 pt-2">
            <p className="text-sm text-muted-foreground">
              The new parameters saved with the approved rules (they follow the
              ticked rules).
            </p>
            {neededParameters.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                No new parameters: the approved rules only use existing ones.
              </p>
            ) : (
              <ParameterTable parameters={neededParameters} />
            )}
          </TabsContent>
          <TabsContent value="code" className="space-y-2 pt-2">
            <p className="text-sm text-muted-foreground">
              What the Save button sends: the approved rules and the parameters
              they use.
            </p>
            <JsonView
              value={{ parameters: neededParameters, rules: approvedRules }}
            />
          </TabsContent>
        </Tabs>

        <div className="flex gap-2">
          <Button
            disabled={saving || approvedRules.length === 0}
            onClick={() =>
              void onSave(approvedRules, neededParameters, reviewsOf(proposal, approved))
            }
          >
            <SaveIcon />
            {saving
              ? "Saving…"
              : `Save ${approvedRules.length} rules as a new version`}
          </Button>
          <Button variant="outline" disabled={saving} onClick={onCancel}>
            Discard
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function looksRight({ problems, judge_verdict }: SuggestedRule) {
  return problems.length === 0 && judge_verdict?.verdict !== "incorrect";
}

// Saved with the version, to learn how often the judge agrees with the reviewers
function reviewsOf(proposal: Proposal, approved: Set<string>): RuleReview[] {
  return proposal.rules.map(({ rule, judge_verdict }) => ({
    rule,
    judge_verdict: judge_verdict?.verdict ?? null,
    judge_reasoning: judge_verdict?.reasoning ?? null,
    approved: approved.has(rule.name),
  }));
}
