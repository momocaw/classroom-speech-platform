"""Local accounts, password hashing and server-side role checks."""

import hashlib
import hmac
import re
import secrets
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from getpass import getpass
from pathlib import Path


DATABASE = Path(__file__).resolve().parent / "data" / "classroom.sqlite3"
MEMBER, VIP, ADMIN = "member", "vip", "admin"
ROLE_NAMES = {MEMBER: "普通用户", VIP: "VIP", ADMIN: "管理员"}
ITERATIONS = 600_000


class AccessError(ValueError):
    pass


@dataclass(frozen=True)
class Account:
    id: int
    username: str
    role: str


class AuthService:
    def __init__(self, path: Path = DATABASE):
        self.path = path
        self.sessions: dict[str, tuple[int, int]] = {}

    @contextmanager
    def connect(self, *, write: bool = False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS correction_accounts (
                           id INTEGER PRIMARY KEY,
                           username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                           role TEXT NOT NULL CHECK(role IN ('member', 'vip', 'admin')),
                           salt BLOB NOT NULL,
                           password_hash BLOB NOT NULL,
                           password_version INTEGER NOT NULL DEFAULT 0
                       )"""
                )
                if write:
                    connection.execute("BEGIN IMMEDIATE")
                yield connection
        finally:
            connection.close()

    @staticmethod
    def _hash(password: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)

    @staticmethod
    def _validate_password(password: str):
        if not 8 <= len(password) <= 128:
            raise ValueError("密码长度须为 8 至 128 个字符。")

    def _create(self, username: str, password: str, role: str):
        username = username.strip()
        if not re.fullmatch(r"[\w.-]{3,32}", username):
            raise ValueError("用户名须为 3 至 32 个字母、数字、下划线、点或连字符。")
        self._validate_password(password)
        salt = secrets.token_bytes(16)
        digest = self._hash(password, salt)
        with self.connect(write=True) as db:
            if role == ADMIN and db.execute(
                "SELECT 1 FROM correction_accounts WHERE role = ?", (ADMIN,)
            ).fetchone():
                raise AccessError("管理员已初始化。")
            try:
                db.execute(
                    "INSERT INTO correction_accounts(username, role, salt, password_hash) VALUES (?, ?, ?, ?)",
                    (username, role, salt, digest),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("用户名已被使用。") from exc

    def register(self, username: str, password: str):
        self._create(username, password, MEMBER)

    def initialize_admin(self, username: str, password: str):
        """Provision the first administrator through the local setup command."""
        self._create(username, password, ADMIN)

    def login(self, username: str, password: str) -> str:
        with self.connect() as db:
            row = db.execute(
                "SELECT * FROM correction_accounts WHERE username = ?", (username.strip(),)
            ).fetchone()
        salt = row["salt"] if row else bytes(16)
        digest = self._hash(password, salt) if len(password) <= 128 else b""
        expected = row["password_hash"] if row else bytes(32)
        if not hmac.compare_digest(digest, expected) or row is None:
            raise AccessError("用户名或密码错误。")
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (row["id"], row["password_version"])
        return token

    def logout(self, token: str | None):
        self.sessions.pop(token, None)

    def require(self, db: sqlite3.Connection, token: str | None, *roles: str) -> Account:
        account_id, version = self.sessions.get(token, (None, None))
        row = db.execute(
            "SELECT id, username, role FROM correction_accounts WHERE id = ? AND password_version = ?",
            (account_id, version),
        ).fetchone()
        if row is None:
            raise AccessError("请先登录。")
        account = Account(*row)
        if roles and account.role not in roles:
            raise AccessError("当前账号没有此操作权限。")
        return account

    def account(self, token: str | None) -> Account:
        with self.connect() as db:
            return self.require(db, token)

    def change_password(self, token: str, old: str, new: str):
        self._validate_password(new)
        salt = secrets.token_bytes(16)
        digest = self._hash(new, salt)
        with self.connect(write=True) as db:
            account = self.require(db, token)
            row = db.execute(
                "SELECT salt, password_hash FROM correction_accounts WHERE id = ?", (account.id,)
            ).fetchone()
            if len(old) > 128 or not hmac.compare_digest(
                self._hash(old, row["salt"]), row["password_hash"]
            ):
                raise AccessError("当前密码错误。")
            db.execute(
                """UPDATE correction_accounts SET salt = ?, password_hash = ?,
                       password_version = password_version + 1 WHERE id = ?""",
                (salt, digest, account.id),
            )
        account_id, version = self.sessions[token]
        self.sessions[token] = (account_id, version + 1)

    def set_role(self, token: str, username: str, role: str):
        if role not in (MEMBER, VIP):
            raise ValueError("请选择普通用户或 VIP。")
        with self.connect(write=True) as db:
            self.require(db, token, ADMIN)
            updated = db.execute(
                "UPDATE correction_accounts SET role = ? WHERE username = ? AND role <> ?",
                (role, username.strip(), ADMIN),
            )
            if updated.rowcount != 1:
                raise ValueError("未找到可修改角色的用户。")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="初始化本机纠错管理员")
    parser.add_argument("command", choices=["init-admin"])
    parser.add_argument("username")
    args = parser.parse_args()
    password = getpass("管理员密码：")
    if password != getpass("再次输入密码："):
        parser.exit(1, "两次输入的密码不一致。\n")
    try:
        AuthService().initialize_admin(args.username, password)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")
    print("管理员已初始化。")
