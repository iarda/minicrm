# main.py
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from typing import Optional, Literal

from fastapi import FastAPI, Depends, HTTPException, Query, status, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import (
    create_engine, event, String, DateTime, Boolean, Enum, ForeignKey, Index,
    select, update, func
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker, Session

# --- DB ----------------------------------------------------------------------
DATABASE_URL = "sqlite:///./app.db"

class Base(DeclarativeBase): ...
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False}, future=True)

@event.listens_for(engine, "connect")
def _sqlite_fks(conn, _): conn.cursor().execute("PRAGMA foreign_keys=ON")

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

LeadStatus = Enum("new", "qualified", "lost", name="lead_status")
def utcnow() -> datetime: return datetime.now(timezone.utc)

# --- Modelle -----------------------------------------------------------------
class Contact(Base):
    __tablename__ = "contacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, default="demo")
    first_name: Mapped[Optional[str]] = mapped_column(String(100))
    last_name: Mapped[Optional[str]] = mapped_column(String(100))
    emails: Mapped[list[ContactEmail]] = relationship(back_populates="contact", cascade="all, delete-orphan")

class ContactEmail(Base):
    __tablename__ = "contact_emails"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, default="demo")
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"), index=True)
    value: Mapped[str] = mapped_column(String(255))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    contact: Mapped[Contact] = relationship(back_populates="emails")
    __table_args__ = (
        Index("uq_contact_lower_email", contact_id, func.lower(value), unique=True),
        Index("uq_contact_primary_email", contact_id, unique=True, sqlite_where=(is_primary.is_(True))),
    )

class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, default="demo")
    name: Mapped[str] = mapped_column(String(200), index=True)
    domain: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    status: Mapped[str] = mapped_column(LeadStatus, default="new", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    primary_contact_id: Mapped[Optional[int]] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))
    # SLA / Follow-ups
    last_touch_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), default=None)
    next_touch_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), default=None)
    sla_hours: Mapped[int] = mapped_column(default=48)

Index("ix_leads_name_lower", func.lower(Lead.name))
Index("ix_leads_domain_lower", func.lower(Lead.domain))

# Kleine Event-/Notiz-Tabelle
class LeadEvent(Base):
    __tablename__ = "lead_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, default="demo")
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # "status" | "touch" | "note"
    text: Mapped[Optional[str]] = mapped_column(String(500))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

Base.metadata.create_all(bind=engine)

# --- Schemas -----------------------------------------------------------------
LeadStatusLit = Literal["new", "qualified", "lost"]

class EmailIn(BaseModel):
    value: EmailStr
    is_primary: bool | None = None

class ContactIn(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    emails: list[EmailIn]

class LeadCreate(BaseModel):
    name: str
    domain: str | None = None
    status: LeadStatusLit = "new"
    primary_contact: ContactIn | None = None
    sla_hours: int | None = Field(default=None, ge=1, le=24*14)  # 1h .. 14 Tage

class LeadListItem(BaseModel):
    id: int; name: str
    domain: str | None; status: LeadStatusLit
    created_at: datetime
    primary_email: str | None = None
    last_touch_at: datetime | None = None
    next_touch_at: datetime | None = None
    sla_hours: int

class StatusPatch(BaseModel):
    status: LeadStatusLit

class TouchOut(BaseModel):
    ok: bool
    next_touch_at: datetime | None = None

class SnoozeIn(BaseModel):
    hours: int = Field(ge=1, le=24*7)

class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)

class TimelineItem(BaseModel):
    kind: str; text: str | None; at: datetime

class MetricsOut(BaseModel):
    total_leads: int
    overdue: int
    due_today: int
    touched_today: int

