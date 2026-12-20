from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.ai.contracts import ProviderConfigurationError, ProviderError
from app.api.dependencies import AdminUser
from app.core.config import get_settings
from app.db.session import get_db
from app.schemas.contracts import APIError, AssistantCapabilities, AssistantRequest, AssistantResponse
from app.services.assistant import answer_question

router = APIRouter(prefix="/assistant", tags=["Assistente e IA"])
DB = Annotated[Session, Depends(get_db)]

@router.get("/capabilities", response_model=AssistantCapabilities)
def capabilities(admin: AdminUser):
    settings = get_settings()
    return {"publicWebSearchAvailable": bool(settings.assistant_web_search_enabled and settings.tavily_api_key)}

@router.post("/ask", response_model=AssistantResponse, responses={502: {"model": APIError}, 503: {"model": APIError}})
def ask(payload: AssistantRequest, db: DB, admin: AdminUser):
    try:
        history = [message.model_dump() for message in payload.history]
        return answer_question(db, payload.question, payload.customer_id, conversation_history=history,
            allow_web_search=payload.allow_web_search)
    except ProviderConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ProviderError as exc:
        if exc.status_code == 503:
            detail = "O serviço externo de IA está temporariamente indisponível. Tente novamente mais tarde."
            if exc.detail:
                detail += f" Detalhe do fornecedor: {exc.detail}"
            raise HTTPException(status_code=503, detail=detail) from exc
        raise HTTPException(status_code=502, detail="O serviço de IA está indisponível. Verifique provider, chave, modelo e conectividade.") from exc
