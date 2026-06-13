from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from common.auth.deps import CurrentUser
from app.schemas.auth import Token, UserLogin, UserMe, UserRegister
from common.auth.password import hash_password, verify_password
from common.auth.tokens import create_access_token
from common.db.mysql import AsyncSessionLocal

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserMe,
    status_code=status.HTTP_201_CREATED,
    summary="用户注册",
    description="注册新账号，返回用户信息。用户名/邮箱唯一，密码 bcrypt 加密存储。",
)
async def register(user_data: UserRegister):
    password_hash = hash_password(user_data.password)
    async with AsyncSessionLocal() as session, session.begin():
        await session.execute(
            text(
                """
                INSERT INTO users (username, email, password_hash, role)
                VALUES (:username, :email, :password_hash, 'user')
                """
            ),
            {"username": user_data.username, "email": user_data.email, "password_hash": password_hash},
        )
        id_result = await session.execute(text("SELECT LAST_INSERT_ID()"))
        user_id = int(id_result.scalar_one())
        await session.commit()
    return UserMe(id=user_id, username=user_data.username, email=user_data.email, role="user", is_active=True)


@router.post(
    "/login",
    response_model=Token,
    summary="用户登录",
    description="用户名+密码登录，返回 JWT access_token（有效期 7 天）。后续所有业务接口需在 Header 带 `Authorization: Bearer <token>`。",
)
async def login(credentials: UserLogin):
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            text("SELECT id, username, email, role, password_hash FROM users WHERE username = :username LIMIT 1"),
            {"username": credentials.username},
        )
        row = result.mappings().first()

    if row is None or not verify_password(credentials.password, str(row["password_hash"])):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    token = create_access_token(dict(row))
    return Token(access_token=token, token_type="bearer")


@router.get(
    "/me",
    response_model=UserMe,
    summary="当前登录用户信息",
    description="返回当前 JWT 对应的用户信息，可用于前端初始化用户状态。",
)
async def get_me(current_user: CurrentUser):
    return UserMe(
        id=current_user["id"],
        username=current_user["username"],
        email=current_user["email"],
        role=current_user["role"],
        is_active=True,
    )
