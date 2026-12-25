"use client";
import { useWs } from "@/components/workspace";
import { Badge, Card, CardHeader, Skeleton, Stat, Table } from "@/components/ui";
import { PageTitle, useLoad } from "./common";

export default function Control() {
  const { ws, pack, lang } = useWs();
  const q = useLoad<any>(`/api/workspaces/${ws.id}/control`);
  const c = q.data;
  const ar = lang === "ar";
  const label = (id: string) => pack.checks.find((x) => x.id === id)?.label?.[lang] || id;
  return (
    <div>
      <PageTitle title={ar ? "غرفة التحكم" : "Control room"} sub={ar ? "ما يحدث الآن وما تكلفه النماذج" : "What the system did, what it would cost on the hosted model, and the latest eval scores. Today's model is the free stand-in, so actual cost is AED 0."} />
      {!c ? <Skeleton className="h-60" /> : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label={ar ? "مستندات" : "Documents read"} value={c.documents} />
            <Stat label={ar ? "نسبة المطابقة التلقائية" : "Auto-matched"} value={c.auto_match_rate == null ? "–" : `${Math.round(c.auto_match_rate * 100)}%`} tone="success" />
            <Stat label={ar ? "بانتظار الموافقة" : "Pending approvals"} value={c.pending_approvals} tone={c.pending_approvals ? "warning" : undefined} />
            <Stat label={ar ? "تكلفة تقديرية لكل مستند" : "Est. hosted cost / document"} value={c.est_cost_per_document_usd == null ? "–" : `$${c.est_cost_per_document_usd}`} hint={`${ar ? "الفعلي" : "actual"} $${c.actual_cost_usd}`} />
          </div>
          <div className="mt-6 grid gap-4 lg:grid-cols-2">
            <Card><CardHeader title={ar ? "الاستثناءات المفتوحة حسب الفحص" : "Open exceptions by check"} />
              <Table dense head={[ar ? "الفحص" : "Check", "#"]} rows={Object.entries(c.open_exceptions_by_check).map(([k, v]) => [label(k), <span key="n" className="num">{String(v)}</span>])} /></Card>
            <Card><CardHeader title={ar ? "استدعاءات النماذج (الموجّه)" : "Model calls (router split)"} sub={ar ? "سريع افتراضيًا، قوي عند الفشل" : "Fast tier by default; strong tier on failed checks and agent reasoning"} />
              <Table dense head={[ar ? "المهمة" : "Task", ar ? "المستوى" : "Tier", "#", ar ? "تقدير" : "Est. $"]} rows={c.model_calls.map((m: any) => [m.task, <Badge key="t" tone={m.tier === "strong" ? "accent" : "neutral"}>{m.tier}</Badge>, m.calls, m.est_cost_usd])} /></Card>
          </div>
          {[["latest_dev_scorecard", ar ? "آخر نتائج (مجموعة التطوير)" : "Latest dev scorecard"], ["latest_locked_scorecard", ar ? "آخر نتائج (الاختبار المقفل)" : "Latest locked-test scorecard"]].map(([k, title]) => c[k] && (
            <Card key={k} className="mt-6"><CardHeader title={title} sub={ar ? "النموذج البديل المجاني، مقابل أهداف النموذج المستضاف" : "Free stand-in model, against the targets set for the hosted model"} />
              <Table dense head={[ar ? "المقياس" : "Metric", ar ? "النتيجة" : "Score"]} rows={Object.entries(c[k]).map(([m, v]) => [m.replace(/_/g, " "), <span key="v" className="num">{String(v)}</span>])} /></Card>
          ))}
        </>
      )}
    </div>
  );
}
