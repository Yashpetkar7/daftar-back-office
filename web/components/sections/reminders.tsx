"use client";
// Payment reminders: customers with overdue invoices, and reminder drafts in English or Arabic. Daftar never sends a
// reminder: you copy the text, send it yourself, then mark it as sent so the list knows. Invoices under dispute are left
// out and shown apart. Amounts and days come from the invoices, computed in code.
import { Copy, Mail } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Empty, Input, Skeleton, Table, Tabs, Textarea, useToast } from "@/components/ui";
import { ErrorNote, PageTitle, useLoad } from "./common";

type Inv = { invoice_number: string; due_date: string; outstanding_aed: string; days_overdue: number };
type Cust = { customer_id: string; name_en: string; name_ar: string; invoices: Inv[]; disputed: Inv[]; total_aed: string; oldest_days: number;
  tone: "polite" | "firm" | "final"; last_reminder: { state: string; at: string } | null };
type Draft = { id: string; customer_id: string; invoices: Inv[]; language: "en" | "ar"; tone: string; subject: string; body: string; total_aed: string;
  state: "draft" | "marked_sent" | "dismissed"; created_at: string; updated_at: string | null };
const TONE: Record<string, { en: string; ar: string; tone: "neutral" | "warning" | "danger" }> = {
  polite: { en: "Polite", ar: "لطيف", tone: "neutral" }, firm: { en: "Firm", ar: "حازم", tone: "warning" }, final: { en: "Final notice", ar: "إشعار أخير", tone: "danger" } };
const STATE: Record<string, { en: string; ar: string }> = { draft: { en: "Draft", ar: "مسودة" }, marked_sent: { en: "Sent by you", ar: "أرسلتَه بنفسك" }, dismissed: { en: "Not needed", ar: "غير مطلوب" } };

export default function Reminders() {
  const { ws, user, lang } = useWs();
  const ar = lang === "ar";
  const toast = useToast();
  const [tab, setTab] = useState("overdue");
  const od = useLoad<Cust[]>(`/api/workspaces/${ws.id}/reminders/overdue`);
  const drafts = useLoad<Draft[]>(`/api/workspaces/${ws.id}/reminders`);
  const [busy, setBusy] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const names = Object.fromEntries((od.data || []).map((c) => [c.customer_id, ar ? c.name_ar || c.name_en : c.name_en]));

  async function make(c: Cust, language: "en" | "ar") {
    setBusy(c.customer_id + language);
    try {
      const d = await api<Draft>(`/api/workspaces/${ws.id}/reminders`, { user: user.id, body: { customer_id: c.customer_id, language } });
      await drafts.reload(); setTab("drafts"); setOpen(d.id);
      toast(ar ? "المسودة جاهزة. لم يُرسل شيء." : "Draft ready. Nothing was sent.", "success");
    } catch (e: any) { toast(e.message, "danger"); } finally { setBusy(null); }
  }
  const list = od.data || [];
  return (
    <div>
      <PageTitle title={ar ? "تذكيرات الدفع" : "Payment reminders"}
        sub={ar ? "مسودات فقط: انسخ النص وأرسله بنفسك، ثم علّمه كمُرسل. الفواتير المتنازع عليها مستبعدة."
          : "Drafts only: copy the text, send it yourself, then mark it as sent. Invoices under dispute are left out."}
        right={<Tabs value={tab} onChange={setTab} tabs={[{ id: "overdue", label: ar ? "متأخرة" : "Overdue" }, { id: "drafts", label: ar ? `المسودات (${(drafts.data || []).length})` : `Drafts (${(drafts.data || []).length})` }]} />} />
      <ErrorNote err={od.err || drafts.err} />
      {tab === "overdue" ? (
        <Card>{!od.data ? <Skeleton className="m-5 h-40" /> : !list.length ? <Empty icon={<Mail className="size-5" />} title={ar ? "لا فواتير متأخرة" : "No overdue invoices"} /> : (
          <Table head={[ar ? "العميل" : "Customer", ar ? "فواتير" : "Invoices", ar ? "المستحق (درهم)" : "Outstanding (AED)", ar ? "أقدم تأخير" : "Oldest", ar ? "النبرة" : "Tone", ""]}
            rows={list.map((c) => [
              <span key="n"><span className="font-medium">{ar ? c.name_ar || c.name_en : c.name_en}</span>
                {c.disputed.length > 0 && <span className="block text-[12px] text-warning">{ar ? `${c.disputed.length} متنازع عليها، مستبعدة` : `${c.disputed.length} under dispute, left out`}</span>}
                {c.last_reminder && <span className="block text-[12px] text-muted">{ar ? "آخر تذكير: " : "Last reminder: "}{ar ? STATE[c.last_reminder.state]?.ar : STATE[c.last_reminder.state]?.en} {c.last_reminder.at?.slice(0, 10)}</span>}</span>,
              <span key="i" className="num">{c.invoices.length}</span>, <span key="t" className="num">{c.total_aed}</span>,
              <span key="d" className="num">{c.oldest_days} {ar ? "يوماً" : "days"}</span>,
              <Badge key="tone" tone={TONE[c.tone].tone}>{ar ? TONE[c.tone].ar : TONE[c.tone].en}</Badge>,
              <span key="b" className="flex gap-1">{c.invoices.length > 0 ? <>
                <Button size="sm" loading={busy === c.customer_id + "en"} onClick={() => make(c, "en")}>{ar ? "مسودة بالإنجليزية" : "Draft in English"}</Button>
                <Button size="sm" loading={busy === c.customer_id + "ar"} onClick={() => make(c, "ar")}>{ar ? "مسودة بالعربية" : "Draft in Arabic"}</Button></>
                : <span className="text-[12px] text-muted">{ar ? "كلها متنازع عليها" : "All under dispute"}</span>}</span>,
            ])} />)}</Card>
      ) : (
        <div className="space-y-3">{!drafts.data ? <Skeleton className="h-40" /> : !drafts.data.length ? <Card><Empty icon={<Mail className="size-5" />} title={ar ? "لا مسودات بعد" : "No drafts yet"} sub={ar ? "اختر عميلاً من تبويب المتأخرة" : "Pick a customer on the Overdue tab."} /></Card>
          : drafts.data.map((d) => <DraftCard key={d.id} d={d} name={names[d.customer_id] || d.customer_id} open={open === d.id} onOpen={() => setOpen(open === d.id ? null : d.id)} onDone={() => { drafts.reload(); od.reload(); }} />)}</div>
      )}
    </div>
  );
}

