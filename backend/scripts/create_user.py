"""Create a user, or reset an existing user's password. There is no public sign-up.

Run from backend/:
    .venv\\Scripts\\python -m scripts.create_user analyst@example.com --role analyst

The password is asked for at the prompt. For scripts, set FE_PASSWORD instead.
"""

import argparse
import getpass
import os
import sys

from app.db.session import SessionLocal
from app.services.users import (
    MIN_PASSWORD_LENGTH,
    ROLES,
    create_user,
    find_by_email,
    set_password,
)


def read_password() -> str:
    if password := os.environ.get("FE_PASSWORD"):
        return password
    password = getpass.getpass(f"Password (at least {MIN_PASSWORD_LENGTH} characters): ")
    if password != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    return password


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("email")
    parser.add_argument("--role", choices=ROLES, default="analyst")
    parser.add_argument(
        "--reset-password", action="store_true", help="change the password of an existing user"
    )
    args = parser.parse_args()

    with SessionLocal() as db:
        existing = find_by_email(db, args.email)
        if existing and not args.reset_password:
            sys.exit(f"{existing.email} already exists. Use --reset-password to change it.")
        if not existing and args.reset_password:
            sys.exit(f"No user with email {args.email}.")

        password = read_password()
        try:
            if existing:
                set_password(existing, password)
                user = existing
            else:
                user = create_user(db, args.email, password, args.role)
        except ValueError as error:
            sys.exit(f"Not saved: {error}.")
        db.commit()
        print(f"Saved {user.email} ({user.role}).")


if __name__ == "__main__":
    main()
