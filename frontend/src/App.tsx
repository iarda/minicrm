import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient, keepPreviousData } from "@tanstack/react-query";
import { z } from "zod";

const API = import.meta.env.VITE_API_BASE || "http://localhost:8000";
const LIMIT = 10;
const TENANT = "demo";

const LeadStatus = z.union([z.literal("new"), z.literal("qualified"), z.literal("lost")]);
const LeadListItemSchema = z.object({
  id: z.number(), name: z.string(),
  domain: z.string().nullable().optional(),
  status: LeadStatus, created_at: z.string(),
  primary_email: z.string().nullable().optional(),
  last_touch_at: z.string().nullable().optional(),
  next_touch_at: z.string().nullable().optional(),
  sla_hours: z.number(),
});
const LeadsResponseSchema = z.array(LeadListItemSchema);
const LeadCreateSchema = z.object({
  name: z.string().min(1),
  domain: z.string().optional(),
  status: LeadStatus.default("new"),
  primary_contact: z.object({
    first_name: z.string().optional(),
    last_name: z.string().optional(),
    emails: z.array(z.object({ value: z.string().email(), is_primary: z.boolean().optional() })).min(1),
  }).optional(),
  sla_hours: z.number().optional(),
});
const MetricsSchema = z.object({
  total_leads: z.number(),
  overdue: z.number(),
  due_today: z.number(),
  touched_today: z.number(),
});

type LeadListItem = z.infer<typeof LeadListItemSchema>;
type LeadsResponse = z.infer<typeof LeadsResponseSchema>;
type Metrics = z.infer<typeof MetricsSchema>;

