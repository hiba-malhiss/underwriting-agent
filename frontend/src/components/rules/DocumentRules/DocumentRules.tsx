import { ListChecksIcon } from "lucide-react";
import type { RulebookVersion } from "@/api/rules";
import type { StoredDocument } from "@/api/types";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ParameterTable } from "../ParameterTable/ParameterTable";
import { RuleItem } from "../RuleItem/RuleItem";
import { usedParameters } from "../ruleText";

interface Props {
  document: StoredDocument;
  current: RulebookVersion | null | undefined;
}

// The saved rules that came from one guideline document, in a side panel. There is one
// rulebook: each rule records its document, so this is a filter. Parameters are shared by all
// documents; the panel shows the ones these rules use.
export function DocumentRules({ document, current }: Props) {
  const rules = (current?.rules ?? []).filter((rule) => rule.source.document === document.name);
  const parameters = new Map((current?.parameters ?? []).map((p) => [p.name, p]));
  const usedNames = new Set<string>();
  rules.forEach((rule) => usedParameters(rule.conditions, usedNames));
  const usedParameterList = [...parameters.values()].filter((p) => usedNames.has(p.name));

  return (
    <Sheet>
      <SheetTrigger
        render={<Button variant="outline" size="sm" disabled={rules.length === 0} />}
      >
        <ListChecksIcon />
        Saved rules ({rules.length})
      </SheetTrigger>
      <SheetContent side="right" className="w-full gap-0 sm:max-w-3xl">
        <SheetHeader className="border-b">
          <SheetTitle>{document.filename}</SheetTitle>
          <SheetDescription>
            The saved rules from this document
            {current ? ` (rulebook version ${current.version})` : ""}.
          </SheetDescription>
        </SheetHeader>
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <Tabs defaultValue="rules">
            <TabsList>
              <TabsTrigger value="rules">Rules ({rules.length})</TabsTrigger>
              <TabsTrigger value="parameters">
                Parameters ({usedParameterList.length})
              </TabsTrigger>
            </TabsList>
            <TabsContent value="rules" className="pt-2">
              <ul className="space-y-3">
                {rules.map((rule) => (
                  <RuleItem key={rule.name} rule={rule} parameters={parameters} />
                ))}
              </ul>
            </TabsContent>
            <TabsContent value="parameters" className="space-y-2 pt-2">
              <p className="text-sm text-muted-foreground">
                The parameters these rules use. Parameters are shared by all documents.
              </p>
              <ParameterTable parameters={usedParameterList} />
            </TabsContent>
          </Tabs>
        </div>
      </SheetContent>
    </Sheet>
  );
}
