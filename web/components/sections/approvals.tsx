"use client";
import { CheckCheck } from "lucide-react";
import { useState } from "react";
import { t, u } from "@/lib/i18n";
import { useWs } from "@/components/workspace";
import { Card, Empty, Skeleton, Tabs } from "@/components/ui";
import { ErrorNote, PageTitle, useLoad } from "./common";
import { ExportButton } from "./export";
import { ProposalCard } from "./exceptions";

export default function Approvals() {
  const { ws, lang, user, pack } = useWs();
  const [tab, setTab] = useState("pending");
  const q = useLoad<any[]>(`/api/workspaces/${ws.id}/approvals?status=${tab === "pending" ? "pending" : "written,rejected,failed,superseded"}`, [tab]);
  const ar = lang === "ar";
  const mine = (q.data || []).filter((p) => (pack.approval_levels[p.approval_level] || []).includes(user.role));
  return (
    <div>
      <PageTitle title={u("pending", lang)} sub={ar ? "كل كتابة تمر من هنا. لا يمكنك الموافقة على ما رفعته بنفسك." :
        "One queue for every agent. Nothing is written until a person approves, and nobody approves an item they raised."}
        right={<><ExportButton kind="approvals" /><Tabs value={tab} onChange={setTab} tabs={[{ id: "pending", label: ar ? "بانتظار" : "Waiting" }, { id: "done", label: ar ? "تم القرار" : "Decided" }]} /></>} />
      <ErrorNote err={q.err} />
      {tab === "pending" && q.data && q.data.length > 0 && (
        <p className="mb-4 text-[13px] text-muted">{ar ? `أنت ${user.name}. يمكنك الموافقة على ${mine.length} من ${q.data.length}.` : `You are acting as ${user.name} (${user.role}). You can approve ${mine.length} of ${q.data.length}; switch user in the sidebar for the rest.`}</p>
      )}
      {!q.data ? <Skeleton className="h-40" /> : !q.data.length ? <Card><Empty icon={<CheckCheck className="size-5" />} title={ar ? "لا شيء بانتظارك" : "Nothing waiting"} /></Card>
        : <div className="space-y-3">{q.data.map((p) => <ProposalCard key={p.id} p={p} onDone={q.reload} />)}</div>}
    </div>
  );
}
