from typing import Annotated
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from app.core.config import settings
from app.core.security import verify_access_token

bearer_scheme = HTTPBearer(auto_error=False, description="Token assinado emitido por POST /api/v1/auth/login.")

def require_admin(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None) -> str:
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Autenticação Bearer necessária", headers={"WWW-Authenticate": "Bearer"})
    email = verify_access_token(credentials.credentials)
    if email.casefold() != settings.admin_email.casefold():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Acesso restrito ao administrador")
    return email

AdminUser = Annotated[str, Depends(require_admin)]
