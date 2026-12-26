"use client";
import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { useWs } from "@/components/workspace";
import { fmt, t, u } from "@/lib/i18n";
import { Card, CardHeader, Skeleton, Stat } from "@/components/ui";
import { ErrorNote, PageTitle, useLoad } from "./common";
import { TimeSaved } from "./timesaved";

export default function Home() {
  const { ws, pack, lang } = useWs();
  const kpis = useLoad<{ id: string; label: any; format: string; value: number }[]>(`/api/workspaces/${ws.id}/kpis`);
  const ctl = useLoad<any>(`/api/workspaces/${ws.id}/control`);
  const c = ctl.data;
  const ar = lang === "ar";
  return (
    <div>
      <PageTitle title={ar ? "اليوم" : "Today"} sub={ar ? `تاريخ العرض ${ws.as_of}` : `Demo date ${ws.as_of}. Figures are from the synthetic history.`} />
      <ErrorNote err={kpis.err || ctl.err} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {kpis.data ? kpis.data.map((k) => (
          <Stat key={k.id} label={t(k.label, lang)} value={fmt(k.value, k.format, lang)} tone={k.id.includes("overdue") || k.id.includes("disput") ? "danger" : k.id.includes("expiry") ? "warning" : undefined} />
        )) : [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-28" />)}
      </div>
      <div className="mt-6 grid gap-4 lg:grid-cols-3">
        {[
          { href: "inbox", n: c?.documents, label: ar ? "مستندات في الوارد" : "Documents read", cta: ar ? "رفع المستندات" : "Upload or load the demo inbox" },
          { href: "approvals", n: c?.pending_approvals, label: u("pending", lang), cta: ar ? "راجع ووافق" : "Review and approve" },
          { href: "exceptions", n: c ? Object.values(c.sets_by_state || {}).length && ((c.sets_by_state.exception || 0) + (c.sets_by_state.fix_proposed || 0)) : undefined, label: u("exceptions", lang), cta: ar ? "افتح الاستثناءات" : "Open exceptions" },
        ].map((x) => (
          <Link key={x.href} href={`/w/${ws.id}/${x.href}`} className="group">
            <Card className="lift p-5">
              <p className="num text-3xl font-semibold text-navy">{x.n ?? "–"}</p>
              <p className="mt-1 text-sm text-muted">{x.label}</p>
              <p className="mt-4 inline-flex items-center gap-1.5 text-[13px] font-medium text-accent">{x.cta}<ArrowRight className="size-3.5 transition-transform group-hover:translate-x-0.5 rtl:rotate-180" /></p>
            </Card>
          </Link>
        ))}
      </div>
      <TimeSaved />
      <Card className="mt-6">
        <CardHeader title={ar ? "ما تتحقق منه هذه الحزمة" : "What this pack checks"} sub={ar ? "القواعد من ملف الحزمة، وتنفذها الشيفرة" : "Rules come from the pack file; code runs them, not the model."} />
        <ul className="grid gap-x-8 gap-y-2 px-5 py-4 text-[13px] sm:grid-cols-2">
          {pack.checks.map((ch) => (
            <li key={ch.id} className="flex items-center gap-2"><span className={ch.severity === "block" ? "size-1.5 rounded-full bg-danger" : "size-1.5 rounded-full bg-warning"} />{t(ch.label, lang)}</li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
