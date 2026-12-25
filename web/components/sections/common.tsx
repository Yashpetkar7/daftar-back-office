"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useWs } from "@/components/workspace";

export function useLoad<T>(path: string | null, deps: unknown[] = []) {
  const { bump } = useWs();
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState<string>();
  const load = useCallback(async () => {
    if (!path) return;
    try { setData(await api<T>(path)); setErr(undefined); } catch (e: any) { setErr(e.message); }
  }, [path]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [load, bump, ...deps]);
  return { data, err, reload: load, setData };
}

export function PageTitle({ title, sub, right }: { title: string; sub?: string; right?: React.ReactNode }) {
  return (
    <div className="rise mb-6 flex flex-wrap items-end justify-between gap-4">
      <div><h1 className="text-2xl font-semibold tracking-tight text-navy">{title}</h1>{sub && <p className="mt-1 max-w-2xl text-sm text-muted">{sub}</p>}</div>
      {right && <div className="flex flex-wrap gap-2">{right}</div>}
    </div>
  );
}

export function ErrorNote({ err }: { err?: string }) {
  return err ? <p className="mb-4 rounded-md border border-danger/30 bg-danger-soft p-3 text-sm text-danger">{err}</p> : null;
}
