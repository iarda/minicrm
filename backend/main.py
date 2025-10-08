from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional, Literal

from fastapi import FastAPI, Depends, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr
from sqlalchemy import (
    create_engine,
    event,
    String,
    DateTime,
    Boolean,
    Enum,
    ForeignKey,
    Index,
    select,
    update,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker, Session

# --- DB setup (SQLite) -------------------------------------------------------
DATABASE_URL = "sqlite:///./app.db"

class Base(DeclarativeBase):
    pass

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False}, future=True)

@event.listens_for(engine, "connect")
def _sqlite_fks(conn, _):
    conn.cursor().execute("PRAGMA foreign_keys=ON")

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

# --- Models ------------------------------------------------------------------
LeadStatus = Enum("new", "qualified", "lost", name="lead_status")

class Contact(Base):
    __tablename__ = "contacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    first_name: Mapped[Optional[str]] = mapped_column(String(100))
    last_name: Mapped[Optional[str]] = mapped_column(String(100))
    emails: Mapped[list[ContactEmail]] = relationship(back_populates="contact", cascade="all, delete-orphan")

class ContactEmail(Base):
    __tablename__ = "contact_emails"
    id: Mapped[int] = mapped_column(primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"), index=True)
    value: Mapped[str] = mapped_column(String(255))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    contact: Mapped[Contact] = relationship(back_populates="emails")
    __table_args__ = (
        # UNIQUE(contact_id, lower(value)) case-insensitive pro Kontakt
        Index("uq_contact_lower_email", contact_id, func.lower(value), unique=True),
        # Genau eine Primary-Email (Partial Unique Index)
        Index("uq_contact_primary_email", contact_id, unique=True, sqlite_where=(is_primary.is_(True))),
    )

class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    domain: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    status: Mapped[str] = mapped_column(LeadStatus, default="new", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    primary_contact_id: Mapped[Optional[int]] = mapped_column(ForeignKey("contacts.id", ondelete="SET NULL"))

# Schnelle LIKE-Indizes
Index("ix_leads_name_lower", func.lower(Lead.name))
Index("ix_leads_domain_lower", func.lower(Lead.domain))

Base.metadata.create_all(bind=engine)

# --- Schemas (Pydantic) ---------------------------------------------------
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

class LeadListItem(BaseModel):
    id: int
    name: str
    domain: str | None
    status: LeadStatusLit
    created_at: datetime
    primary_email: str | None = None

class StatusPatch(BaseModel):
    status: LeadStatusLit

# --- FastAPI -----------------------------------------------------------------
app = FastAPI(title="Mini-CRM API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Helper: genau eine primary-email
def _ensure_single_primary(emails: list[EmailIn]):
    if not emails:
        return emails
    primaries = [e for e in emails if e.is_primary]
    if len(primaries) == 0:
        emails[0].is_primary = True
    elif len(primaries) > 1:
        raise HTTPException(422, "exactly one primary email per contact")
    return emails

@app.post("/leads", status_code=status.HTTP_201_CREATED, response_model=LeadListItem)
def create_lead(payload: LeadCreate, db: Session = Depends(get_db)):
    # optionaler Primärkontakt
    primary_contact_id: int | None = None
    if payload.primary_contact:
        emails = _ensure_single_primary(payload.primary_contact.emails.copy())
        c = Contact(first_name=payload.primary_contact.first_name, last_name=payload.primary_contact.last_name)
        db.add(c); db.flush()
        for e in emails:
            db.add(ContactEmail(contact_id=c.id, value=str(e.value), is_primary=bool(e.is_primary)))
        primary_contact_id = c.id

    lead = Lead(name=payload.name, domain=payload.domain, status=payload.status, primary_contact_id=primary_contact_id)
    db.add(lead); db.commit(); db.refresh(lead)

    # primary email join für Ausgabe
    pe = db.execute(
        select(ContactEmail.value).where(ContactEmail.contact_id == primary_contact_id, ContactEmail.is_primary.is_(True))
    ).scalar_one_or_none() if primary_contact_id else None

    return LeadListItem(
        id=lead.id, name=lead.name, domain=lead.domain, status=lead.status, created_at=lead.created_at, primary_email=pe
    )

@app.get("/leads", response_model=list[LeadListItem])
def list_leads(q: str | None = Query(None), status_: str | None = Query(None, alias="status"), limit: int = 20, offset: int = 0, db: Session = Depends(get_db)):
    stmt = select(Lead)
    if status_:
        stmt = stmt.where(Lead.status == status_)
    if q:
        p = f"%{q.lower()}%"
        stmt = stmt.where(func.lower(Lead.name).like(p) | func.lower(Lead.domain).like(p))
    # left join auf Primary-Email
    sub = select(ContactEmail.contact_id, ContactEmail.value).where(ContactEmail.is_primary.is_(True)).subquery()
    stmt = stmt.outerjoin(sub, Lead.primary_contact_id == sub.c.contact_id).with_only_columns(Lead, sub.c.value).order_by(Lead.created_at.desc()).limit(limit).offset(offset)
    rows = db.execute(stmt).all()
    return [
        LeadListItem(id=l.id, name=l.name, domain=l.domain, status=l.status, created_at=l.created_at, primary_email=pe)
        for (l, pe) in rows
    ]

@app.post("/leads/{lead_id}/status", response_model=LeadListItem)
def change_status(lead_id: int, body: StatusPatch, db: Session = Depends(get_db)):
    db.execute(update(Lead).where(Lead.id == lead_id).values(status=body.status))
    db.commit()
    lead = db.execute(select(Lead).where(Lead.id == lead_id)).scalar_one_or_none()
    if not lead:
        raise HTTPException(404, "lead not found")
    pe = None
    if lead.primary_contact_id:
        pe = db.execute(select(ContactEmail.value).where(ContactEmail.contact_id == lead.primary_contact_id, ContactEmail.is_primary.is_(True))).scalar_one_or_none()
    return LeadListItem(id=lead.id, name=lead.name, domain=lead.domain, status=lead.status, created_at=lead.created_at, primary_email=pe)
