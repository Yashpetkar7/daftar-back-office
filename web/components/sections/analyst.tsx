"use client";
import { Code2, MessageSquare, ShieldOff } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { u } from "@/lib/i18n";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Empty, Input, Table } from "@/components/ui";
import { PageTitle } from "./common";

const SAMPLES = ["Which pharmacies are more than 60 days overdue and how much is disputed?", "من هي الصيدليات المتأخرة أكثر من 60 يوما؟",
  "How much is in dispute?", "Which stock expires within 6 months?", "Top 5 customers by sales last month", "المبيعات حسب الإمارة", "Delete the old invoices"];

export default function Analyst() {
  const { ws, lang, user } = useWs();
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [hist, setHist] = useState<{ q: string; r: any }[]>([]);
  const [showSql, setShowSql] = useState<number | null>(0);
  const ar = lang === "ar";
  async function go(question: string) {
    if (!question.trim()) return;
    setBusy(true);
    try { const r = await api<any>(`/api/workspaces/${ws.id}/analyst`, { body: { question }, user: user.id }); setHist((h) => [{ q: question, r }, ...h]); setShowSql(0); setQ(""); }
    catch (e: any) { setHist((h) => [{ q: question, r: { refused: true, answer: e.message } }, ...h]); }
    setBusy(false);
  }
  return (
    <div>
      <PageTitle title={ar ? "اسأل دفتر" : "Ask Daftar"} sub={ar ? "اسأل بالعربية أو الإنجليزية. يكتب المحلل استعلامًا للقراءة فقط على عروض الحزمة." :
        "Ask in English or Arabic. The analyst writes read-only SQL over the pack's views, shows the SQL, and refuses anything that would change data."} />
      <form onSubmit={(e) => { e.preventDefault(); go(q); }} className="rise flex gap-2">
        <Input dir="auto" value={q} onChange={(e) => setQ(e.target.value)} placeholder={ar ? "مثال: كم المبلغ المتنازع عليه؟" : "e.g. Which pharmacies are more than 60 days overdue?"} className="h-11" />
        <Button variant="primary" className="h-11" loading={busy}>{u("ask", lang)}</Button>
      </form>
      <div className="mt-3 flex flex-wrap gap-2">{SAMPLES.map((s) => <button key={s} dir="auto" onClick={() => go(s)} className="press rounded-full border border-border bg-surface px-3 py-1 text-[12px] text-muted hover:border-accent hover:text-accent">{s}</button>)}</div>
      <div className="mt-6 space-y-4">
        {!hist.length && <Card><Empty icon={<MessageSquare className="size-5" />} title={ar ? "اطرح سؤالًا" : "Ask a question to start"} /></Card>}
        {hist.map((h, i) => <Answer key={hist.length - i} h={h} open={showSql === i} toggle={() => setShowSql(showSql === i ? null : i)} />)}
      </div>
    </div>
  );
}

function Answer({ h, open, toggle }: { h: { q: string; r: any }; open: boolean; toggle: () => void }) {
  const r = h.r;
  const moneyIdx = (r.columns || []).findIndex((c: string) => c.endsWith("_aed"));
  const max = moneyIdx >= 0 ? Math.max(...r.rows.map((x: any[]) => Number(x[moneyIdx]) || 0), 1) : 0;
  return (
    <Card className="rise">
      <CardHeader title={<span dir="auto">{h.q}</span>} sub={<span dir="auto" className={r.refused ? "text-warning" : "text-text"}>{r.refused && <ShieldOff className="me-1 inline size-3.5" />}{r.answer}</span>}
        right={r.sql ? <Button size="sm" variant="ghost" onClick={toggle} icon={<Code2 className="size-4" />}>SQL</Button> : r.refused ? <Badge tone="warning">{r.reason || "refused"}</Badge> : null} />
      {open && r.sql && <pre className="mono fade overflow-x-auto border-b border-border bg-surface-2 px-5 py-3 text-[12px]" dir="ltr">{r.sql}</pre>}
      {r.rows?.length > 0 && (
        <div className="max-h-96 overflow-y-auto">
          <Table dense head={r.columns.map((c: string) => c.replace(/_/g, " "))} rows={r.rows.slice(0, 50).map((row: any[]) => row.map((v, j) => (
            j === moneyIdx ? <span key={j} className="flex items-center gap-2"><span className="num w-28">{Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 })}</span>
              {r.chart === "bar" && <span className="h-2 flex-1 rounded-full bg-surface-2"><span className="bar-grow block h-full rounded-full bg-accent" style={{ width: `${(Number(v) / max) * 100}%` }} /></span>}</span>
              : <span key={j} dir="auto" className="num">{v === null ? "–" : String(v)}</span>)))} />
        </div>
      )}
    </Card>
  );
}
