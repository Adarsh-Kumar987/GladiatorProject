"""Password hashing, sign-in tokens, role permissions and the FastAPI auth dependency."""
import hashlib
import hmac
import secrets

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import config
from db import repository

BEARER = HTTPBearer(auto_error=False, description="The token from POST /auth/sign-in")


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_bytes(16)
    elif isinstance(salt, str):
        salt = bytes.fromhex(salt)
    iterations = config.PASSWORD_ITERATIONS
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password, stored_hash):
    try:
        scheme, iterations, salt_hex, hash_hex = str(stored_hash).split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), hash_hex)
    except (ValueError, TypeError, AttributeError):
        return False


def new_token():
    return secrets.token_urlsafe(32)


def has_permission(role, permission):
    return permission in config.ROLE_PERMISSIONS.get(role, [])


def require(permission=None):
    def dependency(request: Request,
                   credentials: HTTPAuthorizationCredentials = Depends(BEARER)):
        if credentials is None or not credentials.credentials:
            raise HTTPException(status_code=401, detail=config.MSG_NOT_SIGNED_IN)
        connection = request.app.state.connection
        session = repository.get_active_session(connection, credentials.credentials, repository.now_iso())
        if session is None:
            raise HTTPException(status_code=401, detail=config.MSG_NOT_SIGNED_IN)
        if permission is not None and not has_permission(session["role"], permission):
            raise HTTPException(status_code=403, detail=config.MSG_FORBIDDEN)
        return {"user_id": session["user_id"], "username": session["username"], "role": session["role"],
                "supplier_id": session["supplier_id"], "token": session["token"]}
    return dependency
