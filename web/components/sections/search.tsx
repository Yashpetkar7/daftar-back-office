"use client";
// Search everywhere: orders, papers, customers, invoices, fixes, tickets and notes in this workspace. Matching ignores
// case, separators and Arabic letter forms. Each hit opens the screen it belongs to.
import { Search as SearchIcon } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Empty, Input, Skeleton } from "@/components/ui";
import { ErrorNote, PageTitle } from "./common";

type Hit = { kind: string; id: string; title: string; subtitle: string; match: string; screen: string; set_id?: string };
type Res = { query: string; total: number; groups: { group: string; more: boolean; hits: Hit[] }[] };
const GROUP: Record<string, { en: string; ar: string }> = {
  orders: { en: "Orders", ar: "الطلبات" }, papers: { en: "Papers", ar: "المستندات" }, customers: { en: "Customers", ar: "العملاء" },
  invoices: { en: "Invoices", ar: "الفواتير" }, fixes: { en: "Fixes", ar: "الإصلاحات" }, tickets: { en: "Tickets", ar: "التذاكر" }, notes: { en: "Notes", ar: "الملاحظات" } };

export function hitHref(ws: string, h: Hit): string {
  if (h.kind === "order") return `/w/${ws}/exceptions?open=${encodeURIComponent(h.id)}`;
  if ((h.kind === "note" || h.kind === "fix") && h.set_id) return `/w/${ws}/exceptions?open=${encodeURIComponent(h.set_id)}`;
  if (h.kind === "paper") return `/w/${ws}/inbox?doc=${encodeURIComponent(h.id)}`;
  return `/w/${ws}/${h.screen}`;
}

export default function Search() {
  const { ws, lang } = useWs();
  const ar = lang === "ar";
  const router = useRouter();
  const params = useSearchParams();
  const q0 = params.get("q") || "";
  const [q, setQ] = useState(q0);
  const [res, setRes] = useState<Res | null>(null);
  const [err, setErr] = useState<string>();
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setQ(q0);
    if (q0.trim().length < 2) { setRes(null); return; }
    let live = true;
    setBusy(true);
    api<Res>(`/api/workspaces/${ws.id}/search?q=${encodeURIComponent(q0)}`).then((r) => { if (live) { setRes(r); setErr(undefined); } })
      .catch((e) => live && setErr(e.message)).finally(() => live && setBusy(false));
    return () => { live = false; };
  }, [q0, ws.id]);
  return (
    <div>
      <PageTitle title={ar ? "البحث" : "Search"} sub={ar ? "رقم طلب أو فاتورة، اسم عميل أو ملف، أو كلمة من ملاحظة." : "An order or invoice number, a customer or file name, or a word from a note."} />
      <form className="mb-5 flex gap-2" onSubmit={(e) => { e.preventDefault(); router.replace(`/w/${ws.id}/search?q=${encodeURIComponent(q.trim())}`); }}>
        <Input aria-label={ar ? "ابحث" : "Search"} value={q} onChange={(e) => setQ(e.target.value)} placeholder={ar ? "مثلاً LPO-2612 أو الجزيرة" : "For example LPO-2612 or Al Jazeera"} autoFocus />
        <Button type="submit" variant="primary" icon={<SearchIcon className="size-4" />} disabled={q.trim().length < 2}>{ar ? "ابحث" : "Search"}</Button>
      </form>
      <ErrorNote err={err} />
      {busy && <Skeleton className="h-40" />}
      {!busy && res && (res.total === 0 ? <Card><Empty icon={<SearchIcon className="size-5" />} title={ar ? `لا نتائج لـ «${res.query}»` : `Nothing found for "${res.query}"`} /></Card> : (
        <div className="space-y-4">{res.groups.map((g) => (
          <Card key={g.group}>
            <CardHeader title={ar ? GROUP[g.group]?.ar : GROUP[g.group]?.en} sub={g.more ? (ar ? "أول 8 نتائج؛ دقّق البحث لرؤية غيرها" : "First 8 shown; narrow the search to see others") : undefined} />
            <ul className="divide-y divide-border">{g.hits.map((h) => (
              <li key={h.kind + h.id}><button className="flex w-full items-start justify-between gap-3 px-5 py-3 text-start hover:bg-surface-2 focus-visible:bg-surface-2"
                onClick={() => router.push(hitHref(ws.id, h))}>
                <span className="min-w-0"><span className="block truncate font-medium">{h.title}</span><span className="block truncate text-[12px] text-muted">{h.subtitle}</span></span>
                {h.match && h.match !== h.title && <Badge className="shrink-0">{h.match.slice(0, 40)}</Badge>}
              </button></li>))}</ul>
          </Card>))}</div>
      ))}
    </div>
  );
}
