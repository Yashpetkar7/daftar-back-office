"use client";
// Build your own pack: upload a few sample papers of a business, get a drafted pack (documents, fields, link,
// checks), see it tried on the same papers, edit the pack text and check it again, and save it (owner only) so it
// can be picked at sign-up or in the pack switch. Every button calls the API.
import { FileUp, Wand2 } from "lucide-react";
import { useRef, useState } from "react";
import { api } from "@/lib/api";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Empty, Input, Label, Skeleton, Table, useToast } from "@/components/ui";
import { ErrorNote, PageTitle, useLoad } from "./common";

type Draft = {
  id: string; pack_id: string; business_name: string; yaml: string; state: "draft" | "saved"; samples: string[]; created_at: string;
  report: {
    valid: boolean; errors: string[]; guesses: string[]; notes: string[];
    summary?: { documents: { id: string; name: string; fields: { name: string; type: string; label: string[] }[]; line_fields: { name: string; type: string; label: string[] }[] }[];
      link_by: string; line_key: string; set: string[]; roles: Record<string, string | null>; checks: { id: string; type: string; label: string }[] };
    dry_run?: { samples: { filename: string; doc_type: string | null; fields_read: number; fields_in_pack: number; lines_read: number; problems: string[] }[];
      set_complete: boolean; missing: string[]; checks: { check_id: string; passed: boolean; unknown: boolean; detail: string | null }[] };
  };
};

export default function PackBuilder() {
  const { ws, lang, user } = useWs();
  const ar = lang === "ar";
  const drafts = useLoad<Draft[]>(`/api/workspaces/${ws.id}/packbuilder/drafts`);
  const [name, setName] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [err, setErr] = useState<string>();
  const input = useRef<HTMLInputElement>(null);
  const toast = useToast();

  async function draft() {
    setBusy(true); setErr(undefined);
    try {
      const form = new FormData();
      form.append("business_name", name.trim());
      files.forEach((f) => form.append("files", f));
      const d = await api<Draft>(`/api/workspaces/${ws.id}/packbuilder/draft`, { method: "POST", user: user.id, form });
      toast(d.report.valid ? (ar ? "الحزمة المسودة جاهزة للمراجعة." : "Drafted pack is ready to review.") : (ar ? "المسودة تحتاج تعديلات قبل الحفظ." : "The draft needs changes before it can be saved."),
        d.report.valid ? "success" : "neutral");
      setFiles([]); if (input.current) input.current.value = "";
      await drafts.reload(); setOpen(d.id);
    } catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  }

  const current = (drafts.data || []).find((d) => d.id === open) || null;
  return (
    <div>
      <PageTitle title={ar ? "ابنِ حزمتك" : "Build your own pack"}
        sub={ar ? "ارفع أوراقًا نموذجية لنشاطك (أمر شراء، إشعار تسليم، فاتورة...). يقترح دفتر حزمة ويجربها على الأوراق نفسها. المالك وحده يحفظها."
          : "Upload sample papers of a business (an order, a delivery note, an invoice...). Daftar drafts a pack and tries it on the same papers. Only the owner can save it."} />
      <Card className="mb-6">
        <CardHeader title={ar ? "أوراق نموذجية" : "Sample papers"} sub={ar ? "حتى 8 ملفات نصية أو PDF فيه نص. تبقى الأوراق في هذه المساحة." : "Up to 8 text files or PDFs with text. The papers stay in this workspace."} />
        <div className="grid gap-4 px-5 pb-5 sm:grid-cols-[1fr_auto] sm:items-end">
          <div className="space-y-3">
            <div><Label htmlFor="bn">{ar ? "اسم النشاط" : "Business name"}</Label>
              <Input id="bn" value={name} onChange={(e) => setName(e.target.value)} placeholder={ar ? "مثال: الواحة لمواد البناء" : "e.g. Oasis Building Supplies"} /></div>
            <div><Label htmlFor="sf">{ar ? "الملفات" : "Files"}</Label>
              <input id="sf" ref={input} type="file" multiple accept=".txt,.md,.csv,.pdf" className="block w-full text-[13px]"
                onChange={(e) => setFiles(Array.from(e.target.files || []).slice(0, 8))} />
              {files.length > 0 && <p className="mt-1 text-[12px] text-muted">{files.map((f) => f.name).join(", ")}</p>}</div>
          </div>
          <Button variant="primary" loading={busy} disabled={!name.trim() || !files.length} onClick={draft} icon={<Wand2 className="size-4" />}>
            {ar ? "اقترح الحزمة" : "Draft the pack"}</Button>
        </div>
        <ErrorNote err={err} />
        <p className="px-5 pb-4 text-[12px] text-muted">{ar ? "اليوم تُقترح الحزمة بقواعد مجانية؛ لاحقًا يجيب النموذج المستضاف عن المهمة نفسها، وتبقى الفحوص والحفظ في الكود."
          : "Today a free rule-based stand-in drafts the pack; later the hosted model answers the same task, and the checks and the save stay in code."}</p>
      </Card>
      <ErrorNote err={drafts.err} />
      {!drafts.data ? <Skeleton className="h-24" /> : !drafts.data.length ? (
        <Card><Empty icon={<FileUp className="size-5" />} title={ar ? "لا مسودات بعد" : "No drafts yet"} sub={ar ? "ارفع ورقتين أو ثلاثًا من صفقة واحدة للبدء." : "Upload two or three papers of one deal to start."} /></Card>
      ) : (
        <Card className="mb-6">
          <CardHeader title={ar ? "المسودات" : "Drafts"} />
          <Table head={[ar ? "النشاط" : "Business", ar ? "الأوراق" : "Papers", ar ? "الفحص" : "Pack check", ar ? "الحالة" : "State"]}
            onRow={(i) => setOpen(drafts.data![i].id)} rowKey={(i) => drafts.data![i].id}
            rows={drafts.data.map((d) => [<span key="n" dir="auto">{d.business_name}</span>, d.samples.length,
              <Badge key="v" tone={d.report.valid ? "success" : "danger"}>{d.report.valid ? (ar ? "سليمة" : "Passes") : (ar ? "فيها أخطاء" : "Has errors")}</Badge>,
              <Badge key="s" tone={d.state === "saved" ? "success" : "warning"}>{d.state === "saved" ? (ar ? "محفوظة كحزمة" : "Saved as a pack") : (ar ? "مسودة" : "Draft")}</Badge>])} />
        </Card>
      )}
      {current && <DraftView d={current} onChanged={drafts.reload} />}
    </div>
  );
}