# --- App / Deps / Logging ----------------------------------------------------
app = FastAPI(title="Mini-CRM API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    db = SessionLocal()
    try: yield db
    finally: db.close()

def get_tenant_id(x_tenant_id: str | None = Header(default="demo", alias="X-Tenant-ID")) -> str:
    return x_tenant_id or "demo"

@app.middleware("http")
async def access_log(request: Request, call_next):
    start = utcnow()
    resp = await call_next(request)
    dur_ms = int((utcnow() - start).total_seconds()*1000)
    print({"ts": start.isoformat(), "path": request.url.path, "status": resp.status_code,
           "ms": dur_ms, "tenant": request.headers.get("X-Tenant-ID","demo")})
    return resp

# --- Helpers -----------------------------------------------------------------
def _ensure_single_primary(emails: list[EmailIn]):
    if not emails: return emails
    prim = [e for e in emails if e.is_primary]
    if len(prim) == 0: emails[0].is_primary = True
    elif len(prim) > 1: raise HTTPException(422, "exactly one primary email per contact")
    return emails

def _primary_email(db: Session, contact_id: int | None) -> str | None:
    if not contact_id: return None
    return db.execute(
        select(ContactEmail.value).where(
            ContactEmail.contact_id == contact_id,
            ContactEmail.is_primary.is_(True)
        )
    ).scalar_one_or_none()

def _serialize_lead(db: Session, lead: Lead) -> LeadListItem:
    return LeadListItem(
        id=lead.id, name=lead.name, domain=lead.domain, status=lead.status, created_at=lead.created_at,
        primary_email=_primary_email(db, lead.primary_contact_id),
        last_touch_at=lead.last_touch_at, next_touch_at=lead.next_touch_at, sla_hours=lead.sla_hours
    )

def _log_event(db: Session, tenant_id: str, lead_id: int, kind: str, text: str | None = None):
    db.add(LeadEvent(tenant_id=tenant_id, lead_id=lead_id, kind=kind, text=text, at=utcnow()))

# --- Endpoints ---------------------------------------------------------------
@app.post("/leads", status_code=status.HTTP_201_CREATED, response_model=LeadListItem)
def create_lead(payload: LeadCreate, db: Session = Depends(get_db), tenant_id: str = Depends(get_tenant_id)):
    primary_contact_id: int | None = None
    if payload.primary_contact:
        emails = _ensure_single_primary(payload.primary_contact.emails.copy())
        c = Contact(tenant_id=tenant_id, first_name=payload.primary_contact.first_name, last_name=payload.primary_contact.last_name)
        db.add(c); db.flush()
        for e in emails:
            db.add(ContactEmail(tenant_id=tenant_id, contact_id=c.id, value=str(e.value), is_primary=bool(e.is_primary)))
        primary_contact_id = c.id

    lead = Lead(
        tenant_id=tenant_id, name=payload.name, domain=payload.domain, status=payload.status,
        primary_contact_id=primary_contact_id, sla_hours=(payload.sla_hours or 48)
    )
    lead.next_touch_at = utcnow() + timedelta(hours=4) if payload.status == "new" else None
    db.add(lead); db.commit(); db.refresh(lead)
    _log_event(db, tenant_id, lead.id, "status", f"created with status={lead.status}")
    db.commit()
    return _serialize_lead(db, lead)

@app.get("/leads", response_model=list[LeadListItem])
def list_leads(
    q: str | None = Query(None),
    status_: str | None = Query(None, alias="status"),
    overdue: bool = Query(False),
    limit: int = 20, offset: int = 0,
    db: Session = Depends(get_db), tenant_id: str = Depends(get_tenant_id),
):
    stmt = select(Lead).where(Lead.tenant_id == tenant_id)
    if status_: stmt = stmt.where(Lead.status == status_)
    if q:
        p = f"%{q.lower()}%"
        stmt = stmt.where(func.lower(Lead.name).like(p) | func.lower(Lead.domain).like(p))
    if overdue:
        now = utcnow()
        stmt = stmt.where(Lead.next_touch_at.is_not(None)).where(Lead.next_touch_at < now)

    stmt = stmt.order_by(Lead.created_at.desc()).limit(limit).offset(offset)
    rows = db.execute(stmt).scalars().all()
    return [_serialize_lead(db, l) for l in rows]

@app.post("/leads/{lead_id}/status", response_model=LeadListItem)
def change_status(lead_id: int, body: StatusPatch, db: Session = Depends(get_db), tenant_id: str = Depends(get_tenant_id)):
    lead = db.execute(select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id)).scalar_one_or_none()
    if not lead: raise HTTPException(404, "lead not found")
    lead.status = body.status
    if body.status == "new": lead.next_touch_at = utcnow() + timedelta(hours=4)
    elif body.status == "qualified": lead.next_touch_at = utcnow() + timedelta(days=3)
    else: lead.next_touch_at = None
    db.add(lead)
    _log_event(db, tenant_id, lead.id, "status", f"status -> {body.status}")
    db.commit(); db.refresh(lead)
    return _serialize_lead(db, lead)

