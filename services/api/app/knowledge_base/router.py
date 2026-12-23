import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.knowledge_base.pipeline import aquery_with_proposal
from app.knowledge_base.generation import _proposal_is_allowed
from app.knowledge_base.guardrail_metrics import get_summary
from app.knowledge_base.memory_repository import (
    MemoryProposalNotFound,
    MemoryStorageUnavailable,
    PendingMemoryProposalConflict,
    SecondConfirmationRequired,
    memory_proposal_repository,
)
from app.knowledge_base.schemas import (
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
    MemoryDecisionRequest,
    MemoryProposal,
)
from app.knowledge_base.traces import TraceStorageUnavailable, trace_repository


router = APIRouter(
    prefix="/api/knowledge",
    tags=["knowledge"],
)


@router.post("/query", response_model=KnowledgeQueryResponse)
async def post_knowledge_query(
    payload: KnowledgeQueryRequest,
    current_user: User = Depends(get_current_user),
) -> KnowledgeQueryResponse:
    decision_notice = None
    memory_store_available = True
    try:
        try:
            pending = await asyncio.to_thread(memory_proposal_repository.get_pending)
        except MemoryStorageUnavailable:
            pending = None
            memory_store_available = False
        if pending is not None:
            # A normal question is not an approval signal. Close the pending
            # proposal as ambiguous, record the message, then answer normally.
            await asyncio.to_thread(
                memory_proposal_repository.resolve,
                UUID(pending["proposal_id"]),
                current_user.id,
                "discarded_ambiguous",
                payload.question,
            )
            decision_notice = (
                "La propuesta pendiente se descartó porque este mensaje no incluía "
                "una decisión explícita. Puedes continuar con tu consulta."
            )
        response = await aquery_with_proposal(
            payload.question,
            user_id=current_user.id,
        )
        if response.memory_proposal is not None and not memory_store_available:
            response = response.model_copy(update={"memory_proposal": None})
            decision_notice = (
                "La memoria no está disponible ahora, así que no se ha creado una propuesta "
                "que no podamos registrar de forma auditable."
            )
        elif response.memory_proposal is not None and _proposal_is_allowed(
            payload.question, response.memory_proposal
        ):
            try:
                stored = await asyncio.to_thread(
                    memory_proposal_repository.propose,
                    current_user.id,
                    payload.question,
                    response.memory_proposal,
                )
                response = response.model_copy(update={
                    "memory_proposal": MemoryProposal.model_validate(stored)
                })
            except PendingMemoryProposalConflict:
                response = response.model_copy(update={"memory_proposal": None})
            except MemoryStorageUnavailable:
                response = response.model_copy(update={"memory_proposal": None})
                decision_notice = (
                    "No se pudo registrar la propuesta de memoria; por seguridad no se ha "
                    "solicitado su aprobación."
                )
        if decision_notice:
            response = response.model_copy(update={"memory_decision_notice": decision_notice})
    except MemoryStorageUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Memory proposal storage is temporarily unavailable.",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The knowledge agent could not complete the request.",
        ) from exc
    return response


@router.get("/memory-proposal/pending")
def get_pending_memory_proposal(
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    """Return the single pending proposal so authenticated users can decide."""
    try:
        proposal = memory_proposal_repository.get_pending()
        if proposal is not None:
            proposal["can_confirm"] = (
                proposal["decision"] != "awaiting_second_confirmation"
                or proposal["first_decision_user_id"] != current_user.id
            )
        return {"proposal": proposal}
    except MemoryStorageUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Memory proposal storage is temporarily unavailable.",
        ) from exc


@router.post("/memory-proposal/decision")
async def decide_memory_proposal(
    payload: MemoryDecisionRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    """Record an explicit approve/reject/edit decision against its proposal."""
    try:
        pending = await asyncio.to_thread(memory_proposal_repository.get_pending)
        if pending is None or pending["proposal_id"] != str(payload.proposal_id):
            raise MemoryProposalNotFound
        decided_content = None
        if payload.decision == "edited":
            edited = MemoryProposal(
                kind=pending["kind"],
                content=(payload.edited_content or "").strip(),
                reason=pending["reason"],
                customer_name=pending["customer_name"],
                replaces_memory_id=pending["replaces_memory_id"],
            )
            if not _proposal_is_allowed(pending["origin_message"], edited):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="La edición incluye información que no se puede guardar en memoria.",
                )
            decided_content = edited.content
        decision = await asyncio.to_thread(
            memory_proposal_repository.resolve,
            payload.proposal_id,
            current_user.id,
            payload.decision,
            payload.edited_content if payload.decision == "edited" else payload.decision,
            decided_content,
        )
        continuation = None
        if payload.follow_up_question:
            try:
                continuation = await aquery_with_proposal(
                    payload.follow_up_question.strip(), user_id=current_user.id
                )
                if continuation.memory_proposal is not None:
                    try:
                        stored = await asyncio.to_thread(
                            memory_proposal_repository.propose,
                            current_user.id,
                            payload.follow_up_question.strip(),
                            continuation.memory_proposal,
                        )
                        continuation = continuation.model_copy(update={
                            "memory_proposal": MemoryProposal.model_validate(stored)
                        })
                    except (MemoryStorageUnavailable, PendingMemoryProposalConflict):
                        continuation = continuation.model_copy(update={"memory_proposal": None})
            except Exception:
                continuation = KnowledgeQueryResponse(
                    answer=(
                        "Tu decisión quedó registrada, pero no pude responder la pregunta adicional. "
                        "Puedes enviarla de nuevo."
                    ),
                    memory_decision_notice="La decisión no se perdió; la consulta adicional no se completó.",
                )
        pending_after_decision = await asyncio.to_thread(memory_proposal_repository.get_pending)
        if pending_after_decision is not None:
            pending_after_decision["can_confirm"] = (
                pending_after_decision["decision"] != "awaiting_second_confirmation"
                or pending_after_decision["first_decision_user_id"] != current_user.id
            )
        return {
            "decision": decision,
            "pending_proposal": pending_after_decision,
            "continuation": continuation,
        }
    except SecondConfirmationRequired as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La segunda confirmación debe realizarla otra persona autenticada.",
        ) from exc
    except MemoryProposalNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="La propuesta ya no está pendiente o ha caducado.",
        ) from exc
    except MemoryStorageUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Memory proposal storage is temporarily unavailable.",
        ) from exc


@router.get("/guardrails/summary")
def get_guardrail_summary(
    current_user: User = Depends(get_current_user),
) -> dict[str, dict[str, int]]:
    """Return this user's process-local aggregate activation counts only."""
    return {"activations": get_summary(current_user.id)}


@router.get("/traces")
def get_knowledge_traces(
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
) -> dict[str, object]:
    try:
        traces = trace_repository.list_for_user(current_user.id, limit=limit)
    except TraceStorageUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Trace storage is temporarily unavailable.",
        ) from exc
    # Legacy records may contain content captured before metadata-only tracing.
    sanitized = [
        {"trace_id": trace["trace_id"], "created_at": trace["created_at"], "events": trace["events"]}
        for trace in traces
    ]
    return {"traces": sanitized}
