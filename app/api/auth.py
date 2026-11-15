import hmac
from fastapi import APIRouter, HTTPException, status
from app.core.config import settings
from app.core.security import create_access_token
from app.schemas.contracts import LoginRequest, LoginResponse

router = APIRouter(tags=["Autenticação"])

@router.get("/health", tags=["Sistema"])
def health():
    return {"status": "ok", "service": settings.app_name, "database": "configured"}

@router.post("/auth/login", response_model=LoginResponse)
def login(payload: LoginRequest):
    if not settings.security_configured:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="A autenticação ainda não está configurada para esta instalação.")
    valid_email = hmac.compare_digest(str(payload.email).casefold(), settings.admin_email.casefold())
    valid_password = hmac.compare_digest(payload.password, settings.admin_password)
    if not (valid_email and valid_password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email ou senha inválidos")
    return {"accessToken": create_access_token(settings.admin_email), "tokenType": "bearer", "expiresIn": settings.access_token_minutes * 60, "admin": {"name": "Sofia Costa", "email": settings.admin_email, "initials": "SC"}}
