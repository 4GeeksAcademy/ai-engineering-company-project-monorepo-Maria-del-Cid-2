from fastapi import APIRouter, Depends

from app.auth.dependencies import get_current_user
from app.knowledge_base.pipeline import query
from app.knowledge_base.schemas import (
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
)


router = APIRouter(
    prefix="/api/knowledge",
    tags=["knowledge"],
    dependencies=[Depends(get_current_user)],
)


@router.post("/query", response_model=KnowledgeQueryResponse)
def post_knowledge_query(
    payload: KnowledgeQueryRequest,
) -> KnowledgeQueryResponse:
    return KnowledgeQueryResponse(answer=query(payload.question))
