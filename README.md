# Lead Mini‑CRM – README

FastAPI + SQLAlchemy + SQLite + React (Vite/TS).

## Voraussetzungen

* Python 3.11+
* Node.js 20.19+ (oder 22.12+)
* npm (oder pnpm/yarn)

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

**Modelle**

* `leads(id, name, domain, status∈{new,qualified,lost}, created_at, primary_contact_id NULL)`
* `contacts(id, first_name, last_name)`
* `contact_emails(id, contact_id, value, is_primary)`

**Constraints**

* E‑Mail pro Kontakt case‑insensitiv unique -> `UNIQUE(contact_id, lower(value))`
* Genau eine Primär‑E‑Mail -> Partial‑Unique `UNIQUE(contact_id) WHERE is_primary=1` (+ Guard im Code)
* `leads.primary_contact_id` FK -> `contacts.id`, ON DELETE SET NULL (SQLite FKs via PRAGMA aktiv)

**API**

* `POST /leads` -> Lead anlegen (optional Primär‑Kontakt + E‑Mail), 201
* `GET /leads?q&status&limit&offset` -> Suche (LOWER LIKE) & Pagination
* `POST /leads/{id}/status` -> Status ändern (Bonus)

**Frontend**

* **Form**: Lead anlegen, optional Vorname/Nachname/E‑Mail
* **Liste**: Suche, Status‑Filter, Prev/Next Buttons für Pagination
* **TanStack Query v5** für Fetching/Mutations (`placeholderData: keepPreviousData`)
* **zod**: Validierung der Form‑Payload + Parsing der API‑Antwort
* **Pagination ohne Extra‑Endpoint**: lädt `LIMIT + 1`, rendert `LIMIT` -> `Next` nur wenn > `LIMIT`

## Entscheidungen / Abstriche (kurz)

* Lite Struktur: 1 Datei Backend (`main.py`), 1 Hauptkomponente Frontend (Fokus auf Anforderungen gelegt)
* Einfache Suche per `LOWER(name|domain) LIKE %q%`
* Keine Migrations/Tests/Docker (nachrüstbar)
* SQLite Partial‑Index bewusst genutzt (von SQLite unterstützt)

## Kurz testen (cURL)

```bash
# Lead anlegen
curl -X POST http://127.0.0.1:8000/leads -H "Content-Type: application/json" -d '{
  "name":"Test GmbH","domain":"test.de","status":"new",
  "primary_contact":{"first_name":"Max","last_name":"Mustermann",
  "emails":[{"value":"max@test.de","is_primary":true}]}}
'
# Liste
curl "http://127.0.0.1:8000/leads?q=test&status=new&limit=10&offset=0"
# Status ändern
curl -X POST http://127.0.0.1:8000/leads/1/status -H "Content-Type: application/json" -d '{"status":"qualified"}'
```