function DraftCard({ d, name, open, onOpen, onDone }: { d: Draft; name: string; open: boolean; onOpen: () => void; onDone: () => void }) {
  const { ws, user, lang } = useWs();
  const ar = lang === "ar";
  const toast = useToast();
  const [subject, setSubject] = useState(d.subject);
  const [body, setBody] = useState(d.body);
  const [busy, setBusy] = useState(false);
  const dirty = subject !== d.subject || body !== d.body;
  const isDraft = d.state === "draft";
  async function save() {
    setBusy(true);
    try { await api(`/api/workspaces/${ws.id}/reminders/${d.id}`, { method: "PATCH", user: user.id, body: { subject, body } }); toast(ar ? "حُفظت" : "Saved", "success"); onDone(); }
    catch (e: any) { toast(e.message, "danger"); } finally { setBusy(false); }
  }
  async function mark(outcome: "marked_sent" | "dismissed") {
    if (dirty) { toast(ar ? "احفظ التعديلات أولاً" : "Save your changes first", "danger"); return; }
    setBusy(true);
    try { await api(`/api/workspaces/${ws.id}/reminders/${d.id}/mark`, { user: user.id, body: { outcome } }); onDone(); }
    catch (e: any) { toast(e.message, "danger"); } finally { setBusy(false); }
  }
  async function copy() {
    try { await navigator.clipboard.writeText(`${subject}\n\n${body}`); toast(ar ? "نُسخ النص. أرسله بنفسك." : "Copied. Send it yourself, then mark it as sent.", "success"); }
    catch { toast(ar ? "تعذر النسخ؛ حدد النص وانسخه" : "Couldn't copy; select the text and copy it", "danger"); }
  }
  return (
    <Card>
      <CardHeader title={<button className="text-start" onClick={onOpen} aria-expanded={open}>{name} · AED {d.total_aed}</button>}
        sub={`${d.invoices.length} ${ar ? "فواتير" : "invoices"} · ${d.language === "ar" ? "العربية" : "English"} · ${d.created_at.slice(0, 10)}`}
        right={<div className="flex gap-2"><Badge tone={isDraft ? "accent" : "neutral"}>{ar ? STATE[d.state].ar : STATE[d.state].en}</Badge>
          <Button size="sm" variant="ghost" onClick={onOpen}>{open ? (ar ? "إخفاء" : "Hide") : (ar ? "افتح" : "Open")}</Button></div>} />
      {open && (
        <div className="space-y-3 px-5 pb-5" dir={d.language === "ar" ? "rtl" : "ltr"} lang={d.language}>
          <Input aria-label={ar ? "الموضوع" : "Subject"} value={subject} disabled={!isDraft} onChange={(e) => setSubject(e.target.value)} />
          <Textarea aria-label={ar ? "النص" : "Text"} rows={12} value={body} disabled={!isDraft} onChange={(e) => setBody(e.target.value)} />
          <div className="flex flex-wrap gap-2" dir={ar ? "rtl" : "ltr"}>
            <Button size="sm" onClick={copy} icon={<Copy className="size-4" />}>{ar ? "انسخ النص" : "Copy text"}</Button>
            {isDraft && <>
              <Button size="sm" onClick={save} disabled={!dirty} loading={busy}>{ar ? "احفظ التعديلات" : "Save changes"}</Button>
              <Button size="sm" variant="primary" onClick={() => mark("marked_sent")} loading={busy}>{ar ? "أرسلتُه بنفسي" : "I sent it myself"}</Button>
              <Button size="sm" variant="ghost" onClick={() => mark("dismissed")} loading={busy}>{ar ? "غير مطلوب" : "Not needed"}</Button></>}
          </div>
          <p className="text-[12px] text-muted" dir={ar ? "rtl" : "ltr"}>{ar ? "دفتر لا يرسل هذا التذكير. لا تضف بيانات بنكية جديدة: احتيال تغيير الحساب شائع." : "Daftar doesn't send this. Don't add new bank details: changed-account fraud is common."}</p>
        </div>
      )}
    </Card>
  );
}