function DraftView({ d, onChanged }: { d: Draft; onChanged: () => void }) {
  const { ws, lang, user } = useWs();
  const ar = lang === "ar";
  const [text, setText] = useState(d.yaml);
  const [busy, setBusy] = useState<string | null>(null);
  const toast = useToast();
  const r = d.report, sm = r.summary, dr = r.dry_run;

  async function call(kind: "check" | "save") {
    setBusy(kind);
    try {
      const out = await api<Draft>(`/api/workspaces/${ws.id}/packbuilder/drafts/${d.id}/${kind}`, { method: "POST", user: user.id, body: kind === "check" ? { yaml: text } : undefined });
      toast(kind === "save" ? (ar ? "حُفظت الحزمة: تظهر الآن عند التسجيل وفي تبديل الحزمة." : "Pack saved: it now shows at sign-up and in the pack switch.")
        : out.report.valid ? (ar ? "الحزمة سليمة." : "The pack passes the check.") : (ar ? "ما زالت فيها أخطاء." : "Still has errors."), out.report.valid ? "success" : "neutral");
      onChanged();
    } catch (e: any) { toast(e.message, "danger"); } finally { setBusy(null); }
  }
  function download() {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/yaml" }));
    a.download = `${d.pack_id}.yaml`; a.click(); URL.revokeObjectURL(a.href);
  }

  return (
    <div className="space-y-6">
      {(r.guesses.length > 0 || r.notes.length > 0) && (
        <Card className="p-5">
          <p className="mb-2 text-sm font-medium">{ar ? "ما يحتاج تأكيدًا" : "What a person should confirm"}</p>
          <ul className="list-disc space-y-1 ps-5 text-[13px]">{[...r.guesses, ...r.notes].map((g, i) => <li key={i} dir="auto">{g}</li>)}</ul>
        </Card>
      )}
      {!r.valid && (
        <Card className="p-5"><p className="mb-2 text-sm font-medium text-danger">{ar ? "لا تجتاز الحزمة فحص المخطط بعد" : "The pack does not pass the schema check yet"}</p>
          <ul className="list-disc space-y-1 ps-5 text-[12px]">{r.errors.map((e, i) => <li key={i} className="mono">{e}</li>)}</ul></Card>
      )}
      {sm && (
        <Card>
          <CardHeader title={ar ? "ما وجده دفتر" : "What Daftar found"}
            sub={ar ? `يربط الأوراق بـ ${sm.link_by}، ويطابق الأسطر بـ ${sm.line_key}` : `Links papers by ${sm.link_by} and matches lines by ${sm.line_key}`} />
          <div className="space-y-4 px-5 pb-5">
            {sm.documents.map((doc) => (
              <div key={doc.id}>
                <p className="text-[13px] font-medium">{doc.name} <span className="text-muted">({Object.entries(sm.roles).filter(([, v]) => v === doc.id).map(([k]) => k).join(", ") || (ar ? "بلا دور" : "no role")})</span></p>
                <p className="text-[12px] text-muted">{doc.fields.map((f) => `${f.label[0] || f.name}: ${f.type}`).join(" · ")}</p>
                {doc.line_fields.length > 0 && <p className="text-[12px] text-muted">{ar ? "الأسطر: " : "Lines: "}{doc.line_fields.map((f) => `${f.label[0] || f.name}: ${f.type}`).join(" · ")}</p>}
              </div>
            ))}
            <p className="text-[13px]">{ar ? "الفحوص: " : "Checks: "}{sm.checks.map((c) => c.label).join("; ") || "–"}</p>
          </div>
        </Card>
      )}
      {dr && (
        <Card>
          <CardHeader title={ar ? "تجربة على الأوراق نفسها" : "Tried on the same papers"} sub={dr.set_complete ? (ar ? "الأوراق كوّنت مجموعة كاملة" : "The papers made one complete set") : (ar ? `المجموعة ناقصة: ${dr.missing.join(", ")}` : `The set is not complete: missing ${dr.missing.join(", ") || "papers"}`)} />
          <Table dense head={[ar ? "الملف" : "File", ar ? "النوع" : "Read as", ar ? "حقول مقروءة" : "Fields read", ar ? "أسطر" : "Lines"]}
            rows={dr.samples.map((s) => [<span key="f" className="mono text-[12px]">{s.filename}</span>, s.doc_type || (ar ? "غير معروف" : "unknown"), `${s.fields_read} / ${s.fields_in_pack}`, s.lines_read])} />
          {dr.checks.length > 0 && (
            <ul className="space-y-1 px-5 py-4 text-[13px]">{dr.checks.map((c, i) => (
              <li key={i}><Badge tone={c.unknown ? "warning" : c.passed ? "success" : "danger"}>{c.unknown ? (ar ? "تعذر" : "could not check") : c.passed ? (ar ? "سليم" : "passed") : (ar ? "فشل" : "failed")}</Badge>
                <span className="ms-2 mono text-[12px]">{c.check_id}</span>{c.detail && <span className="ms-2 text-muted">{c.detail}</span>}</li>))}</ul>
          )}
        </Card>
      )}
      <Card>
        <CardHeader title={ar ? "نص الحزمة" : "Pack text"} sub={ar ? "عدّل ما يلزم ثم افحص مجددًا. لا تغيّر meta.id." : "Edit what needs changing, then check again. Keep meta.id as it is."} />
        <div className="space-y-3 px-5 pb-5">
          <textarea aria-label={ar ? "نص الحزمة" : "Pack text"} value={text} onChange={(e) => setText(e.target.value)} disabled={d.state === "saved"}
            className="mono h-80 w-full rounded-md border border-border bg-surface p-3 text-[12px]" dir="ltr" spellCheck={false} />
          <div className="flex flex-wrap gap-2">
            <Button loading={busy === "check"} disabled={!!busy || d.state === "saved"} onClick={() => call("check")}>{ar ? "افحص مجددًا" : "Check again"}</Button>
            <Button onClick={download}>{ar ? "نزّل الملف" : "Download the file"}</Button>
            {user.role === "owner" ? (
              <Button variant="primary" loading={busy === "save"} disabled={!!busy || !r.valid || d.state === "saved" || text !== d.yaml} onClick={() => call("save")}>
                {ar ? "احفظ كحزمة" : "Save as a pack"}</Button>
            ) : <span className="self-center text-[12px] text-muted">{ar ? "المالك وحده يحفظ الحزمة." : "Only the owner can save the pack."}</span>}
            {text !== d.yaml && <span className="self-center text-[12px] text-warning">{ar ? "افحص التعديلات قبل الحفظ." : "Check your edits before saving."}</span>}
          </div>
        </div>
      </Card>
    </div>
  );
}
