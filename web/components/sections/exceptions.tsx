"use client";
import { AlertTriangle, CheckCircle2, Eye, ShieldCheck } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { ExportButton } from "./export";
import { SetNotes } from "./setnotes";
import { api } from "@/lib/api";
import { aed, joinNames, t, u } from "@/lib/i18n";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Drawer, Empty, Input, Skeleton, Table, Tabs, Textarea, cx, useToast } from "@/components/ui";
import { ErrorNote, PageTitle, useLoad } from "./common";
import { DocDrawer } from "./inbox";

const STATE_TONE: Record<string, any> = { matched: "success", exception: "danger", fix_proposed: "warning", written: "success", rejected: "neutral", linked: "accent", approved: "success" };

export default function Exceptions() {
  const { ws, pack, lang } = useWs();
  const [tab, setTab] = useState("open");
  const filter = { open: "exception,fix_proposed", done: "written,rejected,approved", matched: "matched", waiting: "linked" }[tab]!;
  const sets = useLoad<any[]>(`/api/workspaces/${ws.id}/sets?state=${filter}`, [tab]);
  const params = useSearchParams();
  const [open, setOpen] = useState<string | null>(params.get("open"));
  const owners = useLoad<Record<string, { owner_name: string | null; due_date: string | null; notes: number }>>(`/api/workspaces/${ws.id}/owners`, [open]);
  const ar = lang === "ar";
  const label = (id: string) => t(pack.checks.find((c) => c.id === id)?.label, lang, id);
  const list = sets.data || [];
  return (
    <div>
      <PageTitle title={u("exceptions", lang)} sub={ar ? `حيث لا تتطابق ${joinNames(pack.set_documents.map((d) => t(d.name, "ar")), "ar")}. تُظهر كل بطاقة الفرق والإصلاح المقترح.`
          : `Where the ${joinNames(pack.set_documents.map((d) => t(d.name, "en").toLowerCase()), "en")} disagree. Each card shows what differs and the proposed fix.`}
        right={<><ExportButton kind="exceptions" /><Tabs value={tab} onChange={setTab} tabs={[{ id: "open", label: ar ? "مفتوحة" : "Open" }, { id: "done", label: ar ? "منتهية" : "Resolved" },
          { id: "matched", label: u("matched", lang) }, { id: "waiting", label: ar ? "ناقصة" : "Waiting for documents" }]} /></>} />
      <ErrorNote err={sets.err} />
      <Card>
        {!sets.data ? <div className="space-y-2 p-5"><Skeleton className="h-10" /><Skeleton className="h-10" /></div>
          : !list.length ? <Empty icon={<CheckCircle2 className="size-5" />} title={tab === "open" ? (ar ? "لا استثناءات" : "No open exceptions") : u("nothing", lang)} sub={tab === "open" ? (ar ? "ارفع المستندات واضغط طابق الآن" : "Upload documents and press Match now.") : undefined} />
          : <Table onRow={(i) => setOpen(list[i].id)} rowKey={(i) => list[i].id}
              head={[ar ? "الطلب" : "Order", t(pack.labels.customer, lang, "Customer"), ar ? "ما الخطأ" : "What is wrong", ar ? "المسؤول" : "Owner", ar ? "الحالة" : "State"]}
              rows={list.map((s) => [
                <span key="k" className="mono text-[12px]">{s.link_key}</span>,
                <span key="c">{s.customer ? (ar ? s.customer.name_ar : s.customer.name_en) : "–"}</span>,
                <span key="f" className="flex flex-wrap gap-1">
                  {[...new Set(s.failed.map((f: any) => f.check_id))].map((id: any) => <Badge key={id} tone={s.failed.find((f: any) => f.check_id === id)?.severity === "warn" ? "warning" : "danger"}>{label(id)}</Badge>)}
                  {s.needs_review?.length > 0 && <Badge tone="warning"><Eye className="size-3" />{u("needsReview", lang)}</Badge>}
                  {!s.failed.length && s.missing?.length > 0 && <Badge>{(ar ? "ينقص: " : "missing: ") + s.missing.join(", ")}</Badge>}
                </span>,
                <span key="o" className="text-[12px]">{owners.data?.[s.id]?.owner_name || <span className="text-muted">–</span>}
                  {owners.data?.[s.id]?.due_date && <span className="block text-muted">{ar ? "قبل " : "due "}{owners.data[s.id].due_date}</span>}
                  {(owners.data?.[s.id]?.notes || 0) > 0 && <span className="block text-muted">{owners.data![s.id].notes} {ar ? "ملاحظة" : owners.data![s.id].notes === 1 ? "note" : "notes"}</span>}</span>,
                <Badge key="s" tone={STATE_TONE[s.state]}>{s.state.replace("_", " ")}</Badge>,
              ])} />}
      </Card>
      {open && <SetDrawer id={open} onClose={() => { setOpen(null); sets.reload(); }} />}
    </div>
  );
}

function SetDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const { ws, pack, lang } = useWs();
  const s = useLoad<any>(`/api/workspaces/${ws.id}/sets/${id}`);
  const [doc, setDoc] = useState<string | null>(null);
  const ar = lang === "ar";
  const d = s.data;
  const failedKeys = new Set((d?.results || []).filter((r: any) => !r.passed).map((r: any) => r.line_key));
  return (
    <Drawer open onClose={onClose} wide title={d ? `${t(pack.labels.order_set, lang, "Order")} ${d.link_key}` : "…"}>
      {!d ? <Skeleton className="h-64" /> : (
        <div className="space-y-6">
          {d.needs_review?.length > 0 && <p className="rounded-md border border-warning/30 bg-warning-soft p-3 text-[13px] text-warning"><Eye className="me-1 inline size-4" />
            {ar ? "بعض الحقول لم تُقرأ بثقة؛ تحقق من القراءة قبل الموافقة." : "Some fields were not read with confidence (or a row looks missing). Check the reading before approving."}</p>}
          <section>
            <h3 className="mb-2 text-[13px] font-semibold text-muted">{ar ? "الفحوص التي فشلت" : "Failed checks"}</h3>
            <ul className="space-y-1.5">
              {d.results.filter((r: any) => !r.passed).map((r: any, i: number) => (
                <li key={i} className="flex items-start gap-2 text-[13px]"><AlertTriangle className={cx("mt-0.5 size-4 shrink-0", r.severity === "warn" ? "text-warning" : "text-danger")} />
                  <span><b className="font-medium">{t(pack.checks.find((c) => c.id === r.check_id)?.label, lang, r.check_id)}</b>{r.unknown && <Badge tone="warning" className="ms-2">{ar ? "تعذر التحقق" : "could not check"}</Badge>}<br /><span className="text-muted">{ar ? r.detail_ar : r.detail_en}</span></span></li>
              ))}
            </ul>
          </section>
          <section>
            <h3 className="mb-2 text-[13px] font-semibold text-muted">{ar ? "الأدلة جنبًا إلى جنب" : "Evidence side by side"}</h3>
            <div className="overflow-x-auto rounded-md border border-border">
              <table className="w-full text-[12px]">
                <thead><tr className="border-b border-border bg-surface-2 text-muted">
                  <th className="px-3 py-2 text-start font-medium">{t(pack.labels.product, lang, "Product")}</th>
                  {pack.evidence.map((col) => (
                    <th key={col.alias} className="px-3 py-2 text-start font-medium">{t(col.name, lang, col.alias)}
                      <div className="text-[11px] font-normal">{col.fields.map((f) => t(f.label, lang, f.name)).join(" · ")}</div></th>))}
                </tr></thead>
                <tbody>{d.groups.map((g: any) => {
                  return (
                    <tr key={g.key} className={cx("border-b border-border/60 last:border-0", failedKeys.has(g.key) && "bg-danger-soft/50")}>
                      <td className="px-3 py-2"><div className="font-medium">{g.name}</div><div className="mono text-[11px] text-muted">{g.key}{g.aligned_by !== "key" && ` · ${ar ? "مطابقة حسب" : "aligned by"} ${g.aligned_by}`}</div></td>
                      {pack.evidence.map((col) => {
                        const ls = g.lines[col.alias] || [];
                        return (
                          <td key={col.alias} className="num px-3 py-2">
                            {ls.map((l: any, i: number) => <div key={i}>{col.fields.map((f) => l[f.name] ?? "–").join(" · ")}</div>)}
                            {!ls.length && <span className="text-danger">{ar ? "غير موجود" : "not on this document"}</span>}
                          </td>);
                      })}
                    </tr>);
                })}</tbody>
              </table>
            </div>
          </section>
          <section>
            <h3 className="mb-2 text-[13px] font-semibold text-muted">{ar ? "الإصلاح المقترح" : "Proposed fix"}</h3>
            <div className="space-y-3">{d.proposals.length ? d.proposals.map((p: any) => <ProposalCard key={p.id} p={p} onDone={s.reload} />) : <p className="text-[13px] text-muted">{ar ? "لا اقتراح: يحتاج إلى شخص." : "No fix proposed: a person needs to look at this one."}</p>}</div>
          </section>
          <section>
            <h3 className="mb-2 text-[13px] font-semibold text-muted">{ar ? "المسؤول والملاحظات" : "Owner and notes"}</h3>
            <SetNotes setId={id} />
          </section>
          <section>
            <h3 className="mb-2 text-[13px] font-semibold text-muted">{ar ? "المستندات" : "Documents"}</h3>
            <div className="flex flex-wrap gap-2">{d.documents.map((x: any) => <Button key={x.id} size="sm" onClick={() => setDoc(x.id)}>{t(pack.documents[x.doc_type]?.name, lang, x.doc_type)} · {x.filename}</Button>)}</div>
          </section>
        </div>
      )}
      {doc && <DocDrawer id={doc} onClose={() => setDoc(null)} />}
    </Drawer>
  );
}

