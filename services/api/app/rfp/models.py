from datetime import datetime, timezone
from sqlalchemy import String, Text, UniqueConstraint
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
    failure_reason: str | None = Field(default=None, sa_type=Text)
    discarded_reason: str | None = Field(default=None, sa_type=Text)
    part2_task_id: str | None = Field(default=None, sa_type=String)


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
    client_name: str | None = Field(default=None, sa_type=String)
    scope: str | None = Field(default=None, sa_type=Text)
    client_hq: str | None = Field(default=None, sa_type=String)
    currency: str | None = Field(default=None, sa_type=String)
    services: str | None = Field(default=None, sa_type=Text)
    requested_volumes: str | None = Field(default=None, sa_type=Text)
    reference_budget: str | None = Field(default=None, sa_type=String)
    markdown_path: str | None = Field(default=None, sa_type=Text)
    readability_metrics: str | None = Field(default=None, sa_type=Text)


class DepartmentSection(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("ticket_id", "department", name="uq_rfp_department_ticket"),)
    __tablename__ = "rfp_department_sections"
    id: int | None = Field(default=None, primary_key=True)
    ticket_id: str = Field(foreign_key="rfp_tickets.id", index=True)
    department: str = Field(sa_type=String, nullable=False)
    section: str | None = Field(default=None, sa_type=String)
    content: str | None = Field(default=None, sa_type=Text)
    status: str = Field(default="pendiente", sa_type=String, nullable=False)
    key_aspects: str | None = Field(default=None, sa_type=Text)
    missing_information: str | None = Field(default=None, sa_type=Text)
    iteration_count: int = Field(default=0, nullable=False)
    evaluation_results: str | None = Field(default=None, sa_type=Text)
    draft_history: str | None = Field(default=None, sa_type=Text)
    open_questions: str | None = Field(default=None, sa_type=Text)


class RFPHandoff(SQLModel, table=True):
    __tablename__ = "rfp_handoffs"
    ticket_id: str = Field(foreign_key="rfp_tickets.id", primary_key=True)
    payload: str = Field(sa_type=Text, nullable=False)
    created_at: datetime = Field(default_factory=utc_now, nullable=False)
