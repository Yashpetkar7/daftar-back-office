"use client";
import { useState } from "react";
import { aed } from "@/lib/i18n";
import { useWs } from "@/components/workspace";
import { Badge, Card, Skeleton, Table } from "@/components/ui";
import { PageTitle, useLoad } from "./common";

export default function Stock() {
  const { ws, lang } = useWs();
  const [m, setM] = useState(Number(ws.settings.near_expiry_months ?? 6));
  const q = useLoad<any[]>(`/api/workspaces/${ws.id}/stock?months=${m}`, [m]);
  const ar = lang === "ar";
  return (
    <div>
      <PageTitle title={ar ? "مخزون قريب الانتهاء" : "Near-expiry stock"} sub={ar ? "تشغيلات تنتهي خلال الفترة المختارة" : "Batches on hand that expire within the window. Expired stock shows first."}
        right={<label className="flex items-center gap-3 text-[13px] text-muted">{ar ? "خلال" : "Within"} <input type="range" min={1} max={24} value={m} onChange={(e) => setM(Number(e.target.value))} className="accent-[var(--accent)]" /><span className="num w-16 font-medium text-text">{m} {ar ? "شهر" : "months"}</span></label>} />
      <Card>
        {!q.data ? <Skeleton className="m-5 h-40" /> : <Table dense head={[ar ? "الدواء" : "Medicine", ar ? "التشغيلة" : "Batch", ar ? "الانتهاء" : "Expiry", ar ? "الكمية" : "On hand", ar ? "القيمة" : "Value", ""]}
          rows={q.data.map((r) => [<span key="n" dir="auto">{ar ? r.product_name_ar : r.product_name_en}</span>, <span key="b" className="mono text-[12px]">{r.batch}</span>, r.expiry,
            <span key="q" className="num">{r.qty_on_hand}</span>, <span key="v" className="num">{aed(r.value_aed, lang)}</span>,
            <Badge key="s" tone={r.months_to_expiry < 0 ? "danger" : "warning"}>{r.months_to_expiry < 0 ? (ar ? "منتهي" : "expired") : `${r.months_to_expiry} mo`}</Badge>])} />}
      </Card>
    </div>
  );
}
