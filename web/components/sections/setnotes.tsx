"use client";
// Notes and owner on one problem order: who is handling it, by when, and what was said. Plain text only; notes are
// never sent anywhere, and every note and change of owner goes into the audit log.
import { MessageSquarePlus, UserCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useWs } from "@/components/workspace";
import { Button, Input, Label, Select, Skeleton, Textarea, useToast } from "@/components/ui";
import { useLoad } from "./common";

type Note = { id: string; author_name: string | null; author_role: string | null; text: string; created_at: string };
type Owner = { owner: string; owner_name: string | null; due_date: string | null; assigned_by_name: string | null; assigned_at: string } | null;

export function SetNotes({ setId }: { setId: string }) {
  const { ws, user, lang } = useWs();
  const ar = lang === "ar";
  const toast = useToast();
  const q = useLoad<{ notes: Note[]; owner: Owner }>(`/api/workspaces/${ws.id}/sets/${setId}/notes`);
  const [text, setText] = useState("");
  const [owner, setOwner] = useState("");
  const [due, setDue] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (q.data) { setOwner(q.data.owner?.owner || ""); setDue(q.data.owner?.due_date || ""); } }, [q.data]);

  async function saveOwner() {
    setBusy(true);
    try {
      await api(`/api/workspaces/${ws.id}/sets/${setId}/owner`, { method: "PUT", user: user.id, body: { owner: owner || null, due_date: owner && due ? due : null } });
      toast(ar ? "تم حفظ المسؤول" : owner ? "Owner saved" : "Owner removed", "success"); q.reload();
    } catch (e: any) { toast(e.message, "danger"); } finally { setBusy(false); }
  }
  async function addNote() {
    if (!text.trim()) return;
    setBusy(true);
    try {
      await api(`/api/workspaces/${ws.id}/sets/${setId}/notes`, { user: user.id, body: { text } });
      setText(""); q.reload();
    } catch (e: any) { toast(e.message, "danger"); } finally { setBusy(false); }
  }
  if (!q.data) return <Skeleton className="h-24" />;
  const changed = (q.data.owner?.owner || "") !== owner || (q.data.owner?.due_date || "") !== due;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-48 flex-1"><Label htmlFor={`own-${setId}`}>{ar ? "المسؤول" : "Owner"}</Label>
          <Select id={`own-${setId}`} value={owner} onChange={(e) => setOwner(e.target.value)}>
            <option value="">{ar ? "لا أحد بعد" : "Nobody yet"}</option>
            {ws.users.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </Select></div>
        <div><Label htmlFor={`due-${setId}`}>{ar ? "موعد الإنجاز" : "Due by"}</Label>
          <Input id={`due-${setId}`} type="date" value={due} disabled={!owner} onChange={(e) => setDue(e.target.value)} /></div>
        <Button size="sm" onClick={saveOwner} disabled={!changed} loading={busy} icon={<UserCheck className="size-4" />}>{ar ? "حفظ" : "Save owner"}</Button>
      </div>
      {q.data.owner && <p className="text-[12px] text-muted">{ar ? `أسنده ${q.data.owner.assigned_by_name || ""}` : `Given to ${q.data.owner.owner_name} by ${q.data.owner.assigned_by_name || "someone"}`}{q.data.owner.due_date ? (ar ? `، قبل ${q.data.owner.due_date}` : `, due ${q.data.owner.due_date}`) : ""}.</p>}
      <div>
        <Label htmlFor={`note-${setId}`}>{ar ? "أضف ملاحظة" : "Add a note"}</Label>
        <Textarea id={`note-${setId}`} rows={2} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)}
          placeholder={ar ? "مثلاً: اتصلت بالعميل، وافق على إشعار الدائن" : "For example: called the customer, they agree to the credit note"} />
        <div className="mt-2 flex items-center justify-between text-[12px] text-muted">
          <span>{ar ? "الملاحظات داخلية ولا تُرسل لأحد." : "Notes stay inside Daftar and are never sent."} {text.length}/2000</span>
          <Button size="sm" onClick={addNote} disabled={!text.trim()} loading={busy} icon={<MessageSquarePlus className="size-4" />}>{ar ? "أضف" : "Add note"}</Button>
        </div>
      </div>
      {q.data.notes.length > 0 ? (
        <ul className="space-y-2">{q.data.notes.map((n) => (
          <li key={n.id} className="rounded-md border border-border bg-surface-2 p-3 text-[13px]">
            <p className="whitespace-pre-wrap">{n.text}</p>
            <p className="mt-1 text-[11px] text-muted">{n.author_name || n.author_role} · {n.created_at.replace("T", " ").replace("Z", "")} UTC</p>
          </li>))}</ul>
      ) : <p className="text-[13px] text-muted">{ar ? "لا ملاحظات بعد." : "No notes yet."}</p>}
    </div>
  );
}
