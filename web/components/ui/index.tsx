"use client";
// Base components. Pages are built only from these; every colour, radius and duration comes from tokens (globals.css).
import { Loader2, X } from "lucide-react";
import React, { createContext, useCallback, useContext, useEffect, useState } from "react";

const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md"; loading?: boolean; icon?: React.ReactNode };
export function Button({ variant = "secondary", size = "md", loading, icon, className, children, disabled, ...p }: BtnProps) {
  const v = {
    primary: "bg-accent text-white hover:brightness-110 shadow-sm",
    secondary: "bg-surface text-text border border-border hover:border-border-strong hover:bg-surface-2",
    ghost: "text-muted hover:text-text hover:bg-surface-2",
    danger: "bg-surface text-danger border border-danger/30 hover:bg-danger-soft",
  }[variant];
  const s = size === "sm" ? "h-8 px-3 text-[13px] gap-1.5" : "h-10 px-4 text-sm gap-2";
  return (
    <button {...p} disabled={disabled || loading} aria-busy={loading || undefined}
      className={cx("press inline-flex items-center justify-center rounded-md font-medium whitespace-nowrap disabled:opacity-50 disabled:cursor-not-allowed", v, s, className)}>
      {loading ? <Loader2 className="size-4 animate-spin" aria-hidden /> : icon}
      {children}
    </button>
  );
}

export function Card({ className, children, ...p }: React.HTMLAttributes<HTMLDivElement>) {
  return <div {...p} className={cx("rounded-lg border border-border bg-surface shadow-sm", className)}>{children}</div>;
}
export function CardHeader({ title, sub, right }: { title: React.ReactNode; sub?: React.ReactNode; right?: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
      <div><h2 className="text-[15px] font-semibold text-text">{title}</h2>{sub && <p className="mt-0.5 text-[13px] text-muted">{sub}</p>}</div>
      {right}
    </div>
  );
}

