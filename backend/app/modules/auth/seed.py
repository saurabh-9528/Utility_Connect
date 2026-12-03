"""Interactive CLI for idempotent initial ADMIN user bootstrap."""

import argparse
import asyncio
import getpass
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import DatabaseConnectionError, dispose_engine, get_session_factory
from app.core.security import hash_password
from app.modules.auth.models import User, UserRole
from app.modules.auth.schemas import LoginRequest

_MIN_PASSWORD_LEN = 12
_MAX_PASSWORD_LEN = 128
_MAX_FULL_NAME_LEN = 150


@dataclass(frozen=True, slots=True)
class SeedResult:
    """Outcome of an Admin bootstrap attempt without exposing credentials."""

    status: Literal["created", "already_exists"]
    email: str


def validate_full_name(raw_full_name: str) -> str:
    """Trim and validate full_name against the User.full_name column bounds."""
    if not isinstance(raw_full_name, str):
        raise ValueError("Full name must be a string.")
    stripped = raw_full_name.strip()
    if not stripped or len(stripped) > _MAX_FULL_NAME_LEN:
        raise ValueError(
            f"Full name must be between 1 and {_MAX_FULL_NAME_LEN} characters."
        )
    return stripped


def validate_bootstrap_password(password: str, confirm_password: str) -> str:
    """Validate password length (12-128) and confirmation without trimming whitespace."""
    if len(password) < _MIN_PASSWORD_LEN or len(password) > _MAX_PASSWORD_LEN:
        raise ValueError(
            f"Password must be between {_MIN_PASSWORD_LEN} and {_MAX_PASSWORD_LEN} characters."
        )
    if password != confirm_password:
        raise ValueError("Password confirmation does not match.")
    return password


async def seed_admin_user(
    db: AsyncSession,
    *,
    email: str,
    full_name: str,
    password: str,
) -> SeedResult:
    """Idempotently create an active ADMIN user without overwriting existing accounts."""
    normalized_email = LoginRequest.normalize_and_validate_email(email)
    normalized_name = validate_full_name(full_name)
    if len(password) < _MIN_PASSWORD_LEN or len(password) > _MAX_PASSWORD_LEN:
        raise ValueError(
            f"Password must be between {_MIN_PASSWORD_LEN} and {_MAX_PASSWORD_LEN} characters."
        )

    existing = (
        await db.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if existing is not None:
        return SeedResult(status="already_exists", email=normalized_email)

    admin = User(
        email=normalized_email,
        password_hash=hash_password(password),
        full_name=normalized_name,
        role=UserRole.ADMIN.value,
        is_active=True,
    )
    db.add(admin)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return SeedResult(status="already_exists", email=normalized_email)
    except Exception:
        await db.rollback()
        raise

    return SeedResult(status="created", email=normalized_email)


def _prompt_interactive_password() -> str:
    """Prompt for and confirm the Admin password on an interactive terminal."""
    if not sys.stdin.isatty():
        raise RuntimeError(
            "Interactive terminal is required to enter the Admin password securely."
        )
    password = getpass.getpass("Admin password: ")
    confirm = getpass.getpass("Confirm admin password: ")
    return validate_bootstrap_password(password, confirm)


async def _execute_seed(email: str, full_name: str, password: str) -> SeedResult:
    """Validate settings, open an AsyncSession, run seed_admin_user, and dispose engine."""
    get_settings()
    session_factory = get_session_factory()
    try:
        async with session_factory() as db:
            return await seed_admin_user(
                db,
                email=email,
                full_name=full_name,
                password=password,
            )
    finally:
        await dispose_engine()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.modules.auth.seed",
        description="Idempotently bootstrap an initial ADMIN user.",
    )
    parser.add_argument("--email", required=True, help="Admin email address.")
    parser.add_argument("--full-name", required=True, help="Admin full name.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for initial Admin user bootstrap."""
    args = _build_parser().parse_args(argv)
    try:
        normalized_email = LoginRequest.normalize_and_validate_email(args.email)
        normalized_name = validate_full_name(args.full_name)
        password = _prompt_interactive_password()
        result = asyncio.run(_execute_seed(normalized_email, normalized_name, password))
    except (ValueError, RuntimeError, EOFError, KeyboardInterrupt) as exc:
        print(f"Admin bootstrap aborted: {exc}", file=sys.stderr)
        return 1
    except ValidationError:
        print("Admin bootstrap failed: invalid application configuration.", file=sys.stderr)
        return 1
    except DatabaseConnectionError as exc:
        print(f"Admin bootstrap failed: {exc}", file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError) as exc:
        print(
            f"Admin bootstrap failed due to database error ({type(exc).__name__}).",
            file=sys.stderr,
        )
        return 1

    if result.status == "created":
        print(f"Admin user created for {result.email}.")
    else:
        print(f"User already exists for {result.email}; no changes made.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