@app.post("/leads/{lead_id}/touch", response_model=TouchOut)
def touch(lead_id: int, db: Session = Depends(get_db), tenant_id: str = Depends(get_tenant_id)):
    lead = db.execute(select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id)).scalar_one_or_none()
    if not lead: raise HTTPException(404, "lead not found")
    now = utcnow()
    lead.last_touch_at = now
    lead.next_touch_at = now + timedelta(hours=lead.sla_hours) if lead.status != "lost" else None
    db.add(lead)
    _log_event(db, tenant_id, lead.id, "touch", f"next in {lead.sla_hours}h")
    db.commit(); db.refresh(lead)
    return TouchOut(ok=True, next_touch_at=lead.next_touch_at)

# --- NEU: Snooze -------------------------------------------------------------
@app.post("/leads/{lead_id}/snooze", response_model=TouchOut)
def snooze(lead_id: int, body: SnoozeIn, db: Session = Depends(get_db), tenant_id: str = Depends(get_tenant_id)):
    lead = db.execute(select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id)).scalar_one_or_none()
    if not lead: raise HTTPException(404, "lead not found")
    if not lead.next_touch_at: raise HTTPException(400, "no next_touch to snooze")
    lead.next_touch_at = lead.next_touch_at + timedelta(hours=body.hours)
    db.add(lead)
    _log_event(db, tenant_id, lead.id, "touch", f"snoozed +{body.hours}h")
    db.commit(); db.refresh(lead)
    return TouchOut(ok=True, next_touch_at=lead.next_touch_at)

# --- NEU: Notes & Timeline ---------------------------------------------------
@app.post("/leads/{lead_id}/notes")
def add_note(lead_id: int, body: NoteIn, db: Session = Depends(get_db), tenant_id: str = Depends(get_tenant_id)):
    lead = db.execute(select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id)).scalar_one_or_none()
    if not lead: raise HTTPException(404, "lead not found")
    _log_event(db, tenant_id, lead.id, "note", body.text.strip())
    db.commit()
    return {"ok": True}

@app.get("/leads/{lead_id}/timeline", response_model=list[TimelineItem])
def timeline(lead_id: int, limit: int = 50, db: Session = Depends(get_db), tenant_id: str = Depends(get_tenant_id)):
    items = db.execute(
        select(LeadEvent).where(
            LeadEvent.tenant_id == tenant_id, LeadEvent.lead_id == lead_id
        ).order_by(LeadEvent.at.desc()).limit(limit)
    ).scalars().all()
    return [TimelineItem(kind=i.kind, text=i.text, at=i.at) for i in items]

# --- NEU: KPIs / Metrics -----------------------------------------------------
@app.get("/metrics", response_model=MetricsOut)
def metrics(db: Session = Depends(get_db), tenant_id: str = Depends(get_tenant_id)):
    now = utcnow()
    start_day = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    end_day = start_day + timedelta(days=1)

    total = db.execute(select(func.count(Lead.id)).where(Lead.tenant_id == tenant_id)).scalar_one()
    overdue = db.execute(
        select(func.count(Lead.id)).where(Lead.tenant_id == tenant_id, Lead.next_touch_at.is_not(None), Lead.next_touch_at < now)
    ).scalar_one()
    due_today = db.execute(
        select(func.count(Lead.id)).where(Lead.tenant_id == tenant_id, Lead.next_touch_at >= start_day, Lead.next_touch_at < end_day)
    ).scalar_one()
    touched_today = db.execute(
        select(func.count(LeadEvent.id)).where(
            LeadEvent.tenant_id == tenant_id, LeadEvent.kind == "touch",
            LeadEvent.at >= start_day, LeadEvent.at < end_day
        )
    ).scalar_one()

    return MetricsOut(total_leads=total, overdue=overdue, due_today=due_today, touched_today=touched_today)
