"use client";
// Tamper check for the audit log: every entry is sealed into a hash chain when it is written. The check walks the
// chain and names the first entry that was changed, removed or added afterwards. Copy the latest seal and keep it
// somewhere else; pasting it later shows whether even the newest entries were rewritten.
import { Copy, ShieldAlert, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { useWs } from "@/components/workspace";
import { Badge, Button, Card, CardHeader, Input, Label, useToast } from "@/components/ui";

type Check = { ok: boolean; entries: number; sealed: number; older_unsealed: number; problem_count: number; head_hash: string;
  problems: { seq: number; problem: "changed" | "removed" | "added"; text: string }[]; matches_saved_head?: boolean; saved_head_is_latest?: boolean };
const AR: Record<string, string> = { changed: "عُدّل هذا السجل بعد كتابته", removed: "حُذف سجل أو استُبدل", added: "أُضيف هذا السجل من خارج دفتر" };

export function AuditCheck() {
  const { ws, lang } = useWs();
  const ar = lang === "ar";
  const toast = useToast();
  const [r, setR] = useState<Check | null>(null);
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  const validSaved = /^[0-9a-fA-F]{64}$/.test(saved.trim());
  async function run() {
    setBusy(true);
    try { setR(await api<Check>(`/api/workspaces/${ws.id}/audit/check${validSaved ? `?saved_head=${saved.trim()}` : ""}`)); }
    catch (e: any) { toast(e.message, "danger"); } finally { setBusy(false); }
  }
  async function copy() {
    if (!r) return;
    try { await navigator.clipboard.writeText(r.head_hash); toast(ar ? "نُسخ الختم" : "Seal copied", "success"); }
    catch { toast(ar ? "تعذر النسخ؛ حدد النص وانسخه" : "Couldn't copy; select the text and copy it", "danger"); }
  }
  return (
    <Card className="mb-4">
      <CardHeader title={ar ? "فحص التلاعب" : "Tamper check"}
        sub={ar ? "كل سجل مختوم بسلسلة تجزئة عند كتابته. الفحص يكشف أي تعديل لاحق ولا يمنعه."
          : "Each entry is sealed into a hash chain when it is written. The check shows any later change; it can't prevent one."}
        right={<Button size="sm" variant="primary" onClick={run} loading={busy}>{ar ? "افحص السجل" : "Check the log"}</Button>} />
      <div className="space-y-3 px-5 pb-5 text-[13px]">
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-64 flex-1"><Label htmlFor="saved-head">{ar ? "ختم حفظته سابقاً (اختياري)" : "A seal you saved earlier (optional)"}</Label>
            <Input id="saved-head" className="mono" value={saved} onChange={(e) => setSaved(e.target.value)} placeholder="64 hex characters" /></div>
          {saved && !validSaved && <span className="text-[12px] text-danger">{ar ? "64 حرفاً من 0-9 و a-f" : "Needs 64 characters, 0-9 and a-f"}</span>}
        </div>
        {r && (
          <div className="space-y-2">
            <p className="flex flex-wrap items-center gap-2">
              {r.ok ? <Badge tone="success"><ShieldCheck className="size-3" />{ar ? "السجل سليم" : "Nothing changed"}</Badge>
                : <Badge tone="danger"><ShieldAlert className="size-3" />{ar ? `${r.problem_count} مشكلة` : `${r.problem_count} problem${r.problem_count === 1 ? "" : "s"}`}</Badge>}
              <span className="text-muted">{ar ? `${r.sealed} من ${r.entries} سجل مختوم` : `${r.sealed} of ${r.entries} entries sealed`}{r.older_unsealed ? (ar ? `، ${r.older_unsealed} أقدم من الختم` : `; ${r.older_unsealed} older than sealing`) : ""}.</span>
            </p>
            {r.matches_saved_head === false && <p className="text-danger">{ar ? "الختم المحفوظ غير موجود في السلسلة: أُعيدت كتابة السجل منذ حفظه." : "Your saved seal is not in the chain: the log was rewritten since you saved it."}</p>}
            {r.matches_saved_head && !r.saved_head_is_latest && <p className="text-muted">{ar ? "الختم المحفوظ موجود؛ أُضيفت سجلات جديدة بعده." : "Your saved seal is in the chain; newer entries were added after it."}</p>}
            {r.problems.length > 0 && <ul className="space-y-1">{r.problems.map((p, i) => <li key={i} className="text-danger">#{p.seq}: {ar ? AR[p.problem] : p.text}</li>)}</ul>}
            <div className="flex flex-wrap items-center gap-2"><span className="text-muted">{ar ? "آخر ختم:" : "Latest seal:"}</span>
              <code className="mono break-all rounded bg-surface-2 px-2 py-1 text-[11px]">{r.head_hash}</code>
              <Button size="sm" variant="ghost" onClick={copy} icon={<Copy className="size-4" />}>{ar ? "انسخ" : "Copy"}</Button></div>
          </div>
        )}
      </div>
    </Card>
  );
}
