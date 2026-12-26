"use client";
import { useWs } from "@/components/workspace";
import { Badge, Card, Skeleton, Table } from "@/components/ui";
import { PageTitle, useLoad } from "./common";
import { AuditCheck } from "./auditcheck";
import { ExportButton } from "./export";

export default function Audit() {
  const { ws, lang } = useWs();
  const q = useLoad<any[]>(`/api/workspaces/${ws.id}/audit?limit=300`);
  const ar = lang === "ar";
  return (
    <div>
      <PageTitle title={ar ? "سجل التدقيق" : "Audit log"} sub={ar ? "سجل لا يُعدّل لكل قرار وأداة" : "Append-only: every state change, tool call, approval and pack switch, with the pack version."} right={<ExportButton kind="audit" />} />
      <AuditCheck />
      <Card>{!q.data ? <Skeleton className="m-5 h-40" /> : <Table dense head={["#", ar ? "الوقت" : "Time", ar ? "من" : "Actor", ar ? "النوع" : "Kind", ar ? "العنصر" : "Entity", ar ? "الحالة" : "State"]}
        rows={q.data.map((r) => [<span key="s" className="num text-muted">{r.seq}</span>, <span key="t" className="num text-[12px]">{r.ts?.replace("T", " ").replace("Z", "")}</span>,
          <span key="a" className="mono text-[12px]">{String(r.actor).split(":").slice(-1)[0]}</span>, <Badge key="k" tone={r.kind === "tool_call" ? "accent" : r.kind === "proposal_blocked" || r.kind === "tool_denied" ? "danger" : "neutral"}>{r.kind}</Badge>,
          <span key="e" className="mono text-[12px]">{r.entity} {String(r.entity_id).slice(-18)}</span>, r.to_state ? `${r.from_state ?? "∅"} → ${r.to_state}` : ""])} />}</Card>
    </div>
  );
}
