"use client";
import { ArrowLeft, ArrowRight, Building2, Check, FlaskConical, Pill, Ship, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, type Pack, type Workspace } from "@/lib/api";
import { t } from "@/lib/i18n";
import { Badge, Button, Card, Input, Label, Select, Skeleton, cx, useToast } from "@/components/ui";

type Answer = string | number | boolean | string[];

export default function SignUp() {
  const router = useRouter();
  const toast = useToast();
  const [packs, setPacks] = useState<Pack[] | null>(null);
  const [err, setErr] = useState<string>();
  const [step, setStep] = useState(1);
  const [name, setName] = useState("Demo Medical Distribution");
  const [nameEdited, setNameEdited] = useState(false);
  const [packId, setPackId] = useState<string>("");
  const [other, setOther] = useState("");
  const [answers, setAnswers] = useState<Record<string, Answer>>({});
  const [busy, setBusy] = useState(false);
  const [recent, setRecent] = useState<{ id: string; name: string }[]>([]);
  const [demoInfo, setDemoInfo] = useState<{ demo_mode: boolean; reset_minutes: number | null } | null>(null);
  useEffect(() => { api<{ demo_mode: boolean; reset_minutes: number | null }>("/api/demo").then(setDemoInfo).catch(() => setDemoInfo(null)); }, []);

  useEffect(() => {
    api<Pack[]>("/api/packs").then((p) => { setPacks(p); if (p[0]) setPackId(p[0].id); }).catch((e) => setErr(e.message));
    setRecent(JSON.parse(localStorage.getItem("daftar:recent") || "[]"));
  }, []);
  const pack = packs?.find((p) => p.id === packId);
  useEffect(() => {
    if (!pack) return;
    const d: Record<string, Answer> = {};
    pack.onboarding.forEach((q) => { d[q.id] = q.default as Answer; });
    setAnswers(d);
    if (!nameEdited) setName(`Demo ${t(pack.name, "en")}`);  // until a person types a name, it follows the business picked
  }, [pack]); // eslint-disable-line react-hooks/exhaustive-deps

  async function create(start?: { packId: string; section: string; name: string }) {
    const use = start ? packs?.find((p) => p.id === start.packId) : pack;
    if (!use) return;
    setBusy(true);
    try {
      const w = await api<Workspace>("/api/workspaces", { body: { name: start ? start.name : name, pack_id: use.id, answers: start ? {} : answers, seed_demo: true } });
      const r = [{ id: w.id, name: w.name }, ...recent.filter((x) => x.id !== w.id)].slice(0, 5);
      localStorage.setItem("daftar:recent", JSON.stringify(r));
      router.push(`/w/${w.id}/${start ? start.section : "home"}`);
    } catch (e: any) { toast(e.message, "danger"); setBusy(false); }
  }

  const icon = (id: string) => (id.includes("pharma") ? <Pill className="size-5" /> : id.includes("freight") ? <Ship className="size-5" /> : <Building2 className="size-5" />);

  return (
    <main className="min-h-screen">
      <div className="mx-auto grid max-w-6xl gap-10 px-6 py-14 lg:grid-cols-[1.05fr_1fr] lg:py-20">
        <section className="rise flex flex-col justify-center">
          <div className="mb-5 inline-flex w-fit items-center gap-2 rounded-full border border-border bg-surface px-3 py-1 text-[12px] text-muted">
            <Sparkles className="size-3.5 text-accent" /> Capstone MVP · synthetic data only
          </div>
          <h1 className="text-4xl font-semibold tracking-tight text-navy sm:text-5xl">Daftar <span className="text-muted">دفتر</span></h1>
          <p className="mt-4 max-w-lg text-lg text-muted">One AI back office for distributors that sell on credit. Tell it what business you run and it reshapes itself:
            the documents it reads, the checks it runs, the words it uses.</p>
          <ul className="mt-8 space-y-3 text-[15px]">
            {["Reads your trade's papers in English and Arabic: orders, delivery notes, bookings, bills of lading, invoices",
              "Checks them against each other with your trade's rules, in code",
              "Proposes credit notes, corrections and returns; a person approves every write", "Answers the owner's questions with read-only SQL"].map((x) => (
              <li key={x} className="flex items-start gap-3"><span className="mt-0.5 grid size-5 place-items-center rounded-full bg-accent-soft text-accent"><Check className="size-3" /></span>{x}</li>
            ))}
          </ul>
          <div className="mt-6 flex flex-wrap items-center gap-3 text-[13px]">
            <Button size="sm" variant="ghost" onClick={() => router.push("/scores")}>See the scores and attack results</Button>
            {demoInfo?.demo_mode && <span className="rounded-md bg-warning-soft px-2 py-1 text-warning">Public demo: workspaces are deleted after {demoInfo.reset_minutes} minutes. Upload no real papers.</span>}
          </div>
          {recent.length > 0 && (
            <div className="mt-10">
              <p className="mb-2 text-[13px] text-muted">Continue a workspace</p>
              <div className="flex flex-wrap gap-2">
                {recent.map((r) => <Button key={r.id} size="sm" onClick={() => router.push(`/w/${r.id}/home`)}>{r.name}</Button>)}
              </div>
            </div>
          )}
        </section>

        <Card className="rise self-center p-6 shadow-md sm:p-8">
          <div className="mb-6 flex items-center gap-2 text-[13px] text-muted">
            {[1, 2].map((s) => <span key={s} className={cx("h-1.5 flex-1 rounded-full", step >= s ? "bg-accent" : "bg-surface-2")} />)}
          </div>
          {err && <p className="rounded-md bg-danger-soft p-3 text-sm text-danger">{err}</p>}
          {!packs && !err && <div className="space-y-3"><Skeleton className="h-10" /><Skeleton className="h-24" /><Skeleton className="h-24" /></div>}

          {packs && step === 1 && (
            <div className="fade space-y-5">
              <div>
                <h2 className="text-xl font-semibold">Set up your back office</h2>
                <p className="mt-1 text-sm text-muted">Pick your business type. Daftar loads that business pack.</p>
              </div>
              <div><Label htmlFor="name">Company name</Label><Input id="name" value={name} onChange={(e) => { setName(e.target.value); setNameEdited(true); }} /></div>
              <div className="space-y-2.5" role="radiogroup" aria-label="Business type">
                {packs.map((p) => (
                  <button key={p.id} role="radio" aria-checked={packId === p.id} onClick={() => setPackId(p.id)}
                    className={cx("press lift flex w-full items-start gap-3 rounded-lg border p-4 text-start", packId === p.id ? "border-accent bg-accent-soft/50" : "border-border bg-surface")}>
                    <span className="grid size-10 shrink-0 place-items-center rounded-md bg-accent-soft text-accent">{icon(p.id)}</span>
                    <span className="flex-1">
                      <span className="flex items-center gap-2 font-medium">{t(p.name, "en")} <span className="text-muted">{t(p.name, "ar")}</span></span>
                      <span className="mt-0.5 block text-[13px] text-muted">{t(p.description, "en")}</span>
                    </span>
                  </button>
                ))}
                <button role="radio" aria-checked={packId === "other"} onClick={() => setPackId("other")}
                  className={cx("press flex w-full items-center gap-3 rounded-lg border border-dashed p-4 text-start", packId === "other" ? "border-accent" : "border-border")}>
                  <span className="grid size-10 place-items-center rounded-md bg-surface-2 text-muted"><FlaskConical className="size-5" /></span>
                  <span className="flex-1"><span className="font-medium">Other</span><span className="block text-[13px] text-muted">Draft a pack for your trade from a few of your own papers.</span></span>
                </button>
                {packId === "other" && <>
                  <Input aria-label="Your trade" placeholder="e.g. building materials supplier" value={other} onChange={(e) => setOther(e.target.value)} />
                  <p className="text-[12px] text-muted">Daftar opens a workspace with the {packs?.[0] ? t(packs[0].name, "en").toLowerCase() : "first"} pack and takes you to Build a pack,
                    where you upload a few sample papers and Daftar drafts a pack for your trade. Only the owner can save it.</p></>}
              </div>
              <Button variant="primary" className="w-full" disabled={!name.trim() || (packId === "other" && !other.trim())}
                loading={busy && packId === "other"}
                onClick={() => (packId === "other" ? (packs?.[0] && create({ packId: packs[0].id, section: "packbuilder", name: `${other.trim()} (draft pack)` })) : setStep(2))}
                icon={<ArrowRight className="size-4 rtl:rotate-180" />}>{packId === "other" ? "Build a pack for my trade" : "Continue"}</Button>
            </div>
          )}

          {packs && step === 2 && pack && (
            <div className="fade space-y-5">
              <div>
                <Badge tone="accent">{t(pack.name, "en")} pack v{pack.version}</Badge>
                <h2 className="mt-3 text-xl font-semibold">A few questions</h2>
                <p className="mt-1 text-sm text-muted">These come from the pack and set its checks. You can change them later.</p>
              </div>
              {pack.onboarding.map((q) => (
                <div key={q.id}>
                  <Label htmlFor={q.id}>{t(q.ask, "en")} <span className="font-normal text-muted">{q.ask.ar}</span></Label>
                  {q.type === "choice" && (
                    <Select id={q.id} className="w-full" value={String(answers[q.id])} onChange={(e) => setAnswers({ ...answers, [q.id]: isNaN(Number(e.target.value)) ? e.target.value : Number(e.target.value) })}>
                      {(q.options || []).map((o) => <option key={String(o)} value={String(o)}>{String(o)}</option>)}
                    </Select>
                  )}
                  {q.type === "int" && <Input id={q.id} type="number" min={0} max={36} value={String(answers[q.id] ?? "")} onChange={(e) => setAnswers({ ...answers, [q.id]: parseInt(e.target.value || "0", 10) })} />}
                  {q.type === "text" && <Input id={q.id} value={String(answers[q.id] ?? "")} onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })} />}
                  {q.type === "bool" && (
                    <div className="flex gap-2">{[true, false].map((b) => (
                      <Button key={String(b)} size="sm" variant={answers[q.id] === b ? "primary" : "secondary"} onClick={() => setAnswers({ ...answers, [q.id]: b })}>{b ? "Yes" : "No"}</Button>))}
                    </div>
                  )}
                  {q.type === "multi" && (
                    <div className="flex flex-wrap gap-2">{(q.options || []).map((o) => {
                      const cur = (answers[q.id] as string[]) || []; const on = cur.includes(String(o));
                      return <Button key={String(o)} size="sm" variant={on ? "primary" : "secondary"} onClick={() => setAnswers({ ...answers, [q.id]: on ? cur.filter((x) => x !== o) : [...cur, String(o)] })}>{String(o).replace("_", " ")}</Button>;
                    })}</div>
                  )}
                </div>
              ))}
              <p className="rounded-md bg-surface-2 p-3 text-[13px] text-muted">{pack?.demo_note?.en || "Your workspace starts with synthetic demo data. Nothing real."}</p>
              <div className="flex gap-2">
                <Button onClick={() => setStep(1)} icon={<ArrowLeft className="size-4 rtl:rotate-180" />}>Back</Button>
                <Button variant="primary" className="flex-1" loading={busy} onClick={() => create()}>Create workspace</Button>
              </div>
            </div>
          )}
        </Card>
      </div>
    </main>
  );
}
