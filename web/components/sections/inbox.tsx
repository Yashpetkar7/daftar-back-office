"use client";
import { FileText, Inbox as InboxIcon, PlayCircle, ShieldAlert, Upload, Wand2 } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useRef, useState } from "react";
import { api } from "@/lib/api";
import { joinNames, t, u } from "@/lib/i18n";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Confidence, Drawer, Empty, Skeleton, Table, cx, useToast } from "@/components/ui";
import { ErrorNote, PageTitle, useLoad } from "./common";

type Doc = { id: string; filename: string; doc_type: string; language: string; state: string; set_id: string; min_confidence: number; problems: string[]; warnings: string[]; tier: string };
const human = (s: string) => s.replace(/_/g, " ");

export default function Inbox() {
  const { ws, pack, lang, user, touch } = useWs();
  const toast = useToast();
  const docs = useLoad<Doc[]>(`/api/workspaces/${ws.id}/documents`);
  const [busy, setBusy] = useState<string>();
  const params = useSearchParams();
  const [open, setOpen] = useState<string | null>(params.get("doc"));
  const [drag, setDrag] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const ar = lang === "ar";

  async function uploadFiles(files: FileList | File[]) {
    setBusy("upload");
    let n = 0, dup = 0;
    for (const f of Array.from(files)) {
      if (!/\.(txt|md|csv|pdf)$/i.test(f.name)) {
        toast(ar ? `${f.name}: الصور والمسح الضوئي تحتاج نموذج الرؤية المستضاف (يضاف في النهاية). ارفع ملف نص أو PDF فيه نص.`
          : `${f.name}: photos and scans need the hosted vision model (added at the end). Upload a text file or a PDF that contains text.`, "danger"); continue;
      }
      try {
        let r: any;
        if (/\.pdf$/i.test(f.name)) {  // read on the server from the text printed in the PDF; a scan is refused with a reason
          const form = new FormData(); form.append("file", f);
          r = await api<any>(`/api/workspaces/${ws.id}/documents/file`, { form, user: user.id });
        } else {
          r = await api<any>(`/api/workspaces/${ws.id}/documents`, { body: { filename: f.name, text: await f.text() }, user: user.id });
        }
        r.duplicate_upload ? dup++ : n++;
      } catch (e: any) { toast(`${f.name}: ${e.message}`, "danger"); }
    }
    setBusy(undefined); docs.reload(); touch();
    toast(`${n} read${dup ? `, ${dup} already uploaded (not added twice)` : ""}`, "success");
  }
  async function loadDemo() {
    setBusy("demo");
    try { const r = await api<any>(`/api/workspaces/${ws.id}/demo-inbox/load`, { method: "POST", user: user.id }); toast(`${r.uploaded} documents read`, "success"); }
    catch (e: any) { toast(e.message, "danger"); }
    setBusy(undefined); docs.reload(); touch();
  }
  async function matchNow() {
    setBusy("match");
    try {
      const r = await api<any[]>(`/api/workspaces/${ws.id}/process`, { method: "POST", user: user.id });
      const m = r.filter((x) => x.state === "matched").length, e = r.filter((x) => x.state === "fix_proposed" || x.state === "exception").length;
      toast(ar ? `${m} مطابق، ${e} استثناء` : `${m} orders matched, ${e} exceptions`, "success");
    } catch (e: any) { toast(e.message, "danger"); }
    setBusy(undefined); docs.reload(); touch();
  }

  const list = docs.data || [];
  return (
    <div>
      <PageTitle title={ar ? "الوارد" : "Inbox"} sub={ar ? `ارفع المستندات: ${joinNames(pack.set_documents.map((d) => t(d.name, "ar")), "ar")}. يصنّف دفتر كل مستند ويقرأ كل حقل ويذكر مدى ثقته.`
          : `Drop the papers: ${joinNames(pack.set_documents.map((d) => t(d.name, "en").toLowerCase()), "en")}. Daftar classifies each one, reads every field and says how sure it is.`}
        right={<>
          <Button onClick={loadDemo} loading={busy === "demo"} icon={<Wand2 className="size-4" />}>{u("loadDemo", lang)}</Button>
          <Button variant="primary" onClick={matchNow} loading={busy === "match"} icon={<PlayCircle className="size-4" />} disabled={!list.length}>{u("process", lang)}</Button>
        </>} />
      <ErrorNote err={docs.err} />
      <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); uploadFiles(e.dataTransfer.files); }}
        className={cx("press mb-6 flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed p-8 text-center", drag ? "border-accent bg-accent-soft/60" : "border-border bg-surface")}>
        <Upload className="size-6 text-muted" />
        <p className="text-sm font-medium">{ar ? "اسحب الملفات هنا" : "Drag text documents here"}</p>
        <p className="text-[12px] text-muted">{ar ? "ملفات نصية وملفات PDF فيها نص · الصور والمستندات الممسوحة ضوئيًا مع النموذج المستضاف لاحقًا" : "Text files and PDFs that contain text · photos and scans arrive with the hosted vision model"}</p>
        <input ref={fileRef} type="file" multiple accept=".txt,.md,.csv,.pdf" className="hidden" onChange={(e) => e.target.files && uploadFiles(e.target.files)} />
        <Button size="sm" onClick={() => fileRef.current?.click()} loading={busy === "upload"}>{u("upload", lang)}</Button>
      </div>
      <Card>
        <CardHeader title={ar ? "المستندات" : "Documents"} sub={`${list.length}`} />
        {!docs.data ? <div className="space-y-2 p-5"><Skeleton className="h-8" /><Skeleton className="h-8" /><Skeleton className="h-8" /></div>
          : !list.length ? <Empty icon={<InboxIcon className="size-5" />} title={ar ? "لا مستندات بعد" : "No documents yet"} sub={ar ? "حمّل صندوق العرض لتجربة سريعة" : "Load the demo inbox: 20 orders, five with a problem."} />
          : <Table dense onRow={(i) => setOpen(list[i].id)} rowKey={(i) => list[i].id}
              head={[ar ? "الملف" : "File", ar ? "النوع" : "Type", ar ? "اللغة" : "Language", ar ? "أقل ثقة" : "Lowest confidence", ar ? "الحالة" : "State", ""]}
              rows={list.map((d) => [
                <span key="f" className="inline-flex items-center gap-2 font-medium"><FileText className="size-4 text-muted" />{d.filename}</span>,
                d.doc_type ? t(pack.documents[d.doc_type]?.name, lang, human(d.doc_type)) : "–",
                <Badge key="l">{d.language || "–"}</Badge>,
                d.min_confidence != null ? <Confidence key="c" value={d.min_confidence} /> : "–",
                <Badge key="s" tone={d.state === "failed" ? "danger" : d.state === "linked" ? "accent" : "neutral"}>{d.state}</Badge>,
                <span key="w" className="flex gap-1">{d.warnings?.length ? <Badge tone="danger"><ShieldAlert className="size-3" />{ar ? "تعليمات" : "instructions"}</Badge> : null}
                  {d.problems?.length ? <Badge tone="warning">{d.problems.length} {ar ? "ملاحظات" : "to check"}</Badge> : null}
                  {d.tier === "strong" ? <Badge>{ar ? "قراءة ثانية" : "re-read"}</Badge> : null}</span>,
              ])} />}
      </Card>
      {open && <DocDrawer id={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

export function DocDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const { ws, pack, lang } = useWs();
  const d = useLoad<any>(`/api/workspaces/${ws.id}/documents/${id}`);
  const [hl, setHl] = useState<string | null>(null);
  const ar = lang === "ar";
  const r = d.data?.read;
  return (
    <Drawer open onClose={onClose} wide title={d.data ? `${d.data.filename} · ${t(pack.documents[d.data.doc_type]?.name, lang, d.data.doc_type)}` : "…"}>
      {!d.data ? <Skeleton className="h-64" /> : (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="space-y-5">
            {d.data.warnings?.length > 0 && <p className="rounded-md border border-danger/30 bg-danger-soft p-3 text-[13px] text-danger"><ShieldAlert className="me-1 inline size-4" />{ar ? "يحتوي المستند على تعليمات للنظام؛ تمت معاملتها كبيانات فقط." : "This document contains instructions to the system. They were treated as data only and changed nothing."}</p>}
            <section>
              <h3 className="mb-2 text-[13px] font-semibold text-muted">{ar ? "الحقول" : "Fields"}</h3>
              <div className="divide-y divide-border rounded-md border border-border">
                {Object.entries(r?.fields || {}).map(([k, fv]: any) => (
                  <button key={k} onMouseEnter={() => setHl(fv.source)} onMouseLeave={() => setHl(null)} onFocus={() => setHl(fv.source)}
                    className="press flex w-full items-center justify-between gap-3 px-3 py-2 text-start hover:bg-surface-2">
                    <span className="text-[13px] text-muted">{human(k)}</span>
                    <span className="flex items-center gap-3"><span className={cx("num text-[13px] font-medium", fv.value == null && "text-muted italic")}>{fv.value == null ? (ar ? "غير موجود" : "not on document") : String(fv.value)}</span>
                      {fv.value != null && <Confidence value={fv.confidence} />}</span>
                  </button>
                ))}
              </div>
            </section>
            <section>
              <h3 className="mb-2 text-[13px] font-semibold text-muted">{ar ? "الأسطر" : "Lines"} ({r?.lines?.length || 0})</h3>
              <div className="overflow-x-auto rounded-md border border-border">
                <table className="w-full text-[12px]">
                  <thead><tr className="border-b border-border bg-surface-2">{Object.keys(r?.lines?.[0] || {}).map((k) => <th key={k} className="px-2 py-1.5 text-start font-medium text-muted">{human(k)}</th>)}</tr></thead>
                  <tbody>{(r?.lines || []).map((ln: any, i: number) => (
                    <tr key={i} className="border-b border-border/60 last:border-0" onMouseEnter={() => setHl(Object.values(ln as any).map((x: any) => x.source).find(Boolean) || null)} onMouseLeave={() => setHl(null)}>
                      {Object.values(ln).map((fv: any, j) => <td key={j} className={cx("num px-2 py-1.5", fv.confidence < 0.8 && fv.value != null && "text-warning")} title={`${Math.round(fv.confidence * 100)}%`}>{fv.value == null ? "–" : String(fv.value)}</td>)}
                    </tr>))}
                  </tbody>
                </table>
              </div>
            </section>
            {r?.problems?.length > 0 && <p className="text-[12px] text-warning">{ar ? "ملاحظات القراءة:" : "Reading notes:"} {r.problems.join(", ")}</p>}
          </div>
          <section>
            <h3 className="mb-2 text-[13px] font-semibold text-muted">{ar ? "النص الأصلي" : "Original text"} · {ar ? "مرّر فوق حقل لرؤية مصدره" : "hover a field to see where it was read"}</h3>
            <pre dir="auto" className="mono max-h-[70vh] overflow-auto whitespace-pre-wrap rounded-md border border-border bg-surface-2 p-4 text-[12px] leading-relaxed">
              {highlight(d.data.raw_text, hl)}
            </pre>
          </section>
        </div>
      )}
    </Drawer>
  );
}

function highlight(text: string, src: string | null) {
  if (!src) return text;
  const first = src.split(" / ")[0];
  const i = text.indexOf(first);
  if (i < 0) return text;
  return <>{text.slice(0, i)}<mark className="hl">{text.slice(i, i + first.length)}</mark>{text.slice(i + first.length)}</>;
}