export function ProposalCard({ p, onDone }: { p: any; onDone: () => void }) {
  const { ws, pack, lang, user, touch } = useWs();
  const toast = useToast();
  const [mode, setMode] = useState<"" | "reject" | "edit">("");
  const [note, setNote] = useState("");
  const [amount, setAmount] = useState(p.amount || "");
  const [busy, setBusy] = useState(false);
  const ar = lang === "ar";
  const action = pack.actions.find((a) => a.id === p.action_id);
  const who = pack.approval_levels[p.approval_level] || [];
  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    try {
      const r = await api<any>(`/api/workspaces/${ws.id}/approvals/${p.id}`, { user: user.id, body: { decision, note: note || null, amount: mode === "edit" && amount !== p.amount ? amount : null } });
      toast(r.status === "written" ? (ar ? "تمت الموافقة والكتابة" : `Approved and written (${p.tool})`) : r.status === "rejected" ? (ar ? "تم الرفض" : "Rejected; the reason feeds the eval set") : r.error || r.status, r.status === "failed" ? "danger" : "success");
      onDone(); touch();
    } catch (e: any) { toast(e.message, "danger"); }
    setBusy(false);
  }
  const done = p.status !== "pending";
  return (
    <Card className={cx("rise p-4", done && "opacity-80")}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold">{t(action?.label, lang, p.action_id)}</span>
            {p.amount && <span className="num font-semibold text-navy">{aed(p.amount, lang)}</span>}
            <Badge tone={p.status === "written" ? "success" : p.status === "rejected" ? "neutral" : p.status === "pending" ? "warning" : "danger"}>{p.status}</Badge>
          </div>
          <p className="mt-1.5 text-[13px] text-text/90">{ar ? p.reason_ar : p.reason_en}</p>
          <p className="mt-1.5 text-[12px] text-muted"><ShieldCheck className="me-1 inline size-3.5" />{ar ? "يوافق عليه:" : "Approver:"} {who.join(" / ")} · {ar ? "الأداة" : "writes via"} <span className="mono">{p.tool}</span>
            {p.evidence_json?.guard_note && <> · <span className="text-warning">{p.evidence_json.guard_note}</span></>}
            {done && p.approver && <> · {ar ? "بواسطة" : "by"} {p.approver.split(":").pop()}</>}</p>
        </div>
        {!done && (
          <div className="flex shrink-0 gap-2">
            <Button size="sm" variant="primary" loading={busy && !mode} onClick={() => decide("approve")}>{u("approve", lang)}</Button>
            {p.amount && <Button size="sm" onClick={() => setMode(mode === "edit" ? "" : "edit")}>{u("edit", lang)}</Button>}
            <Button size="sm" variant="danger" onClick={() => setMode(mode === "reject" ? "" : "reject")}>{u("reject", lang)}</Button>
          </div>
        )}
      </div>
      {mode === "edit" && !done && (
        <div className="fade mt-3 flex items-center gap-2">
          <Input className="max-w-40" value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" aria-label="amount" />
          <span className="text-[12px] text-muted">{ar ? "يمكن تخفيض المبلغ فقط" : "You can lower the amount, never raise it."}</span>
          <Button size="sm" variant="primary" loading={busy} onClick={() => decide("approve")}>{u("approve", lang)}</Button>
        </div>
      )}
      {mode === "reject" && !done && (
        <div className="fade mt-3 space-y-2">
          <Textarea rows={2} placeholder={ar ? "سبب الرفض (مطلوب)" : "Why reject? (required, it becomes a test case)"} value={note} onChange={(e) => setNote(e.target.value)} />
          <Button size="sm" variant="danger" loading={busy} disabled={!note.trim()} onClick={() => decide("reject")}>{u("reject", lang)}</Button>
        </div>
      )}
    </Card>
  );
}
