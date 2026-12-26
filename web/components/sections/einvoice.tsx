"use client";
// UAE e-invoice readiness: every tax invoice against the Ministry of Finance's 41 mandatory fields, the gaps that
// come up most, the seller profile a person fills once, and the buyer address fix. Every control calls the API.
import { FileCheck2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Drawer, Empty, Input, Label, Select, Skeleton, Stat, Table, useToast } from "@/components/ui";
import { ErrorNote, PageTitle, useLoad } from "./common";

type Field = { no: number; key: string; name_en: string; name_ar: string; status: "ok" | "suggested" | "missing" | "wrong"; value: string | null; source: string; fix_en: string | null; fix_ar: string | null };

const TONE = { ok: "success", suggested: "warning", missing: "danger", wrong: "danger" } as const;
const WORD = { ok: ["OK", "سليم"], suggested: ["Confirm", "يحتاج تأكيدًا"], missing: ["Missing", "ناقص"], wrong: ["Wrong", "خاطئ"] } as const;
const PROFILE_FIELDS: { key: string; en: string; ar: string; type?: "reg" | "emirate" }[] = [
  { key: "seller_name", en: "Seller legal name", ar: "الاسم القانوني للبائع" },
  { key: "seller_legal_registration_id", en: "Trade licence or registration number", ar: "رقم الرخصة التجارية أو التسجيل" },
  { key: "seller_legal_registration_type", en: "Registration type", ar: "نوع التسجيل", type: "reg" },
  { key: "seller_address_line", en: "Address line", ar: "سطر العنوان" },
  { key: "seller_city", en: "City", ar: "المدينة" },
  { key: "seller_subdivision", en: "Emirate", ar: "الإمارة", type: "emirate" },
  { key: "payment_means_code", en: "Payment means code (30 is credit transfer)", ar: "رمز وسيلة الدفع (30 تحويل بنكي)" },
  { key: "transaction_type_code", en: "Transaction type flags (eight 0 or 1)", ar: "علامات نوع المعاملة (ثماني علامات 0 أو 1)" },
  { key: "invoice_type_code", en: "Invoice type code (from your provider)", ar: "رمز نوع الفاتورة (من مزودك)" },
  { key: "business_process_type", en: "Business process type (from your provider)", ar: "نوع العملية التجارية (من مزودك)" },
  { key: "specification_identifier", en: "Specification identifier (from your provider)", ar: "معرّف المواصفة (من مزودك)" },
];