export default function App() {
  // form
  const [name, setName] = useState(""); const [domain, setDomain] = useState("");
  const [status, setStatus] = useState<"new"|"qualified"|"lost">("new");
  const [firstName, setFirst] = useState(""); const [lastName, setLast] = useState(""); const [email, setEmail] = useState("");
  const [sla, setSla] = useState<number>(48);

  // filters/pagination
  const [q, setQ] = useState("");
  const [filterStatus, setFilterStatus] = useState<""|"new"|"qualified"|"lost">("");
  const [onlyOverdue, setOnlyOverdue] = useState(false);
  const [offset, setOffset] = useState(0);
  const [dq, setDQ] = useState(q);
  useEffect(()=>{ const t = setTimeout(()=>setDQ(q), 300); return ()=>clearTimeout(t); }, [q]);
  useEffect(()=>{ setOffset(0); }, [dq, filterStatus, onlyOverdue]);

  const qc = useQueryClient();
  const queryKey = ["leads", { dq, filterStatus, onlyOverdue, offset, LIMIT }] as const;

  // KPIs
  const metrics = useQuery<Metrics>({
    queryKey: ["metrics"],
    queryFn: async () => {
      const r = await fetch(`${API}/metrics`, { headers: { "X-Tenant-ID": TENANT } });
      return MetricsSchema.parse(await r.json());
    }
  });

  const leadsQuery = useQuery<LeadsResponse>({
    queryKey,
    queryFn: async () => {
      const p = new URLSearchParams();
      if (dq) p.set("q", dq);
      if (filterStatus) p.set("status", filterStatus);
      if (onlyOverdue) p.set("overdue", "true");
      p.set("limit", String(LIMIT + 1));
      p.set("offset", String(offset));
      const r = await fetch(`${API}/leads?${p.toString()}`, { headers: { "X-Tenant-ID": TENANT } });
      const j = await r.json();
      return LeadsResponseSchema.parse(j);
    },
    placeholderData: keepPreviousData,
  });

  const createLead = useMutation<void, Error, void>({
    mutationFn: async () => {
      const body = LeadCreateSchema.parse({
        name, domain: domain || undefined, status,
        primary_contact: email ? { first_name: firstName || undefined, last_name: lastName || undefined,
          emails: [{ value: email, is_primary: true }]} : undefined,
        sla_hours: sla || undefined,
      });
      await fetch(`${API}/leads`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Tenant-ID": TENANT },
        body: JSON.stringify(body),
      });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["leads"] }); qc.invalidateQueries({ queryKey: ["metrics"] });
      setName(""); setDomain(""); setFirst(""); setLast(""); setEmail(""); setStatus("new"); setSla(48); },
  });

  const changeStatus = useMutation<void, Error, { id:number; s:"new"|"qualified"|"lost" }>({
    mutationFn: async ({ id, s }) => {
      await fetch(`${API}/leads/${id}/status`, {
        method: "POST", headers: { "Content-Type": "application/json", "X-Tenant-ID": TENANT },
        body: JSON.stringify({ status: s })
      });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["leads"] }); qc.invalidateQueries({ queryKey: ["metrics"] }); },
  });

  // Touch (mit Context-Typ)
  const touch = useMutation<
    { next_touch_at: string | null },
    Error,
    { id: number },
    { prev?: LeadsResponse }
  >({
    mutationFn: async ({ id }) => {
      const r = await fetch(`${API}/leads/${id}/touch`, { method: "POST", headers: { "X-Tenant-ID": TENANT } });
      return await r.json();
    },
    onMutate: async ({ id }) => {
      await qc.cancelQueries({ queryKey });
      const prev = qc.getQueryData<LeadsResponse>(queryKey);
      if (prev && onlyOverdue) {
        qc.setQueryData<LeadsResponse>(queryKey, prev.filter(l => l.id !== id));
      }
      return { prev };
    },
    onError: (_e, _v, ctx) => { if (ctx?.prev) qc.setQueryData<LeadsResponse>(queryKey, ctx.prev); },
    onSettled: () => { qc.invalidateQueries({ queryKey }); qc.invalidateQueries({ queryKey: ["metrics"] }); }
  });

  // Snooze
  const snooze = useMutation<void, Error, { id:number; hours:number }>({
    mutationFn: async ({ id, hours }) => {
      await fetch(`${API}/leads/${id}/snooze`, {
        method: "POST", headers: { "Content-Type":"application/json", "X-Tenant-ID": TENANT },
        body: JSON.stringify({ hours })
      });
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey }); qc.invalidateQueries({ queryKey: ["metrics"] }); }
  });

  // Notes
  const addNote = useMutation<void, Error, { id:number; text:string }>({
    mutationFn: async ({ id, text }) => {
      await fetch(`${API}/leads/${id}/notes`, {
        method: "POST", headers: { "Content-Type":"application/json", "X-Tenant-ID": TENANT },
        body: JSON.stringify({ text })
      });
    }
  });

  const fetchTimeline = async (id:number) => {
    const r = await fetch(`${API}/leads/${id}/timeline`, { headers: { "X-Tenant-ID": TENANT } });
    return await r.json() as {kind:string; text?:string; at:string}[];
  };

  const hasNext = (leadsQuery.data?.length ?? 0) > LIMIT;
  const isOverdue = (l: LeadListItem) => l.next_touch_at ? new Date(l.next_touch_at).getTime() < Date.now() : false;

  return (
    <div style={{ maxWidth: 980, margin: "24px auto", padding: 16 }}>
      <h1>Lead Mini-CRM</h1>

      {/* KPIs */}
      <div style={{ display:"grid", gridTemplateColumns:"repeat(4,1fr)", gap:12, marginBottom:16 }}>
        {metrics.isLoading ? <div>KPIs laden…</div> :
          <>
            <KPI title="Leads" value={metrics.data?.total_leads ?? 0}/>
            <KPI title="Overdue" value={metrics.data?.overdue ?? 0}/>
            <KPI title="Heute fällig" value={metrics.data?.due_today ?? 0}/>
            <KPI title="Heute getouched" value={metrics.data?.touched_today ?? 0}/>
          </>
        }
      </div>

      {/* Create Lead */}
      <form onSubmit={(e)=>{e.preventDefault(); createLead.mutate();}}
            style={{ display:"grid", gap:8, border:"1px solid #444", padding:12, borderRadius:8 }}>
        <strong>Neuen Lead anlegen</strong>
        <label>Name* <input required value={name} onChange={(e)=>setName(e.target.value)} /></label>
        <label>Domain <input value={domain} onChange={(e)=>setDomain(e.target.value)} /></label>
        <label>Status
          <select value={status} onChange={(e)=>setStatus(e.target.value as any)}>
            <option value="new">new</option><option value="qualified">qualified</option><option value="lost">lost</option>
          </select>
        </label>
        <fieldset style={{ padding:8, display:"grid", gap:8 }}>
          <legend>Primär-Kontakt (optional)</legend>
          <label>Vorname <input value={firstName} onChange={(e)=>setFirst(e.target.value)} /></label>
          <label>Nachname <input value={lastName} onChange={(e)=>setLast(e.target.value)} /></label>
          <label>E-Mail <input type="email" value={email} onChange={(e)=>setEmail(e.target.value)} /></label>
        </fieldset>
        <label>SLA (Stunden) <input type="number" min={1} value={sla} onChange={(e)=>setSla(Number(e.target.value || 0))} /></label>
        <button disabled={createLead.isPending}>{createLead.isPending ? "Speichern…" : "Lead anlegen"}</button>
      </form>

      {/* Filter */}
      <div style={{ display:"flex", gap:8, marginTop:16, alignItems:"center" }}>
        <input placeholder="Suche (Name/Domain)…" value={q} onChange={(e)=>setQ(e.target.value)} />
        <select value={filterStatus} onChange={(e)=>setFilterStatus(e.target.value as any)}>
          <option value="">alle</option><option value="new">new</option><option value="qualified">qualified</option><option value="lost">lost</option>
        </select>
        <label style={{ display:"flex", gap:6, alignItems:"center" }}>
          <input type="checkbox" checked={onlyOverdue} onChange={(e)=>setOnlyOverdue(e.target.checked)} />
          nur Overdue
        </label>
      </div>

      {/* Liste */}
      {leadsQuery.isLoading && <div>Loading…</div>}
      {leadsQuery.isError && <div style={{ color:"crimson" }}>Fehler beim Laden.</div>}
      <ul style={{ listStyle:"none", padding:0, display:"grid", gap:8, marginTop:12 }}>
        {leadsQuery.data?.slice(0, LIMIT).map((l) => (
          <li key={l.id} style={{ border:"1px solid #333", padding:12, borderRadius:8 }}>
            <div style={{ display:"flex", justifyContent:"space-between", alignItems:"center", gap:12 }}>
              <div>
                <div style={{ fontWeight:600, display:"flex", gap:8, alignItems:"center" }}>
                  {l.name}
                  {isOverdue(l) && <span style={{ fontSize:12, color:"#fff", background:"#c62828", borderRadius:6, padding:"2px 6px" }}>Overdue</span>}
                </div>
                <div style={{ fontSize:12, opacity:0.8 }}>{l.domain || "–"}</div>
                <div style={{ fontSize:12, opacity:0.8 }}>Email: {l.primary_email || "–"}</div>
                <div style={{ fontSize:12, opacity:0.8 }}>
                  Nächster Touch: {l.next_touch_at ? new Date(l.next_touch_at).toLocaleString() : "–"} • SLA: {l.sla_hours}h
                </div>
              </div>
              <div style={{ display:"flex", gap:8, alignItems:"center" }}>
                <span style={{ border:"1px solid #888", borderRadius:999, padding:"2px 8px" }}>{l.status}</span>
                <select defaultValue="" onChange={(e)=>e.target.value && changeStatus.mutate({ id:l.id, s:e.target.value as any })}>
                  <option value="" disabled>Status…</option>
                  <option value="new">new</option><option value="qualified">qualified</option><option value="lost">lost</option>
                </select>
                <button onClick={()=>touch.mutate({ id: l.id })}>Touch erledigt</button>
                <button onClick={()=>{ const h = Number(prompt("Snooze (h)?", "24")||"0"); if(h>0) snooze.mutate({ id:l.id, hours:h }); }}>Snooze</button>
                <button onClick={async ()=>{
                  const txt = prompt("Notiz hinzufügen:");
                  if (txt && txt.trim()) { await addNote.mutateAsync({ id:l.id, text: txt.trim() }); alert("Notiz gespeichert."); }
                }}>Note</button>
                <button onClick={async ()=>{
                  const items = await fetchTimeline(l.id);
                  alert(items.map(i=>`${new Date(i.at).toLocaleString()} • ${i.kind}${i.text?": "+i.text:""}`).join("\n") || "Keine Einträge.");
                }}>Timeline</button>
              </div>
            </div>
          </li>
        ))}
      </ul>

      <div style={{ display:"flex", gap:8, marginTop:8 }}>
        <button onClick={()=>setOffset(Math.max(0, offset - LIMIT))} disabled={offset===0}>Prev</button>
        <button onClick={()=>setOffset(offset + LIMIT)} disabled={!hasNext}>Next</button>
      </div>
    </div>
  );
}

function KPI({ title, value }:{title:string; value:number}) {
  return (
    <div style={{ border:"1px solid #333", borderRadius:8, padding:12 }}>
      <div style={{ fontSize:12, opacity:0.7 }}>{title}</div>
      <div style={{ fontSize:24, fontWeight:700 }}>{value}</div>
    </div>
  );
}
