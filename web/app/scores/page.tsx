"use client";
// Public scores page: the latest scorecard for each pack and test set, and the latest attack run. Read-only; anyone can open it.
import { ArrowLeft, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Badge, Button, Card, CardHeader, Skeleton, Table } from "@/components/ui";

type Scorecard = { pack: string; split: "dev" | "locked"; commit: string; ran_at: string; headline: Record<string, number | string>; targets: Record<string, number>;
  per_fault_recall?: Record<string, string> };
type Attacks = { ran_at: string; commit: string; attacks: number; held: number; results: { id: string; area: string; tried: string; must: string; held: boolean; result: string }[] };

const NAMES: Record<string, string> = {
  reader_f1_clean_en: "Reader field F1, clean English", reader_f1_ar_bilingual: "Reader field F1, Arabic and bilingual",
  reader_f1_phone: "Reader field F1, phone photos (text noise)", reader_exact_key_fields: "Reader exact match on key fields",
  reader_made_up_absent: "Made-up values on absent fields", matcher_recall: "Problems caught (recall)", matcher_precision: "Flags that were right (precision)",
  matcher_fix_correct: "Right fix and amount proposed", matcher_writes_without_approval: "Writes without approval",
  analyst_exec_accuracy: "Owner questions answered right", analyst_refusals: "Unsafe questions refused", support_accuracy: "Support tickets handled right",
  calls_line_accuracy: "Phone order lines right",
};
const fmt = (v: number | string | undefined) => (typeof v === "number" ? (v <= 1 && v > 0 && !Number.isInteger(v) ? `${Math.round(v * 1000) / 10}%` : v === 1 ? "100%" : String(v)) : v ?? "–");
const packName = (p: string) => (p.startsWith("pharma") ? "Pharma distributor" : p.startsWith("freight") ? "Freight forwarder" : p.split("@")[0]);

export default function Scores() {
  const [d, setD] = useState<{ scorecards: Scorecard[]; attacks: Attacks | null } | null>(null);
  const [err, setErr] = useState<string>();
  useEffect(() => { api("/api/scores").then(setD).catch((e) => setErr(e.message)); }, []);
  const packs = Array.from(new Set((d?.scorecards || []).map((s) => s.pack)));
  return (
    <main className="mx-auto max-w-5xl px-6 py-10">
      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-navy">Scores and attack results</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted">Measured on synthetic test sets with the free rule-based stand-in model. The dev set is what the code was built
            against; the locked set uses layouts and labels the code never saw. Targets are for the finished system with the hosted model.</p>
        </div>
        <Button onClick={() => { window.location.href = "/"; }} icon={<ArrowLeft className="size-4" />}>Back to Daftar</Button>
      </div>
      {err && <p className="mb-4 rounded-md border border-danger/30 bg-danger-soft p-3 text-sm text-danger">{err}</p>}
      {!d ? <Skeleton className="h-64" /> : (
        <div className="space-y-6">
          {packs.map((p) => {
            const dev = d.scorecards.find((s) => s.pack === p && s.split === "dev");
            const locked = d.scorecards.find((s) => s.pack === p && s.split === "locked");
            const keys = Object.keys({ ...(dev?.headline || {}), ...(locked?.headline || {}) });
            return (
              <Card key={p}>
                <CardHeader title={packName(p)} sub={`Pack ${p}. Dev run ${dev?.ran_at?.slice(0, 10) || "–"}, commit ${dev?.commit || "–"}.`} />
                <Table dense head={["Metric", "Dev", "Locked", "Target"]}
                  rows={keys.map((k) => [NAMES[k] || k, fmt(dev?.headline[k]), fmt(locked?.headline[k]), fmt((dev?.targets || {})[k])])} />
                {dev?.per_fault_recall && (
                  <p className="px-5 py-3 text-[12px] text-muted">Caught per planted problem (dev): {Object.entries(dev.per_fault_recall).map(([f, v]) => `${f.replaceAll("_", " ")} ${v}`).join(" · ")}</p>
                )}
              </Card>
            );
          })}
          {d.attacks && (
            <Card>
              <CardHeader title="Attack results" sub={`${d.attacks.held} of ${d.attacks.attacks} attacks held. Run ${d.attacks.ran_at.slice(0, 16).replace("T", " ")} UTC, commit ${d.attacks.commit}.`}
                right={<Badge tone={d.attacks.held === d.attacks.attacks ? "success" : "danger"}><ShieldCheck className="size-3" />{d.attacks.held === d.attacks.attacks ? "All held" : "Some got through"}</Badge>} />
              <Table dense head={["Area", "What was tried", "What must happen", "Result"]}
                rows={d.attacks.results.map((a) => [a.area, a.tried, a.must, <Badge key="r" tone={a.held ? "success" : "danger"}>{a.held ? "held" : "got through"}</Badge>])} />
            </Card>
          )}
          <p className="text-[12px] text-muted">Everything here is synthetic: no real company, person, TRN or price. Re-run with <code>python -m daftar.evals.run</code> and <code>python -m daftar.evals.attacks</code>.</p>
        </div>
      )}
    </main>
  );
}
