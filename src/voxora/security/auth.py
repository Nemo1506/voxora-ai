"""HMAC-SHA256 bearer tokens, tenant API keys, and credential verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from voxora.domain.exceptions import AuthError
from voxora.domain.models import AuthenticatedUser, Role
from voxora.storage.database import Database
from voxora.storage.seed import hash_api_key, hash_password


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + pad).encode("ascii"))


class AuthService:
    def __init__(self, db: Database, secret_key: str, token_ttl_s: int = 86400) -> None:
        self.db = db
        self.secret_key = secret_key.encode("utf-8")
        self.token_ttl_s = token_ttl_s

    def issue_token(self, user: AuthenticatedUser) -> str:
        header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "AGV"}).encode("utf-8"))
        now = int(time.time())
        payload = _b64url_encode(
            json.dumps(
                {
                    "sub": user.user_id,
                    "email": user.email,
                    "name": user.full_name,
                    "tid": user.tenant_id,
                    "tname": user.tenant_name,
                    "role": user.role.value,
                    "iat": now,
                    "exp": now + self.token_ttl_s,
                }
            ).encode("utf-8")
        )
        signing_input = f"{header}.{payload}".encode("ascii")
        sig = _b64url_encode(hmac.new(self.secret_key, signing_input, hashlib.sha256).digest())
        return f"{header}.{payload}.{sig}"

    def verify_token(self, token: str) -> AuthenticatedUser:
        parts = token.strip().split(".")
        if len(parts) != 3:
            raise AuthError("Malformed bearer token.")
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = _b64url_encode(hmac.new(self.secret_key, signing_input, hashlib.sha256).digest())
        if not hmac.compare_digest(sig_b64, expected_sig):
            raise AuthError("Invalid token signature.")
        try:
            payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        except Exception as exc:
            raise AuthError("Invalid token payload.") from exc
        if int(payload.get("exp", 0)) < int(time.time()):
            raise AuthError("Token expired.")
        return AuthenticatedUser(
            user_id=payload["sub"],
            email=payload["email"],
            full_name=payload["name"],
            tenant_id=payload["tid"],
            tenant_name=payload["tname"],
            role=Role(payload["role"]),
            auth_method="bearer",
        )

    def authenticate_credentials(self, email: str, password: str) -> AuthenticatedUser:
        row = self.db.fetch_one(
            """
            SELECT u.user_id, u.email, u.full_name, u.role, u.password_hash,
                   u.tenant_id, t.name AS tenant_name
            FROM users u
            JOIN tenants t ON t.tenant_id = u.tenant_id
            WHERE lower(u.email) = lower(?)
            """,
            (email.strip(),),
        )
        if not row:
            raise AuthError("Invalid email or password.")
        candidate = hash_password(password)
        if not hmac.compare_digest(candidate, row["password_hash"]):
            raise AuthError("Invalid email or password.")
        return AuthenticatedUser(
            user_id=row["user_id"],
            email=row["email"],
            full_name=row["full_name"],
            tenant_id=row["tenant_id"],
            tenant_name=row["tenant_name"],
            role=Role(row["role"]),
            auth_method="password",
        )

    def authenticate_api_key(self, raw_key: str) -> AuthenticatedUser:
        key_hash = hash_api_key(raw_key.strip())
        row = self.db.fetch_one(
            "SELECT tenant_id, name FROM tenants WHERE api_key_hash = ?",
            (key_hash,),
        )
        if not row:
            raise AuthError("Invalid API key.")
        return AuthenticatedUser(
            user_id=f"apikey:{row['tenant_id']}",
            email=f"api@{row['tenant_id']}.internal",
            full_name=f"{row['name']} Service Account",
            tenant_id=row["tenant_id"],
            tenant_name=row["name"],
            role=Role.ADMIN,
            auth_method="api_key",
        )