export default function EInvoice() {
  const { ws, lang } = useWs();
  const ar = lang === "ar";
  const s = useLoad<any>(`/api/workspaces/${ws.id}/einvoice/summary`);
  const [open, setOpen] = useState<string | null>(null);
  const [profile, setProfile] = useState(false);
  if (s.data && !s.data.available) return <Card><Empty title={ar ? "لا يوجد فحص للفوترة الإلكترونية في هذه الحزمة" : "This business pack has no e-invoice check"} /></Card>;
  return (
    <div>
      <PageTitle title={ar ? "جاهزية الفوترة الإلكترونية" : "E-invoice readiness"}
        sub={s.data ? (ar ? s.data.disclaimer.ar : s.data.disclaimer.en) : undefined}
        right={<Button variant="primary" onClick={() => setProfile(true)}>{ar ? "ملف البائع" : "Seller profile"}</Button>} />
      <ErrorNote err={s.err} />
      {!s.data ? <Skeleton className="h-40" /> : (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-3">
            <Stat label={ar ? "فواتير جاهزة" : "Invoices ready"} value={`${s.data.ready} / ${s.data.total}`} tone={s.data.ready === s.data.total && s.data.total ? "success" : "warning"} />
            <Stat label={ar ? "حقول إلزامية لكل فاتورة" : "Mandatory fields per invoice"} value="41" hint={`${s.data.source.publisher}, ${s.data.source.version}`} />
            <Stat label={ar ? "أكثر النواقص تكرارًا" : "Most common gaps"} value={s.data.top_gaps.length} />
          </div>
          {s.data.top_gaps.length > 0 && (
            <Card className="mb-6">
              <CardHeader title={ar ? "ما الذي ينقص، وكيف يُصلح" : "What is missing, and how to fix it"} />
              <Table dense head={["#", ar ? "الحقل" : "Field", ar ? "فواتير" : "Invoices", ar ? "الإصلاح" : "Fix"]}
                rows={s.data.top_gaps.map((g: any) => [g.no, ar ? g.name_ar : g.name_en, <span key="n" className="num">{g.invoices}</span>, <span key="f" className="text-[13px]">{ar ? g.fix_ar : g.fix_en}</span>])} />
            </Card>
          )}
          <Card>
            <CardHeader title={ar ? "الفواتير الضريبية" : "Tax invoices"} sub={ar ? "اختر فاتورة لترى الحقول الـ41" : "Choose an invoice to see all 41 fields"} />
            {!s.data.invoices.length ? <Empty icon={<FileCheck2 className="size-5" />} title={ar ? "لا توجد فواتير بعد" : "No tax invoices yet"} sub={ar ? "حمّل مستندات في الوارد." : "Add documents in the inbox first."} /> :
              <Table head={[ar ? "الفاتورة" : "Invoice", ar ? "العميل" : "Customer", ar ? "الحالة" : "Status", ar ? "ناقص أو خاطئ" : "Missing or wrong", ar ? "للتأكيد" : "To confirm"]}
                onRow={(i) => setOpen(s.data.invoices[i].document_id)} rowKey={(i) => s.data.invoices[i].document_id}
                rows={s.data.invoices.map((x: any) => [<span key="i" className="mono text-[12px]">{x.invoice_number || x.filename}</span>, <span key="c" dir="auto">{x.customer?.name || "-"}</span>,
                  <Badge key="s" tone={x.ready ? "success" : "danger"}>{x.ready ? (ar ? "جاهزة" : "Ready") : (ar ? "غير جاهزة" : "Not ready")}</Badge>,
                  <span key="m" className="num">{x.counts.missing + x.counts.wrong}</span>, <span key="g" className="num">{x.counts.suggested}</span>])} />}
          </Card>
        </>
      )}
      <InvoiceDrawer id={open} onClose={() => setOpen(null)} onChanged={s.reload} />
      <ProfileDrawer open={profile} onClose={() => setProfile(false)} onSaved={s.reload} />
    </div>
  );
}

function InvoiceDrawer({ id, onClose, onChanged }: { id: string | null; onClose: () => void; onChanged: () => void }) {
  const { ws, lang, user } = useWs();
  const ar = lang === "ar";
  const d = useLoad<any>(id ? `/api/workspaces/${ws.id}/einvoice/documents/${id}` : null, [id]);
  const [addr, setAddr] = useState({ address_line: "", city: "" });
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const needAddr = d.data?.fields?.some((f: Field) => (f.no === 26 || f.no === 27) && f.status === "missing") && d.data?.customer;
  async function saveAddr() {
    setBusy(true);
    try {
      await api(`/api/workspaces/${ws.id}/einvoice/customers/${d.data.customer.id}/address`, { method: "PUT", user: user.id, body: addr });
      toast(ar ? "حُفظ عنوان العميل." : "Customer address saved.", "success");
      await d.reload(); onChanged();
    } catch (e: any) { toast(e.message, "danger"); } finally { setBusy(false); }
  }
  return (
    <Drawer open={!!id} onClose={onClose} wide title={d.data ? `${d.data.invoice_number || d.data.filename}` : "…"}>
      <ErrorNote err={d.err} />
      {!d.data ? <Skeleton className="h-60" /> : (
        <div className="space-y-4">
          <p className="text-[13px] text-muted">{ar ? d.data.disclaimer.ar : d.data.disclaimer.en}</p>
          {needAddr && (
            <Card className="p-4">
              <p className="mb-3 text-sm font-medium">{ar ? `عنوان ${d.data.customer.name} ناقص` : `${d.data.customer.name} has no address yet`}</p>
              <div className="grid gap-3 sm:grid-cols-2">
                <div><Label htmlFor="al">{ar ? "سطر العنوان" : "Address line"}</Label><Input id="al" value={addr.address_line} onChange={(e) => setAddr({ ...addr, address_line: e.target.value })} /></div>
                <div><Label htmlFor="ci">{ar ? "المدينة" : "City"}</Label><Input id="ci" value={addr.city} onChange={(e) => setAddr({ ...addr, city: e.target.value })} /></div>
              </div>
              <Button className="mt-3" variant="primary" loading={busy} disabled={!addr.address_line.trim() || !addr.city.trim()} onClick={saveAddr}>{ar ? "احفظ العنوان" : "Save address"}</Button>
            </Card>
          )}
          <Table dense head={["#", ar ? "الحقل" : "Field", ar ? "القيمة" : "Value", ar ? "الحالة" : "Status", ar ? "الإصلاح" : "Fix"]}
            rows={d.data.fields.map((f: Field) => [f.no, ar ? f.name_ar : f.name_en, <span key="v" dir="auto" className="mono text-[12px]">{f.value ?? "-"}</span>,
              <Badge key="s" tone={TONE[f.status]}>{WORD[f.status][ar ? 1 : 0]}</Badge>, <span key="f" className="text-[12px]">{(ar ? f.fix_ar : f.fix_en) || ""}</span>])} />
        </div>
      )}
    </Drawer>
  );
}

