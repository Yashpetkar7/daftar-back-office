"use client";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, type Pack, type User, type Workspace } from "@/lib/api";
import type { Lang } from "@/lib/i18n";

type Ctx = { ws: Workspace; pack: Pack; lang: Lang; setLang: (l: Lang) => void; user: User; setUser: (id: string) => void; refresh: () => Promise<void>; bump: number; touch: () => void };
const WsCtx = createContext<Ctx | null>(null);
export const useWs = () => { const c = useContext(WsCtx); if (!c) throw new Error("useWs outside provider"); return c; };

export function WorkspaceProvider({ id, children, fallback }: { id: string; children: React.ReactNode; fallback: (err?: string) => React.ReactNode }) {
  const [ws, setWs] = useState<Workspace | null>(null);
  const [err, setErr] = useState<string>();
  const [lang, setLangS] = useState<Lang>("en");
  const [userId, setUserId] = useState<string>("");
  const [bump, setBump] = useState(0);
  const refresh = useCallback(async () => {
    try { setWs(await api<Workspace>(`/api/workspaces/${id}`)); setErr(undefined); } catch (e: any) { setErr(e.message); }
  }, [id]);
  useEffect(() => { refresh(); setLangS((localStorage.getItem("daftar:lang") as Lang) || "en"); setUserId(localStorage.getItem(`daftar:user:${id}`) || ""); }, [id, refresh]);
  useEffect(() => {
    document.documentElement.lang = lang; document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
  }, [lang]);
  useEffect(() => { if (ws) document.documentElement.style.setProperty("--accent", ws.pack.accent); }, [ws]);
  const value = useMemo(() => {
    if (!ws) return null;
    const user = ws.users.find((x) => x.id === userId) || ws.users.find((x) => x.role === "clerk") || ws.users[0];
    return {
      ws, pack: ws.pack, lang, user, refresh, bump, touch: () => setBump((b) => b + 1),
      setLang: (l: Lang) => { localStorage.setItem("daftar:lang", l); setLangS(l); },
      setUser: (uid: string) => { localStorage.setItem(`daftar:user:${id}`, uid); setUserId(uid); },
    } as Ctx;
  }, [ws, lang, userId, refresh, bump, id]);
  if (!value) return <>{fallback(err)}</>;
  return <WsCtx.Provider value={value}>{children}</WsCtx.Provider>;
}
