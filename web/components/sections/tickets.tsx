"use client";
import { Ticket as TicketIcon } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { t } from "@/lib/i18n";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Empty, Skeleton, Textarea, useToast } from "@/components/ui";
import { PageTitle, useLoad } from "./common";

export default function Tickets() {
  const { ws, pack, lang, user, touch } = useWs();
  const toast = useToast();
  const list = useLoad<any[]>(`/api/workspaces/${ws.id}/tickets`);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const ar = lang === "ar";
  async function submit() {
    setBusy(true);
    try {
      const r = await api<any>(`/api/workspaces/${ws.id}/tickets`, { body: { text }, user: user.id });
      toast(r.confirmed ? (ar ? "تم التأكد؛ الإصلاح والرد بانتظار الموافقة" : "Confirmed from the documents; fix and reply wait for approval") : r.note || r.status, r.confirmed ? "success" : "neutral");
      setText(""); list.reload(); touch();
    } catch (e: any) { toast(e.message, "danger"); }
    setBusy(false);
  }
  return (
    <div>
      <PageTitle title={t(pack.menu.find((m) => m.id === "tickets")?.label, lang, "Tickets")} sub={ar ? "رسالة العميل ← نوع التذكرة ← الأدلة ← إصلاح ورد مسودة. لا يصل شيء للعميل دون موافقة." :
        "Customer message → ticket type → evidence through read tools → drafted fix and reply. Nothing reaches the customer without approval; replies stay drafts."} />
      <Card className="rise p-5">
        <Textarea dir="auto" rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder={ar ? "الصق رسالة العميل، مع رقم الفاتورة" : "Paste the customer's message, with the invoice number, e.g. \"invoice INV-26... charged 120 boxes, we got 100\""} />
        <div className="mt-3 flex flex-wrap gap-2">
          <Button variant="primary" loading={busy} disabled={!text.trim()} onClick={submit}>{ar ? "عالج التذكرة" : "Handle ticket"}</Button>
          <span className="self-center text-[12px] text-muted">{ar ? "تلميح: استخدم رقم فاتورة من صفحة الاستثناءات" : "Tip: use an invoice number from an exception (open it, then the invoice document)."}</span>
        </div>
      </Card>
      <Card className="mt-6">
        <CardHeader title={ar ? "التذاكر" : "Tickets"} />
        {!list.data ? <Skeleton className="m-5 h-20" /> : !list.data.length ? <Empty icon={<TicketIcon className="size-5" />} title={ar ? "لا تذاكر" : "No tickets yet"} /> : (
          <ul className="divide-y divide-border">{list.data.map((x) => (
            <li key={x.id} className="fade px-5 py-4">
              <div className="flex flex-wrap items-center gap-2">
                <span className="mono text-[12px] text-muted">{x.id}</span>
                {x.ticket_type && <Badge tone="accent">{t(pack.tickets.find((tt) => tt.id === x.ticket_type)?.label, lang, x.ticket_type)}</Badge>}
                <Badge tone={x.status === "awaiting_approval" ? "warning" : x.status === "not_confirmed" ? "neutral" : x.status === "resolved" ? "success" : "danger"}>{x.status.replace("_", " ")}</Badge>
                {x.invoice_number && <span className="mono text-[12px]">{x.invoice_number}</span>}
              </div>
              <p dir="auto" className="mt-1.5 text-[13px]">{x.text}</p>
              {x.resolution?.reply_text && <div dir="auto" className="mt-2 rounded-md border border-border bg-surface-2 p-3 text-[13px] text-muted"><b className="text-text">{ar ? "مسودة الرد" : "Draft reply"}:</b> {x.resolution.reply_text}</div>}
              {x.resolution?.note && <p className="mt-1 text-[12px] text-muted">{x.resolution.note}</p>}
            </li>))}</ul>
        )}
      </Card>
    </div>
  );
}