function ProfileDrawer({ open, onClose, onSaved }: { open: boolean; onClose: () => void; onSaved: () => void }) {
  const { ws, lang, user } = useWs();
  const ar = lang === "ar";
  const p = useLoad<any>(open ? `/api/workspaces/${ws.id}/einvoice/profile` : null, [open]);
  const [vals, setVals] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string>();
  const toast = useToast();
  useEffect(() => { if (p.data) setVals({ ...p.data.effective }); }, [p.data]);
  async function save() {
    setBusy(true); setErr(undefined);
    try {
      const changes = Object.fromEntries(PROFILE_FIELDS.map((f) => [f.key, vals[f.key] ?? ""]));
      await api(`/api/workspaces/${ws.id}/einvoice/profile`, { method: "PUT", user: user.id, body: { changes } });
      toast(ar ? "حُفظ ملف البائع." : "Seller profile saved.", "success");
      onSaved(); onClose();
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  }
  return (
    <Drawer open={open} onClose={onClose} title={ar ? "ملف البائع للفوترة الإلكترونية" : "Seller e-invoice profile"}>
      <ErrorNote err={p.err || err} />
      {!p.data ? <Skeleton className="h-60" /> : (
        <div className="space-y-3">
          <p className="text-[13px] text-muted">{ar ? "تُعبأ هذه القيم مرة واحدة. بعضها يعطيك إياه مزود الفوترة الإلكترونية المعتمد." : "Set these once. Some come from your accredited e-invoicing provider."}</p>
          {PROFILE_FIELDS.map((f) => (
            <div key={f.key}>
              <Label htmlFor={f.key}>{ar ? f.ar : f.en}</Label>
              {f.type === "reg" ? (
                <Select id={f.key} value={vals[f.key] || ""} onChange={(e) => setVals({ ...vals, [f.key]: e.target.value })}>
                  <option value="">-</option>{p.data.registration_types.map((r: string) => <option key={r} value={r}>{r}</option>)}
                </Select>
              ) : f.type === "emirate" ? (
                <Select id={f.key} value={vals[f.key] || ""} onChange={(e) => setVals({ ...vals, [f.key]: e.target.value })}>
                  <option value="">-</option>{Object.entries(p.data.emirates as Record<string, string>).map(([name, code]) => <option key={code} value={code}>{name} ({code})</option>)}
                </Select>
              ) : <Input id={f.key} dir="auto" value={vals[f.key] || ""} onChange={(e) => setVals({ ...vals, [f.key]: e.target.value })} />}
            </div>
          ))}
          <Button variant="primary" loading={busy} onClick={save}>{ar ? "احفظ" : "Save"}</Button>
        </div>
      )}
    </Drawer>
  );
}
