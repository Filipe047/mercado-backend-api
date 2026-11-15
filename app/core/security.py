import base64, hashlib, hmac, json, time
from fastapi import HTTPException, status
from app.core.config import settings

def create_access_token(email: str) -> str:
    payload = {"sub": email, "exp": int(time.time()) + settings.access_token_minutes * 60}
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=")
    signature = hmac.new(settings.secret_key.encode(), body, hashlib.sha256).digest()
    sig = base64.urlsafe_b64encode(signature).rstrip(b"=")
    return f"{body.decode()}.{sig.decode()}"

def verify_access_token(token: str) -> str:
    try:
        body_text, signature_text = token.split(".", 1)
        body = body_text.encode()
        expected = hmac.new(settings.secret_key.encode(), body, hashlib.sha256).digest()
        supplied = base64.urlsafe_b64decode(signature_text + "=" * (-len(signature_text) % 4))
        if not hmac.compare_digest(expected, supplied):
            raise ValueError("invalid signature")
        payload = json.loads(base64.urlsafe_b64decode(body_text + "=" * (-len(body_text) % 4)))
        if int(payload["exp"]) < int(time.time()) or not isinstance(payload["sub"], str):
            raise ValueError("expired token")
        return payload["sub"]
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token ausente, inválido ou expirado", headers={"WWW-Authenticate": "Bearer"}) from exc
