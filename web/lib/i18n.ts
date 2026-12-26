import type { I18n } from "./api";
export type Lang = "en" | "ar";

export const t = (v: I18n | undefined, lang: Lang, fallback = ""): string => (v && (v[lang] || v.en)) || fallback;

const UI: Record<string, I18n> = {
  signIn: { en: "Continue", ar: "متابعة" },
  approve: { en: "Approve", ar: "موافقة" }, reject: { en: "Reject", ar: "رفض" }, edit: { en: "Edit amount", ar: "تعديل المبلغ" },
  pending: { en: "Pending approvals", ar: "بانتظار الموافقة" }, exceptions: { en: "Exceptions", ar: "الاستثناءات" },
  matched: { en: "Matched", ar: "مطابق" }, upload: { en: "Upload documents", ar: "رفع المستندات" },
  loadDemo: { en: "Load the demo inbox", ar: "تحميل صندوق العرض" }, process: { en: "Match now", ar: "طابق الآن" },
  ask: { en: "Ask", ar: "اسأل" }, actingAs: { en: "Acting as", ar: "المستخدم" }, pack: { en: "Business pack", ar: "حزمة النشاط" },
  synthetic: { en: "Demo data: everything here is synthetic.", ar: "بيانات تجريبية: كل ما هنا مصطنع." },
  nothing: { en: "Nothing here yet.", ar: "لا شيء هنا بعد." }, reason: { en: "Reason", ar: "السبب" },
  needsReview: { en: "Check the reading first", ar: "تحقق من القراءة أولًا" }, amount: { en: "Amount", ar: "المبلغ" },
};
export const u = (k: keyof typeof UI | string, lang: Lang) => t(UI[k], lang, String(k));

export const aed = (v: unknown, lang: Lang = "en") => {
  const n = typeof v === "string" ? parseFloat(v) : (v as number);
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  return new Intl.NumberFormat(lang === "ar" ? "ar-AE" : "en-AE", { style: "currency", currency: "AED", maximumFractionDigits: 2 }).format(n);
};
export const fmt = (v: unknown, format: string, lang: Lang) => {
  if (v === null || v === undefined) return "–";
  if (format === "aed") return aed(v, lang);
  if (format === "days") return `${v} ${lang === "ar" ? "يوم" : "days"}`;
  if (format === "percent") return `${Math.round(Number(v) * 100)}%`;
  return String(v);
};


/** "a, b and c" in English, "أ وب وج" in Arabic: the names of the documents a set needs, for screen text. */
export function joinNames(names: string[], lang: "en" | "ar"): string {
  if (names.length <= 1) return names.join("");
  if (lang === "ar") return names.join(" و");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}
