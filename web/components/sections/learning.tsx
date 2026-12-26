"use client";
// What Daftar learned: rule changes suggested from people's decisions on proposed fixes. Each rule shows why it was
// suggested and how it scored on the dev test set and on this workspace's own past decisions. Nothing changes until an
// owner or approver approves it, and a live rule can be taken back. Every button calls the API.
import { Sparkles } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { t } from "@/lib/i18n";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Empty, Input, Label, Skeleton, Stat, Table, useToast } from "@/components/ui";
import { ErrorNote, PageTitle, useLoad } from "./common";

type Rule = {
  id: string; kind: "tolerance" | "rounding" | "months"; check_id: string; state: "suggested" | "live" | "declined" | "retired";
  change: { from: number; to: number; field?: string; setting?: string }; evidence: any; why_en: string; why_ar: string;
  test: { history?: { rejected_no_longer_flagged: number; approved_now_missed: number; unchanged: number };
          dev?: { available: boolean; sets?: number; before?: Scores; after?: Scores } };
  decided_by: string | null; decision_note: string | null;
};
type Scores = { recall: number | null; precision: number | null; fix_correct: number | null; missed: number; faulted: number };

const STATE: Record<Rule["state"], { en: string; ar: string; tone: "warning" | "success" | "neutral" }> = {
  suggested: { en: "Waiting for approval", ar: "بانتظار الموافقة", tone: "warning" },
  live: { en: "Live", ar: "مفعّلة", tone: "success" },
  declined: { en: "Declined", ar: "مرفوضة", tone: "neutral" },
  retired: { en: "Taken back", ar: "أُلغيت", tone: "neutral" },
};
const pct = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${Math.round(v * 1000) / 10}%`);

export default function Learning() {
  const { ws, pack, lang, user } = useWs();
  const ar = lang === "ar";
  const rules = useLoad<Rule[]>(`/api/workspaces/${ws.id}/learning/rules`);
  const counts = useLoad<{ rejected: number; approved: number; needed_per_rule: number }>(`/api/workspaces/${ws.id}/learning/decisions`);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const mine = rules.data || [];
  const canDecide = user.role === "owner" || user.role === "approver";

  async function search() {
    setBusy(true);
    try {
      const r = await api<{ new: Rule[] }>(`/api/workspaces/${ws.id}/learning/suggest`, { method: "POST", user: user.id });
      toast(r.new.length ? (ar ? `${r.new.length} قاعدة مقترحة جديدة، مختبرة ومنتظرة للموافقة.` : `${r.new.length} new rule${r.new.length > 1 ? "s" : ""} suggested, tested and waiting for approval.`)
        : (ar ? "لا قاعدة جديدة: القرارات حتى الآن لا تكفي." : "No new rule: the decisions so far do not support one."), r.new.length ? "success" : "neutral");
      await rules.reload(); await counts.reload();
    } catch (e: any) { toast(e.message, "danger"); } finally { setBusy(false); }
  }

  return (
    <div>
      <PageTitle title={ar ? "ما تعلّمه دفتر" : "What Daftar learned"}
        sub={ar ? "قواعد مقترحة من قراراتكم على الإصلاحات المقترحة. تُختبر كل قاعدة على مجموعة الاختبار وعلى قراراتكم السابقة، ولا تتغير الفحوص إلا بعد موافقة المالك أو المعتمد."
          : "Rule changes suggested from your decisions on proposed fixes. Each one is tested on the dev test set and on your past decisions, and nothing changes until an owner or approver approves it."}
        right={<Button variant="primary" loading={busy} onClick={search} icon={<Sparkles className="size-4" />}>{ar ? "ابحث عن قواعد جديدة" : "Look for new rules"}</Button>} />
      <ErrorNote err={rules.err || counts.err} />
      {counts.data && (
        <div className="mb-6 grid gap-4 sm:grid-cols-3">
          <Stat label={ar ? "اقتراحات رفضها شخص" : "Fixes a person rejected"} value={counts.data.rejected} />
          <Stat label={ar ? "اقتراحات وافق عليها شخص" : "Fixes a person approved"} value={counts.data.approved} />
          <Stat label={ar ? "قواعد مفعّلة" : "Live rules"} value={mine.filter((r) => r.state === "live").length}
            hint={ar ? `تحتاج كل قاعدة ${counts.data.needed_per_rule} حالات رفض على الأقل لنفس الفحص` : `A rule needs at least ${counts.data.needed_per_rule} rejections on the same check`} />
        </div>
      )}
      {!rules.data ? <Skeleton className="h-40" /> : !mine.length ? (
        <Card><Empty icon={<Sparkles className="size-5" />} title={ar ? "لا قواعد بعد" : "No rules yet"}
          sub={ar ? "عندما ترفضون إصلاحات للسبب نفسه أكثر من مرة، يقترح دفتر قاعدة هنا." : "When you reject fixes for the same reason more than once, Daftar suggests a rule here."} /></Card>
      ) : (
        <div className="space-y-4">{mine.map((r) => <RuleCard key={r.id} r={r} canDecide={canDecide} onDone={() => { rules.reload(); counts.reload(); }} />)}</div>
      )}
      <p className="mt-6 text-[12px] text-muted">{ar ? `الحزمة: ${t(pack.name, "ar")}. القواعد تخص هذه المساحة فقط.` : `Pack: ${t(pack.name, "en")}. Rules apply to this workspace only.`}</p>
    </div>
  );
}

function RuleCard({ r, canDecide, onDone }: { r: Rule; canDecide: boolean; onDone: () => void }) {
  const { ws, pack, lang, user } = useWs();
  const ar = lang === "ar";
  const toast = useToast();
  const who = (id: string | null) => ws.users.find((x) => x.id === id)?.name || id;
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const check = pack.checks.find((c) => c.id === r.check_id);
  const st = STATE[r.state];
  const dev = r.test.dev, hist = r.test.history;
  const unit = r.kind === "tolerance" ? "%" : r.kind === "rounding" ? (ar ? " درهم" : " AED") : (ar ? " شهر" : " months");

  async function decide(decision: "approve" | "decline" | "retire") {
    setBusy(decision);
    try {
      await api(`/api/workspaces/${ws.id}/learning/rules/${r.id}`, { method: "POST", user: user.id, body: { decision, note: note.trim() || null } });
      toast(decision === "approve" ? (ar ? "القاعدة مفعّلة: تُطبق على المجموعات التي تُفحص من الآن." : "Rule is live: it applies to sets checked from now on.")
        : decision === "retire" ? (ar ? "أُلغيت القاعدة وعادت القيمة السابقة." : "Rule taken back; the earlier value is restored.")
        : (ar ? "رُفضت القاعدة ولن تُقترح ثانية." : "Rule declined; it will not be suggested again."), "success");
      onDone();
    } catch (e: any) { toast(e.message, "danger"); } finally { setBusy(null); }
  }

  return (
    <Card>
      <CardHeader title={t(check?.label, lang, r.check_id)}
        sub={ar ? `من ${r.change.from}${unit} إلى ${r.change.to}${unit}` : `From ${r.change.from}${unit} to ${r.change.to}${unit}`}
        right={<Badge tone={st.tone}>{ar ? st.ar : st.en}</Badge>} />
      <div className="space-y-4 px-5 pb-5">
        <p className="text-[14px]" dir="auto">{ar ? r.why_ar : r.why_en}</p>
        {r.evidence?.reasons?.length > 0 && (
          <p className="text-[12px] text-muted" dir="auto">{ar ? "أسباب الرفض: " : "Reasons given: "}{r.evidence.reasons.map((x: string) => `"${x}"`).join(", ")}</p>
        )}
        {hist && (
          <p className="text-[13px]">{ar
            ? `على قراراتكم السابقة: ${hist.rejected_no_longer_flagged} حالة رفضتموها لن تُنبَّه بعد الآن، و${hist.approved_now_missed} إصلاح وافقتم عليه كان سيُفوَّت.`
            : `On your past decisions: ${hist.rejected_no_longer_flagged} flags you rejected would not come up again, and ${hist.approved_now_missed} fixes you approved would have been missed.`}
            {hist.approved_now_missed > 0 && <Badge tone="danger" className="ms-2">{ar ? "انتبه" : "Look first"}</Badge>}</p>
        )}
        {dev && !dev.available && <p className="text-[13px] text-muted">{ar ? "لا توجد مجموعة اختبار لهذه الحزمة على هذا الخادم." : "No dev test set for this pack on this server, so the rule was tested on your past decisions only."}</p>}
        {dev?.available && dev.before && dev.after && (
          <div>
            <p className="mb-2 text-[12px] font-medium text-muted">{ar ? `على مجموعة الاختبار (${dev.sets} مجموعة مستندات مصطنعة)` : `On the dev test set (${dev.sets} synthetic document sets)`}</p>
            <Table dense head={["", ar ? "قبل" : "Before", ar ? "بعد" : "After"]}
              rows={[
                [ar ? "المشكلات المكتشفة" : "Problems caught", pct(dev.before.recall), pct(dev.after.recall)],
                [ar ? "تنبيهات صحيحة" : "Flags that were right", pct(dev.before.precision), pct(dev.after.precision)],
                [ar ? "الإصلاح الصحيح" : "Right fix proposed", pct(dev.before.fix_correct), pct(dev.after.fix_correct)],
                [ar ? "مشكلات فاتت" : "Problems missed", `${dev.before.missed} / ${dev.before.faulted}`, `${dev.after.missed} / ${dev.after.faulted}`],
              ]} />
            {dev.after.missed > dev.before.missed && (
              <p className="mt-2 text-[13px] text-warning">{ar ? `ستفوت هذه القاعدة ${dev.after.missed - dev.before.missed} مشكلة إضافية في مجموعة الاختبار.` : `This rule would miss ${dev.after.missed - dev.before.missed} more planted problems in the test set.`}</p>
            )}
          </div>
        )}
        {r.state === "suggested" && (canDecide ? (
          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-56 flex-1"><Label htmlFor={`n-${r.id}`}>{ar ? "ملاحظة (اختيارية)" : "Note (optional)"}</Label>
              <Input id={`n-${r.id}`} value={note} onChange={(e) => setNote(e.target.value)} /></div>
            <Button variant="primary" loading={busy === "approve"} disabled={!!busy} onClick={() => decide("approve")}>{ar ? "وافق وفعّل" : "Approve and make live"}</Button>
            <Button loading={busy === "decline"} disabled={!!busy} onClick={() => decide("decline")}>{ar ? "ارفض" : "Decline"}</Button>
          </div>
        ) : <p className="text-[13px] text-muted">{ar ? "يوافق المالك أو المعتمد على القواعد. بدّل المستخدم من الأعلى." : "An owner or approver decides on rules. Switch the user at the top to decide."}</p>)}
        {r.state === "live" && canDecide && (
          <Button loading={busy === "retire"} onClick={() => decide("retire")}>{ar ? "ألغِ القاعدة وأعد القيمة السابقة" : "Take back and restore the earlier value"}</Button>
        )}
        {r.decided_by && <p className="text-[12px] text-muted">{ar ? "القرار من: " : "Decided by: "}{who(r.decided_by)}{r.decision_note ? ` · ${r.decision_note}` : ""}</p>}
      </div>
    </Card>
  );
}
