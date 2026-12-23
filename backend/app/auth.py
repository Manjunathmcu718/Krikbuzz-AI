import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field, field_validator

router = APIRouter(prefix="/api/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False)
hasher = PasswordHasher()


class Login(BaseModel):
    email: str
    password: str = Field(max_length=1024)


class Signup(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)
    name: str = Field(max_length=100)

    @field_validator("name")
    @classmethod
    def clean_name(cls, name: str) -> str:
        if not name.strip():
            raise ValueError("Name is required")
        return name.strip()


async def hash_password(password: str) -> str:
    # Argon2 is CPU intensive. Keep it off the event loop that streams balls.
    return await asyncio.to_thread(hasher.hash, password)


def session(user: dict, secret: str) -> dict:
    token = jwt.encode(
        {"sub": str(user["id"]), "exp": datetime.now(timezone.utc) + timedelta(days=1)},
        secret,
        algorithm="HS256",
    )
    return {"token": token, "user": user}


@router.post("/signup")
async def signup(body: Signup, request: Request):
    # The role is a SQL literal, even if the request includes a role field.
    user = await request.app.state.pool.fetchrow(
        """
        INSERT INTO users (email, password_hash, name, role)
        VALUES ($1, $2, $3, 'fan')
        ON CONFLICT (email) DO NOTHING
        RETURNING id, email, name, role
        """,
        body.email.lower(), await hash_password(body.password), body.name,
    )
    if user is None:
        raise HTTPException(409, "Email already registered")
    return session(dict(user), request.app.state.settings.jwt_secret)


@router.post("/login")
async def login(body: Login, request: Request):
    user = await request.app.state.pool.fetchrow(
        "SELECT id, email, name, role, password_hash FROM users WHERE email = $1",
        body.email.strip().lower(),
    )
    invalid = HTTPException(401, "Invalid email or password")
    if user is None:
        raise invalid
    public_user = dict(user)
    password_hash = public_user.pop("password_hash")
    try:
        await asyncio.to_thread(hasher.verify, password_hash, body.password)
    except VerificationError:
        raise invalid from None
    return session(public_user, request.app.state.settings.jwt_secret)


async def current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> dict:
    unauthorized = HTTPException(
        401, "Invalid or missing token", headers={"WWW-Authenticate": "Bearer"}
    )
    if credentials is None:
        raise unauthorized
    try:
        payload = jwt.decode(
            credentials.credentials,
            request.app.state.settings.jwt_secret,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
        user_id = UUID(payload["sub"])
    except (jwt.InvalidTokenError, ValueError):
        raise unauthorized from None

    # Read the role on every protected request so changes take effect immediately.
    user = await request.app.state.pool.fetchrow(
        "SELECT id, email, name, role FROM users WHERE id = $1", user_id
    )
    if user is None:
        raise unauthorized
    return dict(user)


async def require_admin(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "Admin access required")
    return user
