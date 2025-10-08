import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient, keepPreviousData } from "@tanstack/react-query";
import { z } from "zod";

const API = import.meta.env.VITE_API_BASE || "http://localhost:8000";
const LIMIT = 10;

const LeadStatus = z.union([z.literal("new"), z.literal("qualified"), z.literal("lost")]);
const LeadListItemSchema = z.object({
  id: z.number(), name: z.string(),
  domain: z.string().nullable().optional(),
  status: LeadStatus, created_at: z.string(),
  primary_email: z.string().nullable().optional(),
});
const LeadsResponseSchema = z.array(LeadListItemSchema);
const LeadCreateSchema = z.object({
  name: z.string().min(1),
  domain: z.string().optional(),
  status: LeadStatus.default("new"),
  primary_contact: z.object({
    first_name: z.string().optional(),
    last_name: z.string().optional(),
    emails: z.array(z.object({ value: z.string().email(), is_primary: z.boolean().optional() })).min(1)
  }).optional()
});

type LeadListItem = z.infer<typeof LeadListItemSchema>;
type LeadsResponse = z.infer<typeof LeadsResponseSchema>;

export default function App() {
  // form
  const [name, setName] = useState(""); const [domain, setDomain] = useState("");
  const [status, setStatus] = useState<"new"|"qualified"|"lost">("new");
  const [firstName, setFirst] = useState(""); const [lastName, setLast] = useState(""); const [email, setEmail] = useState("");

  // filters/pagination
  const [q, setQ] = useState("");
  const [filterStatus, setFilterStatus] = useState<""|"new"|"qualified"|"lost">("");
  const [offset, setOffset] = useState(0);
  const [dq, setDQ] = useState(q);
  useEffect(() => { const t = setTimeout(()=>setDQ(q), 300); return ()=>clearTimeout(t); }, [q]);
  useEffect(() => { setOffset(0); }, [dq, filterStatus]);

  const qc = useQueryClient();

  const leadsQuery = useQuery<LeadsResponse>({
    queryKey: ["leads", { dq, filterStatus, offset, LIMIT }],
    queryFn: async () => {
      const p = new URLSearchParams();
      if (dq) p.set("q", dq);
      if (filterStatus) p.set("status", filterStatus);
      p.set("limit", String(LIMIT + 1));
      p.set("offset", String(offset));
      const r = await fetch(`${API}/leads?${p.toString()}`);
      const j = await r.json();
      return LeadsResponseSchema.parse(j);
    },
    placeholderData: keepPreviousData,
  });

  const createLead = useMutation<void, Error, void>({
    mutationFn: async () => {
      const body = LeadCreateSchema.parse({
        name, domain: domain || undefined, status,
        primary_contact: email ? {
          first_name: firstName || undefined,
          last_name: lastName || undefined,
          emails: [{ value: email, is_primary: true }],
        } : undefined,
      });
      await fetch(`${API}/leads`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["leads"] });
      setName(""); setDomain(""); setFirst(""); setLast(""); setEmail(""); setStatus("new");
    },
  });

  const changeStatus = useMutation<void, Error, { id:number; s:"new"|"qualified"|"lost" }>({
    mutationFn: async ({ id, s }) => {
      await fetch(`${API}/leads/${id}/status`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status: s }) });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["leads"] }),
  });

  const atEnd = (leadsQuery.data?.length ?? 0) <= LIMIT;

  return (
    <div style={{ maxWidth: 900, margin: "24px auto", padding: 16 }}>
      <h1>Lead Mini-CRM</h1>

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
          <label style={{ display:"grid", gap:4 }}>Vorname <input value={firstName} onChange={(e)=>setFirst(e.target.value)} /></label>
          <label style={{ display:"grid", gap:4 }}>Nachname <input value={lastName} onChange={(e)=>setLast(e.target.value)} /></label>
          <label style={{ display:"grid", gap:4 }}>E-Mail <input type="email" value={email} onChange={(e)=>setEmail(e.target.value)} /></label>
        </fieldset>

        <button disabled={createLead.isPending}>{createLead.isPending ? "Speichern…" : "Lead anlegen"}</button>
        {createLead.isError && <small style={{ color:"crimson" }}>Eingaben prüfen (zod) oder Server-Fehler.</small>}
      </form>

      <div style={{ display:"flex", gap:8, marginTop:16 }}>
        <input placeholder="Suche (Name/Domain)…" value={q} onChange={(e)=>setQ(e.target.value)} />
        <select value={filterStatus} onChange={(e)=>setFilterStatus(e.target.value as any)}>
          <option value="">alle</option><option value="new">new</option><option value="qualified">qualified</option><option value="lost">lost</option>
        </select>
      </div>

      {leadsQuery.isLoading && <div>Loading…</div>}
      {leadsQuery.isError && <div style={{ color:"crimson" }}>Fehler beim Laden.</div>}

      <ul style={{ listStyle:"none", padding:0, display:"grid", gap:8, marginTop:12 }}>
        {leadsQuery.data?.slice(0, LIMIT).map((l: LeadListItem) => (
          <li key={l.id} style={{ border:"1px solid #333", padding:12, borderRadius:8 }}>
            <div style={{ display:"flex", justifyContent:"space-between", alignItems:"center" }}>
              <div>
                <div style={{ fontWeight:600 }}>{l.name}</div>
                <div style={{ fontSize:12, opacity:0.8 }}>{l.domain || "–"}</div>
                <div style={{ fontSize:12, opacity:0.8 }}>Email: {l.primary_email || "–"}</div>
              </div>
              <div>
                <span style={{ border:"1px solid #888", borderRadius:999, padding:"2px 8px", marginRight:8 }}>{l.status}</span>
                <select defaultValue="" onChange={(e)=>changeStatus.mutate({ id:l.id, s:e.target.value as any })}>
                  <option value="" disabled>Status setzen…</option>
                  <option value="new">new</option><option value="qualified">qualified</option><option value="lost">lost</option>
                </select>
              </div>
            </div>
          </li>
        ))}
      </ul>

      <div style={{ display:"flex", gap:8, marginTop:8 }}>
        <button onClick={()=>setOffset(Math.max(0, offset - LIMIT))} disabled={offset===0}>Prev</button>
        <button onClick={()=>setOffset(offset + LIMIT)} disabled={atEnd}>Next</button>
      </div>
    </div>
  );
}