export function Badge({ tone = "neutral", children, className }: { tone?: "neutral" | "accent" | "success" | "warning" | "danger"; children: React.ReactNode; className?: string }) {
  const t = {
    neutral: "bg-surface-2 text-muted border-border", accent: "bg-accent-soft text-accent border-accent/20",
    success: "bg-success-soft text-success border-success/20", warning: "bg-warning-soft text-warning border-warning/25",
    danger: "bg-danger-soft text-danger border-danger/20",
  }[tone];
  return <span className={cx("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[12px] font-medium", t, className)}>{children}</span>;
}

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(function Input({ className, ...p }, ref) {
  return <input ref={ref} {...p} className={cx("press h-10 w-full rounded-md border border-border bg-surface px-3 text-sm text-text placeholder:text-muted/70 hover:border-border-strong focus:border-accent focus:outline-none", className)} />;
});
export function Textarea({ className, ...p }: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...p} className={cx("press w-full rounded-md border border-border bg-surface p-3 text-sm text-text placeholder:text-muted/70 hover:border-border-strong focus:border-accent focus:outline-none", className)} />;
}
export function Select({ className, children, ...p }: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...p} className={cx("press h-10 rounded-md border border-border bg-surface px-3 text-sm text-text hover:border-border-strong focus:border-accent focus:outline-none", className)}>{children}</select>;
}
export function Label({ children, htmlFor }: { children: React.ReactNode; htmlFor?: string }) {
  return <label htmlFor={htmlFor} className="mb-1.5 block text-[13px] font-medium text-text">{children}</label>;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("shimmer rounded-md", className)} aria-hidden />;
}
export function Empty({ icon, title, sub, action }: { icon?: React.ReactNode; title: string; sub?: string; action?: React.ReactNode }) {
  return (
    <div className="fade flex flex-col items-center justify-center gap-2 px-6 py-14 text-center">
      {icon && <div className="mb-1 grid size-11 place-items-center rounded-full bg-surface-2 text-muted">{icon}</div>}
      <p className="text-sm font-medium text-text">{title}</p>
      {sub && <p className="max-w-sm text-[13px] text-muted">{sub}</p>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function Table({ head, rows, dense, onRow, rowKey }: { head: React.ReactNode[]; rows: React.ReactNode[][]; dense?: boolean; onRow?: (i: number) => void; rowKey?: (i: number) => string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[13px]">
        <thead><tr className="border-b border-border text-start text-muted">{head.map((h, i) => <th key={i} className="px-4 py-2.5 text-start font-medium whitespace-nowrap">{h}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={rowKey ? rowKey(i) : i} onClick={onRow ? () => onRow(i) : undefined}
              className={cx("border-b border-border/70 last:border-0", onRow && "cursor-pointer hover:bg-surface-2 press")}>
              {r.map((c, j) => <td key={j} className={cx("px-4 align-top", dense ? "py-2" : "py-3")}>{c}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Confidence({ value }: { value: number }) {
  const tone = value >= 0.9 ? "bg-success" : value >= 0.7 ? "bg-warning" : "bg-danger";
  return (
    <span className="inline-flex items-center gap-1.5" title={`confidence ${Math.round(value * 100)}%`}>
      <span className="h-1.5 w-12 overflow-hidden rounded-full bg-surface-2"><span className={cx("bar-grow block h-full", tone)} style={{ width: `${Math.max(4, value * 100)}%` }} /></span>
      <span className="num text-[11px] text-muted">{Math.round(value * 100)}%</span>
    </span>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: React.ReactNode; hint?: string; tone?: "danger" | "warning" | "success" }) {
  const c = tone === "danger" ? "text-danger" : tone === "warning" ? "text-warning" : tone === "success" ? "text-success" : "text-text";
  return (
    <Card className="lift rise p-5">
      <p className="text-[13px] text-muted">{label}</p>
      <p className={cx("num mt-1.5 text-2xl font-semibold tracking-tight", c)}>{value}</p>
      {hint && <p className="mt-1 text-[12px] text-muted">{hint}</p>}
    </Card>
  );
}

export function Drawer({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: React.ReactNode; children: React.ReactNode; wide?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    if (open) window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40" role="dialog" aria-modal="true">
      <div className="fade absolute inset-0 bg-navy/30 backdrop-blur-[2px]" onClick={onClose} />
      <div className={cx("rise absolute inset-y-0 end-0 flex w-full flex-col bg-surface shadow-lg", wide ? "max-w-5xl" : "max-w-2xl")}>
        <div className="flex items-center justify-between border-b border-border px-6 py-4">
          <div className="text-[15px] font-semibold">{title}</div>
          <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close"><X className="size-4" /></Button>
        </div>
        <div className="flex-1 overflow-y-auto p-6">{children}</div>
      </div>
    </div>
  );
}

type ToastT = { id: number; text: string; tone: "success" | "danger" | "neutral" };
const ToastCtx = createContext<(text: string, tone?: ToastT["tone"]) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastT[]>([]);
  const push = useCallback((text: string, tone: ToastT["tone"] = "neutral") => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, text, tone }]);
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), 4200);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed bottom-5 end-5 z-50 flex w-96 max-w-[90vw] flex-col gap-2" aria-live="polite">
        {items.map((i) => (
          <div key={i.id} className={cx("rise pointer-events-auto rounded-md border px-4 py-3 text-sm shadow-md",
            i.tone === "success" ? "border-success/30 bg-success-soft text-success" : i.tone === "danger" ? "border-danger/30 bg-danger-soft text-danger" : "border-border bg-surface text-text")}>{i.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function Tabs({ tabs, value, onChange }: { tabs: { id: string; label: React.ReactNode }[]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="inline-flex rounded-md border border-border bg-surface-2 p-0.5" role="tablist">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={cx("press rounded-[5px] px-3 py-1.5 text-[13px] font-medium", value === t.id ? "bg-surface text-text shadow-sm" : "text-muted hover:text-text")}>{t.label}</button>
      ))}
    </div>
  );
}

export { cx };
