"use client";
// Time-saved counter for the Today screen. Code counts what happened (orders checked, problems found); the minutes
// per order are this business's own estimates, shown beside the result and changed by an owner or approver. Until
// someone enters their own timing, the card says the numbers are placeholders.
import { Clock, Pencil } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Input, Label, Select, Skeleton, Stat, useToast } from "@/components/ui";
import { useLoad } from "./common";

type A = { order_minutes_by_hand: number; order_minutes_with_daftar: number; problem_minutes_by_hand: number; problem_minutes_with_daftar: number;
  hourly_cost_aed: number; are_defaults: boolean; updated_at: string | null };
type S = { counts: { orders_checked: number; problems_found: number; fixes_approved: number }; assumptions: A; minutes_saved: number;
  hours_saved: number; value_aed: number | null; formula: string };
const FIELDS: { k: keyof A; en: string; ar: string }[] = [
  { k: "order_minutes_by_hand", en: "Minutes to check one order by hand", ar: "دقائق مراجعة طلب يدوياً" },
  { k: "order_minutes_with_daftar", en: "Minutes per order with Daftar", ar: "دقائق الطلب مع دفتر" },
  { k: "problem_minutes_by_hand", en: "Extra minutes per problem by hand", ar: "دقائق إضافية لكل مشكلة يدوياً" },
  { k: "problem_minutes_with_daftar", en: "Extra minutes per problem with Daftar", ar: "دقائق إضافية لكل مشكلة مع دفتر" },
  { k: "hourly_cost_aed", en: "Cost of an hour of staff time (AED, 0 to leave out)", ar: "تكلفة ساعة العمل (درهم، 0 لتجاهلها)" },
];

export function TimeSaved() {
  const { ws, user, lang } = useWs();
  const ar = lang === "ar";
  const toast = useToast();
  const [days, setDays] = useState("");
  const q = useLoad<S>(`/api/workspaces/${ws.id}/time-saved${days ? `?days=${days}` : ""}`, [days]);
  const [edit, setEdit] = useState<Record<string, string> | null>(null);
  const [busy, setBusy] = useState(false);
  const canEdit = user.role === "owner" || user.role === "approver";
  async function save() {
    if (!edit) return;
    setBusy(true);
    try {
      const body = Object.fromEntries(Object.entries(edit).map(([k, v]) => [k, Number(v)]));
      await api(`/api/workspaces/${ws.id}/time-saved/assumptions`, { method: "PUT", user: user.id, body });
      setEdit(null); q.reload(); toast(ar ? "حُفظت الافتراضات" : "Assumptions saved", "success");
    } catch (e: any) { toast(e.message, "danger"); } finally { setBusy(false); }
  }
  const d = q.data;
  return (
    <Card className="mt-6">
      <CardHeader title={<span className="inline-flex items-center gap-2"><Clock className="size-4 text-accent" />{ar ? "الوقت الموفَّر" : "Time saved"}</span>}
        sub={ar ? "الأعداد من السجل، والدقائق تقديرات عملك." : "Counts come from the log; the minutes are your own estimates."}
        right={<div className="flex items-center gap-2">
          <Select aria-label={ar ? "الفترة" : "Period"} value={days} onChange={(e) => setDays(e.target.value)}>
            <option value="">{ar ? "منذ البداية" : "All time"}</option><option value="7">{ar ? "آخر 7 أيام" : "Last 7 days"}</option><option value="30">{ar ? "آخر 30 يوماً" : "Last 30 days"}</option>
          </Select>
          {canEdit && d && !edit && <Button size="sm" variant="ghost" icon={<Pencil className="size-4" />}
            onClick={() => setEdit(Object.fromEntries(FIELDS.map((f) => [f.k, String(d.assumptions[f.k])])))}>{ar ? "عدّل الافتراضات" : "Edit assumptions"}</Button>}
        </div>} />
      {!d ? <Skeleton className="m-5 h-24" /> : (
        <div className="space-y-4 px-5 pb-5">
          {d.assumptions.are_defaults && <Badge tone="warning">{ar ? "أرقام مبدئية: أدخل توقيتك الفعلي" : "Placeholder minutes: enter your own timing"}</Badge>}
          <div className="grid gap-3 sm:grid-cols-4">
            <Stat label={ar ? "ساعات موفَّرة" : "Hours saved"} value={d.hours_saved} tone="success" />
            <Stat label={ar ? "طلبات فُحصت" : "Orders checked"} value={d.counts.orders_checked} />
            <Stat label={ar ? "مشكلات وُجدت" : "Problems found"} value={d.counts.problems_found} />
            <Stat label={ar ? "قيمة الوقت (درهم)" : "Value of the time (AED)"} value={d.value_aed ?? "–"} hint={d.value_aed === null ? (ar ? "أدخل تكلفة الساعة" : "Enter an hourly cost") : undefined} />
          </div>
          <p className="mono text-[12px] text-muted" dir="ltr">{d.formula}</p>
          {edit ? (
            <div className="grid gap-3 sm:grid-cols-2">
              {FIELDS.map((f) => (
                <div key={f.k}><Label htmlFor={`ts-${f.k}`}>{ar ? f.ar : f.en}</Label>
                  <Input id={`ts-${f.k}`} type="number" min={0} step="0.5" value={edit[f.k]} onChange={(e) => setEdit({ ...edit, [f.k]: e.target.value })} /></div>))}
              <div className="flex gap-2 sm:col-span-2"><Button variant="primary" size="sm" onClick={save} loading={busy}>{ar ? "حفظ" : "Save"}</Button>
                <Button size="sm" variant="ghost" onClick={() => setEdit(null)}>{ar ? "إلغاء" : "Cancel"}</Button></div>
            </div>
          ) : (
            <ul className="grid gap-1 text-[12px] text-muted sm:grid-cols-2">
              {FIELDS.map((f) => <li key={f.k}>{ar ? f.ar : f.en}: <b className="num text-text">{d.assumptions[f.k]}</b></li>)}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}
