import { useState } from "react";
import { ShieldCheckIcon } from "lucide-react";
import type { ApplicantDocument } from "@/api/applicants";
import type { StoredDocument } from "@/api/types";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { readableCode } from "@/components/rules/ruleText";

interface Props {
  documents: StoredDocument[];
  documentTypes: string[]; // from the current rulebook
  checking: boolean;
  onCheck: (documents: ApplicantDocument[]) => Promise<unknown>;
}

// For each file, the document types it contains (a file can hold several documents, e.g. the
// medical report and the ECG in one PDF), then check the applicant against the rules
export function DocumentTypes({ documents, documentTypes, checking, onCheck }: Props) {
  const [typesByFile, setTypesByFile] = useState<Record<string, string[]>>({});

  const toggle = (name: string, type: string) =>
    setTypesByFile((current) => {
      const types = current[name] ?? [];
      const next = types.includes(type) ? types.filter((t) => t !== type) : [...types, type];
      return { ...current, [name]: next };
    });

  const check = () =>
    onCheck(documents.map((document) => ({ name: document.name, types: typesByFile[document.name] ?? [] })));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Check the applicant</CardTitle>
        <CardDescription>
          Tick the documents each file contains (one file can contain several), then check the
          applicant against the current rules.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {documentTypes.length === 0 && (
          <p className="text-sm text-muted-foreground">
            The current rules don't list any document types yet.
          </p>
        )}
        <ul className="space-y-3">
          {documents.map((document) => (
            <li key={document.name} className="rounded-lg border p-3">
              <p className="text-sm font-medium">{document.filename}</p>
              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-2">
                {documentTypes.map((type) => (
                  <label key={type} className="flex items-center gap-1.5 text-sm">
                    <input
                      type="checkbox"
                      className="size-4 accent-primary"
                      checked={(typesByFile[document.name] ?? []).includes(type)}
                      onChange={() => toggle(document.name, type)}
                    />
                    {readableCode(type)}
                  </label>
                ))}
              </div>
            </li>
          ))}
        </ul>
        <Button disabled={checking || documents.length === 0} onClick={() => void check()}>
          <ShieldCheckIcon />
          {checking ? "Checking… (10–30 s per document)" : "Check applicant"}
        </Button>
      </CardContent>
    </Card>
  );
}
