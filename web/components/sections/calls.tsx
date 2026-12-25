"use client";
import { Phone } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Empty, Skeleton, Table, Textarea, useToast } from "@/components/ui";
import { PageTitle, useLoad } from "./common";

const SAMPLE = "Hi, this is Al Noor Medical Centre - Karama. I'd like to place an order. 20 boxes of Paracetamol 500mg tablets, ten packs of Omega 3 1000mg capsules, and the blue one, same as last time. Thanks.";
const SAMPLE_AR = "مرحبا، معك صيدلية الشفاء. أبغى أطلب 10 علب Vitamin D3 1000IU capsules، و5 علب Cetirizine 10mg tablets. شكرا";

export default function Calls() {
  const { ws, lang, user, touch } = useWs();
  const toast = useToast();
  const list = useLoad<any[]>(`/api/workspaces/${ws.id}/calls`);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<any>(null);
  const ar = lang === "ar";
  async function submit() {
    setBusy(true);
    try { const r = await api<any>(`/api/workspaces/${ws.id}/calls`, { body: { transcript: text }, user: user.id }); setLast(r); list.reload(); touch();
      toast(`${r.lines.length - r.unclear} ${ar ? "سطر مطابق" : "lines matched"}, ${r.unclear} ${ar ? "تحتاج المندوب" : "for the rep to confirm"}`, "success"); }
    catch (e: any) { toast(e.message, "danger"); }
    setBusy(false);
  }
  return (
    <div>
      <PageTitle title={ar ? "مكالمات المبيعات" : "Sales calls"} sub={ar ? "نص المكالمة ← أسطر طلب ← مطابقة مع الكتالوج ← طلب مسودة يؤكده المندوب" :
        "Call transcript → order lines → catalogue match → a DRAFT order for the rep. Unclear items are flagged, never guessed. Audio upload needs a hosted speech-to-text service (chosen in week 2)."} />
      <Card className="rise p-5">
        <Textarea dir="auto" rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder={ar ? "الصق نص المكالمة" : "Paste the call transcript"} />
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="primary" loading={busy} disabled={!text.trim()} onClick={submit}>{ar ? "أنشئ طلبًا مسودة" : "Create draft order"}</Button>
          <Button size="sm" variant="ghost" onClick={() => setText(SAMPLE)}>English sample</Button>
          <Button size="sm" variant="ghost" onClick={() => setText(SAMPLE_AR)}>عينة عربية</Button>
        </div>
      </Card>
      {last && (
        <Card className="rise mt-6">
          <CardHeader title={`${ar ? "طلب مسودة" : "Draft order"} ${last.draft_order_id}`} sub={last.customer_id ? `${ar ? "العميل" : "Customer"} ${last.customer_id}` : (ar ? "لم يُعرف العميل" : "Customer not recognised: the rep picks it")} />
          <Table head={[ar ? "ما قيل" : "Said", ar ? "الكمية" : "Qty", ar ? "المطابقة" : "Match", ""]} rows={last.lines.map((l: any) => [
            <span key="m" dir="auto">{l.mention}</span>, <span key="q" className="num">{l.qty ?? "?"}</span>,
            <span key="n">{l.status === "matched" ? l.name : (l.candidates || []).map((c: any) => c.name).slice(0, 3).join(" | ") || "–"}</span>,
            <Badge key="s" tone={l.needs_rep ? "warning" : "success"}>{l.needs_rep ? (l.reason || "check") : "matched"}</Badge>])} />
        </Card>
      )}
      <Card className="mt-6">
        <CardHeader title={ar ? "الطلبات المسودة" : "Draft orders"} />
        {!list.data ? <Skeleton className="m-5 h-16" /> : !list.data.length ? <Empty icon={<Phone className="size-5" />} title={ar ? "لا طلبات" : "No draft orders yet"} /> :
          <Table dense head={["ID", ar ? "العميل" : "Customer", ar ? "الأسطر" : "Lines", ar ? "الحالة" : "Status"]} rows={list.data.map((o) => [
            <span key="i" className="mono text-[12px]">{o.id}</span>, o.customer_id || "–", `${o.lines.length} (${o.lines.filter((l: any) => l.needs_rep).length} unclear)`, <Badge key="s">{o.status}</Badge>])} />}
      </Card>
    </div>
  );
}
