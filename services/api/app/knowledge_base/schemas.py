from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class KnowledgeQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        question = value.strip()
        if not question:
            raise ValueError("Question cannot be blank.")
        return question


class MemoryProposal(BaseModel):
    """Candidate memory item, optionally linked to its persisted audit record."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["procedure_correction", "client_preference", "incident_pattern"]
    content: str = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=240)
    customer_name: str | None = Field(default=None, max_length=160)
    proposal_id: UUID | None = None
    replaces_memory_id: UUID | None = None

    @model_validator(mode="after")
    def client_preference_has_customer(self) -> "MemoryProposal":
        if self.kind == "client_preference" and not self.customer_name:
            raise ValueError("A client preference must identify the client organization.")
        return self


class KnowledgeQueryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1)
    memory_proposal: MemoryProposal | None = None
    memory_decision_notice: str | None = None

    @field_validator("answer")
    @classmethod
    def strip_answer(cls, value: str) -> str:
        answer = value.strip()
        if not answer:
            raise ValueError("Answer cannot be blank.")
        return answer


class MemoryDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: UUID
    decision: Literal["approved", "rejected", "edited"]
    edited_content: str | None = Field(default=None, min_length=1, max_length=500)
    follow_up_question: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def edit_requires_text(self) -> "MemoryDecisionRequest":
        if self.decision == "edited" and not (self.edited_content or "").strip():
            raise ValueError("An edited decision must include the edited content.")
        if self.decision != "edited" and self.edited_content is not None:
            raise ValueError("Edited content is only valid for an edited decision.")
        if self.follow_up_question is not None and not self.follow_up_question.strip():
            raise ValueError("Follow-up question cannot be blank.")
        return self
