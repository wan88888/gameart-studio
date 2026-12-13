"""Studio accounts are independent of the local Codex subscription."""

import hashlib
import hmac
import os
import secrets
import time
import uuid

from database import sessions, users
from fastapi import HTTPException
from sqlalchemy import select

TTL = 12 * 3600
ROLES = ("admin", "editor", "viewer")


def team():
    return os.getenv("STUDIO_TEAM") == "1"


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    value = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=2, maxmem=64 * 1024 * 1024
    )
    return salt + ":" + value.hex()


def create(conn, name, password, role):
    name = name.strip()
    if not 1 <= len(name) <= 40 or role not in ROLES or not 12 <= len(password) <= 256:
        raise ValueError("请填写用户名、有效角色和 12 至 256 位密码")
    if conn.scalar(select(users.c.id).where(users.c.name == name)):
        raise ValueError("用户名已存在")
    uid = uuid.uuid4().hex
    conn.execute(users.insert().values(id=uid, name=name, role=role, password=hash_password(password)))
    return {"id": uid, "name": name, "role": role}


def bootstrap(conn):
    if team() and not conn.scalar(select(users.c.id).limit(1)):
        if len(os.getenv("STUDIO_ADMIN_PASSWORD", "")) < 12:
            raise RuntimeError("首次启用团队模式需要至少 12 位的 STUDIO_ADMIN_PASSWORD")
        create(conn, "admin", os.getenv("STUDIO_ADMIN_PASSWORD", ""), "admin")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def login(conn, name, password):
    row = conn.execute(select(users).where(users.c.name == name.strip())).mappings().first()
    hashed = hash_password(password, row["password"].split(":")[0] if row else None)
    if not row or not hmac.compare_digest(hashed, row["password"]):
        raise HTTPException(401, "用户名或密码错误")
    token = secrets.token_urlsafe(32)
    conn.execute(sessions.delete().where(sessions.c.expires <= int(time.time())))
    conn.execute(
        sessions.insert().values(id=digest(token), user_id=row["id"], expires=int(time.time()) + TTL)
    )
    return token


def identify(conn, token):
    if not team():
        return {"id": "local", "name": "本机工作区", "role": "admin", "team": False}
    row = (
        conn.execute(
            select(users.c.id, users.c.name, users.c.role)
            .join(sessions, sessions.c.user_id == users.c.id)
            .where(sessions.c.id == digest(token), sessions.c.expires > int(time.time()))
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(401, "登录已过期，请重新登录")
    return {**row, "team": True}


def require(actor, roles):
    if actor["role"] not in roles:
        raise HTTPException(403, "当前账号无权执行此操作")
