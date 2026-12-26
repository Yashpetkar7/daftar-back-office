"use client";
// The search box in the workspace header. Enter opens the search screen with the words typed.
import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useWs } from "@/components/workspace";

export function SearchBox() {
  const { ws, lang } = useWs();
  const router = useRouter();
  const [q, setQ] = useState("");
  const ar = lang === "ar";
  return (
    <form role="search" className="relative hidden sm:block" onSubmit={(e) => { e.preventDefault(); if (q.trim().length >= 2) router.push(`/w/${ws.id}/search?q=${encodeURIComponent(q.trim())}`); }}>
      <Search className="pointer-events-none absolute start-2.5 top-1/2 size-4 -translate-y-1/2 text-muted" />
      <input aria-label={ar ? "ابحث في كل شيء" : "Search everything"} value={q} onChange={(e) => setQ(e.target.value)}
        placeholder={ar ? "ابحث…" : "Search…"} className="h-8 w-44 rounded-md border border-border bg-surface ps-8 pe-2 text-[13px] focus:w-64 focus:outline-none focus:ring-2 focus:ring-accent/40 transition-[width]" />
    </form>
  );
}
