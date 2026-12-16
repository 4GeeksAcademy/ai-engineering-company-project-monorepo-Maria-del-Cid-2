from typing import Literal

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
    """Candidate memory item; it is shown to the user but not persisted here."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["procedure_correction", "client_preference", "incident_pattern"]
    content: str = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=240)
    customer_name: str | None = Field(default=None, max_length=160)

    @model_validator(mode="after")
    def client_preference_has_customer(self) -> "MemoryProposal":
        if self.kind == "client_preference" and not self.customer_name:
            raise ValueError("A client preference must identify the client organization.")
        return self


class KnowledgeQueryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1)
    memory_proposal: MemoryProposal | None = None
