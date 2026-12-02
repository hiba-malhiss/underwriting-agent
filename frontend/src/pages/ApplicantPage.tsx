import { toast } from "sonner";
import { type ApplicantDocument, useCheckApplicant } from "@/api/applicants";
import { useDeleteDocument, useDocumentsQuery, useUploadDocument } from "@/api/documents";
import { useCurrentRulebook } from "@/api/rules";
import { CheckResults } from "@/components/applicants/CheckResults/CheckResults";
import { DocumentTypes } from "@/components/applicants/DocumentTypes/DocumentTypes";
import { DocumentList } from "@/components/documents/DocumentList/DocumentList";
import { DocumentUpload } from "@/components/documents/DocumentUpload/DocumentUpload";
import { documentTypes } from "@/components/rules/ruleText";
import { APPLICANT_FILE_TYPES, APPLICANT_ID } from "@/config";

export function ApplicantPage() {
  const documents = useDocumentsQuery("applicant", APPLICANT_ID);
  const upload = useUploadDocument("applicant", APPLICANT_ID);
  const remove = useDeleteDocument("applicant", APPLICANT_ID);
  const current = useCurrentRulebook();
  const check = useCheckApplicant(APPLICANT_ID);

  const checkApplicant = async (checked: ApplicantDocument[]) => {
    try {
      const result = await check.mutateAsync(checked);
      toast.success(`Checked against rulebook version ${result.rulebook_version}`);
    } catch (e) {
      toast.error((e as Error).message);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Applicant</h1>
        <p className="font-mono text-sm text-muted-foreground">{APPLICANT_ID}</p>
      </div>
      <DocumentUpload
        title="Upload documents"
        description="Signed insurance form, medical reports, Emirates ID."
        fileTypes={APPLICANT_FILE_TYPES}
        uploading={upload.isPending}
        onUpload={upload.mutateAsync}
      />
      <DocumentList
        documents={documents.data ?? []}
        loading={documents.isPending}
        error={documents.error?.message ?? null}
        deleting={remove.isPending ? remove.variables : null}
        onDelete={remove.mutateAsync}
      />
      {(documents.data ?? []).length > 0 &&
        (current.data ? (
          <DocumentTypes
            documents={documents.data ?? []}
            documentTypes={documentTypes(current.data.parameters)}
            checking={check.isPending}
            onCheck={checkApplicant}
          />
        ) : (
          <p className="text-sm text-muted-foreground">
            There are no approved rules yet: save rules from the guidelines first.
          </p>
        ))}
      {check.data && (
        <CheckResults
          result={check.data}
          parameters={current.data?.parameters ?? []}
          filenames={new Map((documents.data ?? []).map((d) => [d.name, d.filename]))}
        />
      )}
    </div>
  );
}
