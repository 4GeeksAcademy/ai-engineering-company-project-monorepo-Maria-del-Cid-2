from fastapi import APIRouter, Depends, HTTPException, Query, status

from pydantic import SecretStr

from app.auth.dependencies import get_current_user, oauth2_scheme
from app.auth.models import User
from app.knowledge_base.pipeline import aquery
from app.knowledge_base.schemas import (
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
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
    token: str = Depends(oauth2_scheme),
) -> KnowledgeQueryResponse:
    try:
        answer = await aquery(payload.question, user_id=current_user.id, bearer=SecretStr(token))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The knowledge agent could not complete the request.",
        ) from exc
    return KnowledgeQueryResponse(answer=answer)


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
    return {"traces": traces}
