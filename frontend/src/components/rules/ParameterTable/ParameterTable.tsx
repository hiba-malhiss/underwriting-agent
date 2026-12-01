import type { Parameter } from "@/api/rules";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { KIND_LABELS, VALUE_TYPE_LABELS } from "../ruleText";

// Parameters as a table: the name used in the rules (and what the fact is), where its value
// comes from, its type, and the values it can take
export function ParameterTable({ parameters }: { parameters: Parameter[] }) {
  return (
    <div className="rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Parameter</TableHead>
            <TableHead>Source</TableHead>
            <TableHead>Type</TableHead>
            <TableHead>Allowed values</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {parameters.map((parameter) => (
            <TableRow key={parameter.name}>
              <TableCell className="align-top">
                <code className="font-medium">{parameter.name}</code>
                <p className="text-xs text-muted-foreground">{parameter.description}</p>
              </TableCell>
              <TableCell className="align-top">{KIND_LABELS[parameter.kind]}</TableCell>
              <TableCell className="align-top">
                {VALUE_TYPE_LABELS[parameter.value_type]}
                {parameter.unit && (
                  <span className="text-muted-foreground"> · {parameter.unit}</span>
                )}
              </TableCell>
              <TableCell className="align-top whitespace-normal">
                {parameter.allowed_values?.length ? (
                  <div className="flex flex-wrap gap-1">
                    {parameter.allowed_values.map((value) => (
                      <Badge key={value} variant="outline" className="font-mono text-[11px]">
                        {value}
                      </Badge>
                    ))}
                  </div>
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
