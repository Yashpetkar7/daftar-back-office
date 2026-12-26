"use client";
import { AlertTriangle, CheckCheck, Clock, FileCheck2, Gauge, Inbox, Languages, List, MessageSquare, Phone, Sun, Ticket, Circle, Layers, Sparkles, Wand2, Mail } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { WorkspaceProvider, useWs } from "@/components/workspace";
import { SearchBox } from "@/components/searchbox";
import { api, type Pack } from "@/lib/api";
import { t, u } from "@/lib/i18n";
import { Badge, Button, Select, Skeleton, cx, useToast } from "@/components/ui";

const ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  sun: Sun, inbox: Inbox, alert: AlertTriangle, check: CheckCheck, chat: MessageSquare, ticket: Ticket, phone: Phone, clock: Clock, gauge: Gauge, list: List, filecheck: FileCheck2, sparkles: Sparkles, wand: Wand2, mail: Mail,
};

function Shell({ children }: { children: React.ReactNode }) {
  const { ws, pack, lang, setLang, user, setUser, refresh, touch } = useWs();
  const path = usePathname();
  const toast = useToast();
  const [packs, setPacks] = useState<Pack[] | null>(null);
  const [switching, setSwitching] = useState(false);
  const [demoInfo, setDemoInfo] = useState<{ demo_mode: boolean; reset_minutes: number | null } | null>(null);
  const router = useRouter();
  useEffect(() => { api<{ demo_mode: boolean; reset_minutes: number | null }>("/api/demo").then(setDemoInfo).catch(() => setDemoInfo(null)); }, []);
  async function startOver() {
    try {
      const w = await api<{ id: string; name: string }>(`/api/workspaces/${ws.id}/demo/reset`, { method: "POST", user: user.id });
      try {
        const rec = JSON.parse(localStorage.getItem("daftar:recent") || "[]").filter((x: { id: string }) => x.id !== ws.id);
        localStorage.setItem("daftar:recent", JSON.stringify([{ id: w.id, name: w.name }, ...rec].slice(0, 5)));
      } catch { /* the list of recent workspaces is a convenience only */ }
      toast(lang === "ar" ? "بدأت مساحة عمل جديدة ببيانات تجريبية جديدة." : "Started a fresh workspace with fresh demo data.", "success");
      router.push(`/w/${w.id}/home`);
    } catch (e: any) { toast(e.message, "danger"); }
  }
  async function openSwitch() { setSwitching(true); setPacks(await api<Pack[]>("/api/packs")); }
  async function doSwitch(id: string) {
    try {
      await api(`/api/workspaces/${ws.id}/pack`, { body: { pack_id: id, seed_demo: true }, user: user.id });
      await refresh(); touch(); setSwitching(false);
      toast(lang === "ar" ? "تم تحميل الحزمة" : "Pack loaded with no code change", "success");
    } catch (e: any) { toast(e.message, "danger"); }
  }
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col border-e border-border bg-surface md:flex">
        <Link href="/" className="flex items-center gap-2.5 px-5 py-5">
          <span className="grid size-8 place-items-center rounded-md bg-navy text-[13px] font-semibold text-white">د</span>
          <span className="text-[15px] font-semibold text-navy">Daftar</span>
        </Link>
        <nav className="flex-1 space-y-0.5 px-3" aria-label="Main">
          {pack.menu.map((m) => {
            const Icon = ICONS[m.icon] || Circle;
            const href = `/w/${ws.id}/${m.id}`;
            const on = path === href;
            return (
              <Link key={m.id} href={href} aria-current={on ? "page" : undefined}
                className={cx("press flex items-center gap-2.5 rounded-md px-3 py-2 text-[14px]", on ? "bg-accent-soft font-medium text-accent" : "text-muted hover:bg-surface-2 hover:text-text")}>
                <Icon className="size-4" />{t(m.label, lang)}
              </Link>
            );
          })}
        </nav>
        <div className="space-y-3 border-t border-border p-4">
          <div>
            <p className="mb-1 text-[11px] font-medium uppercase tracking-wide text-muted">{u("actingAs", lang)}</p>
            <Select aria-label="Acting as" className="h-9 w-full text-[13px]" value={user.id} onChange={(e) => setUser(e.target.value)}>
              {ws.users.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
            </Select>
          </div>
          <p className="text-[11px] leading-relaxed text-muted">{u("synthetic", lang)}</p>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-border bg-surface/85 px-6 py-3 backdrop-blur">
          <div className="min-w-0 flex-1">
            <p className="truncate text-[15px] font-semibold">{ws.name}</p>
            <p className="truncate text-[12px] text-muted">{t(pack.banner, lang)}</p>
          </div>
          <SearchBox />
          {demoInfo?.demo_mode && (
            <span className="hidden rounded-md bg-warning-soft px-2 py-1 text-[12px] text-warning lg:inline">{lang === "ar" ? `عرض عام: تُحذف المساحة بعد ${demoInfo.reset_minutes} دقيقة` : `Public demo: deleted after ${demoInfo.reset_minutes} min`}</span>
          )}
          {demoInfo?.demo_mode && <Button size="sm" variant="ghost" onClick={startOver}>{lang === "ar" ? "ابدأ من جديد" : "Start over"}</Button>}
          <Badge tone="accent"><Layers className="size-3" />{t(pack.name, lang)} v{pack.version}</Badge>
          {user.role === "owner" && <Button size="sm" onClick={openSwitch}>{u("pack", lang)}</Button>}
          <Button size="sm" variant="ghost" onClick={() => setLang(lang === "en" ? "ar" : "en")} icon={<Languages className="size-4" />}>{lang === "en" ? "العربية" : "English"}</Button>
        </header>
        {switching && (
          <div className="fade border-b border-border bg-surface-2 px-6 py-3 text-[13px]">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-muted">{lang === "ar" ? "اختر حزمة:" : "Switch business pack:"}</span>
              {packs === null ? <Skeleton className="h-8 w-40" /> : packs.map((p) => (
                <Button key={p.id} size="sm" variant={p.id === pack.id ? "primary" : "secondary"} onClick={() => doSwitch(p.id)}>{t(p.name, lang)}</Button>
              ))}
              <span className="text-muted">{lang === "ar" ? "يحمّل التبديل أيضًا البيانات التجريبية للحزمة الجديدة." : "Switching also loads the new pack's demo data."}</span>
              <Button size="sm" variant="ghost" onClick={() => setSwitching(false)}>×</Button>
            </div>
          </div>
        )}
        <main key={pack.id} className="mx-auto w-full max-w-7xl flex-1 px-6 py-8">{children}</main>
      </div>
    </div>
  );
}

export default function Layout({ children }: { children: React.ReactNode }) {
  const { id } = useParams<{ id: string }>();
  return (
    <WorkspaceProvider id={id} fallback={(err) => (
      <div className="grid min-h-screen place-items-center p-6">
        {err ? <div className="max-w-md rounded-lg border border-danger/30 bg-danger-soft p-5 text-sm text-danger">{err} <Link href="/" className="ms-2 underline">Back to sign-up</Link></div>
          : <div className="w-80 space-y-3"><Skeleton className="h-8" /><Skeleton className="h-40" /></div>}
      </div>
    )}>
      <Shell>{children}</Shell>
    </WorkspaceProvider>
  );
}
