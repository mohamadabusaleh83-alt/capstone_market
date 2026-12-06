"""
Safe CLI tool to provision an initial legitimate Admin account in Capstone Market.

Usage (from backend/ directory):
  python create_admin.py --name "System Admin" --email admin@university.edu
  python create_admin.py --name "System Admin" --email admin@university.edu --password-env ADMIN_BOOTSTRAP_PASSWORD

Security rules:
- Never contains hardcoded passwords or default Admin credentials.
- Never accepts a plaintext --password CLI flag (prevents shell-history leaks).
- Never overwrites an existing account's password or silently promotes existing users.
- Validates email format, name length (2-100), and password length (8-128).
"""
import argparse
import getpass
import os
import re
import sys

import bcrypt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from database import Base, SessionLocal, engine  # noqa: E402
import models  # noqa: E402

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _hash_password_bcrypt(password: str) -> str:
    pwd_bytes = password.encode("utf-8")[:72]
    return bcrypt.hashpw(pwd_bytes, bcrypt.gensalt()).decode("utf-8")


def provision_admin(*, full_name: str, email: str, password: str, db=None) -> models.User:
    clean_name = (full_name or "").strip()
    clean_email = (email or "").strip().lower()
    raw_password = password or ""

    if len(clean_name) < 2 or len(clean_name) > 100:
        raise ValueError("Full name must be between 2 and 100 characters.")
    if not clean_email or len(clean_email) > 120 or not EMAIL_RE.match(clean_email):
        raise ValueError("A valid email address (max 120 characters) is required.")
    if len(raw_password) < 8 or len(raw_password) > 128:
        raise ValueError("Password must be between 8 and 128 characters.")

    owns_session = db is None
    if owns_session:
        Base.metadata.create_all(bind=engine)
        db = SessionLocal()

    try:
        existing = db.query(models.User).filter(models.User.email == clean_email).first()
        if existing:
            raise ValueError(f"User with email '{clean_email}' already exists (id={existing.id}, role={existing.role}). Refusing to overwrite.")

        admin = models.User(
            full_name=clean_name,
            email=clean_email,
            password_hash=_hash_password_bcrypt(raw_password),
            role="admin",
            skills="",
            is_active=True,
            token_version=0,
        )
        db.add(admin)
        db.flush()

        audit = models.AuditLog(
            actor_id=admin.id,
            actor_name=admin.full_name,
            actor_email=admin.email,
            actor_role="system",
            action="admin_provisioned_cli",
            target_type="user",
            target_id=admin.id,
            target_label=f"{admin.full_name} ({admin.email})",
            details_before=None,
            details_after='{"role": "admin", "is_active": true}',
        )
        db.add(audit)
        db.commit()
        db.refresh(admin)
        return admin
    except Exception:
        db.rollback()
        raise
    finally:
        if owns_session:
            db.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Safely create an Admin account for Capstone Market.")
    parser.add_argument("--name", help="Admin full name (2-100 chars)")
    parser.add_argument("--email", help="Admin email address")
    parser.add_argument(
        "--password-env",
        help="Name of environment variable holding the Admin password (instead of interactive prompt)",
    )
    args = parser.parse_args(argv)

    full_name = args.name or input("Admin full name: ")
    email = args.email or input("Admin email: ")

    if args.password_env:
        password = os.getenv(args.password_env, "")
        if not password:
            print(f"Error: environment variable '{args.password_env}' is empty or unset.", file=sys.stderr)
            return 1
    else:
        p1 = getpass.getpass("Admin password (min 8 chars): ")
        p2 = getpass.getpass("Confirm Admin password: ")
        if p1 != p2:
            print("Error: passwords do not match.", file=sys.stderr)
            return 1
        password = p1

    try:
        admin = provision_admin(full_name=full_name, email=email, password=password)
    except ValueError as exc:
        print(f"Validation error: {exc}", file=sys.stderr)
        return 1

    print(f"Created Admin user id={admin.id}, email={admin.email}, role={admin.role}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
