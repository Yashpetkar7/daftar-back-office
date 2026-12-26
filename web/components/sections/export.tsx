"use client";
// Excel export button: downloads what the screen lists as an .xlsx file. The server writes who took the export into
// the audit log. Text from papers stays text in the file (never a formula).
import { Download } from "lucide-react";
import { useState } from "react";
import { API } from "@/lib/api";
import { useWs } from "@/components/workspace";
import { Button, useToast } from "@/components/ui";

export function ExportButton({ kind }: { kind: "exceptions" | "approvals" | "audit" }) {
  const { ws, user, lang } = useWs();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const ar = lang === "ar";
  async function go() {
    setBusy(true);
    try {
      const res = await fetch(`${API}/api/workspaces/${ws.id}/export/${kind}?lang=${lang}`, { headers: { "X-User-Id": user.id }, cache: "no-store" });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `export failed (${res.status})`);
      const blob = await res.blob();
      const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "")?.[1] || `daftar-${kind}.xlsx`;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      toast(ar ? "تم تنزيل ملف Excel" : "Excel file downloaded", "success");
    } catch (e: any) { toast(e.message, "danger"); } finally { setBusy(false); }
  }
  return <Button size="sm" onClick={go} loading={busy} icon={<Download className="size-4" />}>{ar ? "تصدير إلى Excel" : "Export to Excel"}</Button>;
}
