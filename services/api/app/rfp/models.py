from datetime import datetime, timezone
from sqlalchemy import Column, String, Text
from sqlmodel import Field, SQLModel


def utc_now():
    return datetime.now(timezone.utc)


class Ticket(SQLModel, table=True):
    __tablename__ = "rfp_tickets"
    id: str = Field(primary_key=True, sa_type=String)
    status: str = Field(default="analizando", sa_type=String, nullable=False, index=True)
    created_by: str = Field(sa_type=String, nullable=False, index=True)
    created_at: datetime = Field(default_factory=utc_now, nullable=False)
    updated_at: datetime = Field(default_factory=utc_now, nullable=False)


class RFPMetadata(SQLModel, table=True):
    __tablename__ = "rfp_metadata"
    ticket_id: str = Field(foreign_key="rfp_tickets.id", primary_key=True)
    filename: str = Field(sa_type=String, nullable=False)
    storage_path: str = Field(sa_type=Text, nullable=False)
    content_type: str = Field(sa_type=String, nullable=False)
    size_bytes: int = Field(nullable=False)
    title: str | None = Field(default=None, sa_type=String)
    buyer: str | None = Field(default=None, sa_type=String)
    deadline: datetime | None = Field(default=None)


class DepartmentSection(SQLModel, table=True):
    __tablename__ = "rfp_department_sections"
    id: int | None = Field(default=None, primary_key=True)
    ticket_id: str = Field(foreign_key="rfp_tickets.id", index=True)
    department: str = Field(sa_type=String, nullable=False)
    section: str | None = Field(default=None, sa_type=String)
    content: str | None = Field(default=None, sa_type=Text)
    status: str = Field(default="pendiente", sa_type=String, nullable=False)
