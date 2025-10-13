# Lead Mini‑CRM – README

FastAPI + SQLAlchemy + SQLite + React (Vite/TS).
Fokus: Follow-up-Management mit Touch-/SLA-Logik, Snooze, Timeline & KPIs

## Stack

* Backend: FastAPI · SQLAlchemy · SQLite
* Frontend: React (Vite/TS) · TanStack Query v5 · zod
* Ziel: Vollständig lauffähiges E2E-Feature im Sales-CRM-Kontext

## Setup & Start

**Backend**

```bash
cd backend
python -m venv .venv
# Windows
.\.venv\Scripts\activate
# macOS/Linux
# source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload
```

API: [http://127.0.0.1:8000](http://127.0.0.1:8000)

**Frontend**

```bash
cd frontend
npm i
npm run dev
```

UI: [http://127.0.0.1:5173](http://127.0.0.1:5173)
Optional: `frontend/.env` -> `VITE_API_BASE=http://127.0.0.1:8000`

## Implementiert

**Datenmodell**

* `leads(id, name, domain, status∈{new,qualified,lost}, created_at, primary_contact_id NULL, last_touch_at, next_touch_at, sla_hours, tenant_id)`
* `contacts(id, first_name, last_name, tenant_id)`
* `contact_emails(id, contact_id, value, is_primary)`
* `lead_events (id, lead_id, kind (status / touch / note), text, at)`

**Constraints**

* E‑Mail pro Kontakt case‑insensitiv unique -> `UNIQUE(contact_id, lower(value))`
* Genau eine Primär‑E‑Mail -> Partial‑Unique `UNIQUE(contact_id) WHERE is_primary=1` (+ Guard im Code)
* `leads.primary_contact_id` FK -> `contacts.id`, ON DELETE SET NULL (SQLite FKs via PRAGMA aktiv)
* tenant_id in allen Tabellen -> "light" Mandanten-Trennung via Header X-Tenant-ID

**API**

* `POST /leads` -> Lead anlegen (optional Primär‑Kontakt + E‑Mail), 201
* `GET /leads?q&status&limit&offset` -> Suche (LOWER LIKE) & Pagination
* `POST /leads/{id}/status` -> Status ändern (Bonus)
* `POST /leads/{id}/touch` -> Follow-up erledigt -> aktualisiert last_touch_at + next_touch_at (+ SLA h)
* `POST /leads/{id}/snooze` -> verschiebt next_touch_at um X Stunden
* `POST /leads/{id}/notes` -> freie Notiz speichern
* `POST /leads/{id}/timeline` -> Verlauf (Status-, Touch-, Note-Events)
* `GET /metrics` -> KPI-Werte (total, overdue, due_today, touched_today)

**Frontend**

* **Form**: Lead anlegen, optional Vorname/Nachname/E‑Mail, SLA Stunden
* **Liste**: Suche, Status‑Filter, Prev/Next Buttons für Pagination, Checkbox "nur Overdue"
* **TanStack Query v5** für Fetching/Mutations (`placeholderData: keepPreviousData`)
* **zod**: Validierung der Form‑Payload + Parsing der API‑Antwort
* **Pagination ohne Extra‑Endpoint**: lädt `LIMIT + 1`, rendert `LIMIT` -> `Next` nur wenn > `LIMIT`
* **Aktionen**: 

    - Touch erledigt -> Follow-up auf nächsten SLA-Termin

    - Snooze -> verschiebt Fälligkeit (+ Prompt)

    - Note -> schnelle Textnotiz

    - Timeline -> zeigt alle Aktivitäten (Status, Touches, Notizen)
* **KPIs**: Cards für Gesamt-Leads, Overdue, Heute fällig, Heute getouched

## Entscheidungen / Abstriche

| Header 1 | Header 2 |
|----------|----------|
| Persistenz | SQLite, einfach für Demo; produktiv: Postgres |
| Auth | ausgelassen (Fokus auf CRM-Logik) |
| Tenant-Isolation | Header X-Tenant-ID, 1 DB, später RLS oder Schemas |
| Search | `LOWER(name\|domain) LIKE %q%` |
| Schema-Design | 1 Datei Backend (`main.py`), 1 Hauptkomponente Frontend (Fokus auf Anforderungen gelegt) |
| Performance | bei Wachstum Index auf (next_touch_at, tenant_id) |
| Testing | keine Unit-Tests -> manuell E2E über UI + cURL getestet |

## Produktnutzen

* **Persona** -> Inside-Sales-Mitarbeiter mit 30–50 aktiven Leads
  - sieht auf einen Blick, welche Kunden "überfällig" sind
  - kann per Klick nachfassen, snoozen, notieren und den Impact über KPIs verfolgen. 
* **Messbar**: Quote Overdue Leads, Follow-ups, Sales Cycle stabilisiert.

## Mögliche Next Steps

* Auth / Rollen (Admin, Sales)

* Automatische Reminder (E-Mail / Slack) für Overdue-Leads

* CSV-/ Excel-Export von /metrics oder Overdue-Liste

* Docker Compose für einfaches Starten beider Dienste

## Kurz testen (cURL)

```bash
# Lead anlegen
curl -X POST http://127.0.0.1:8000/leads \
 -H "Content-Type: application/json" -H "X-Tenant-ID: demo" \
 -d '{"name":"Test GmbH","domain":"test.de","status":"new",
      "primary_contact":{"first_name":"Max","last_name":"Mustermann",
      "emails":[{"value":"max@test.de","is_primary":true}]},
      "sla_hours":24}'

# Nur Overdue-Leads abrufen
curl "http://127.0.0.1:8000/leads?overdue=true" -H "X-Tenant-ID: demo"

# KPI-Übersicht
curl http://127.0.0.1:8000/metrics -H "X-Tenant-ID: demo"
```
