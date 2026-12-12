"""Create a user, add a user to a company, or reset a password. There is no public sign-up.

Run from backend/:
    .venv\\Scripts\\python -m scripts.create_user analyst@example.com --company DEMO --role analyst
    .venv\\Scripts\\python -m scripts.create_user owner@example.com --superuser \\
        --company NORTH --company-name "North Traders" --role admin
    .venv\\Scripts\\python -m scripts.create_user analyst@example.com --reset-password

A new user's password is asked for at the prompt; for scripts, set FE_PASSWORD instead.
Adding an existing user to a company needs no password. If the user is already a member, the
role is changed. --company-name creates the company when no company has that code.
"""

import argparse
import getpass
import os
import sys

from app.db.session import SessionLocal
from app.models import COMPANY_ROLES
from app.services.companies import (
    CompanyError,
    add_member,
    change_role,
    create_company,
    find_company,
    membership,
)
from app.services.users import MIN_PASSWORD_LENGTH, create_user, find_by_email, set_password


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
    parser.add_argument("--company", help="company code to add the user to")
    parser.add_argument("--company-name", help="create the company with this name if needed")
    parser.add_argument("--role", choices=COMPANY_ROLES, default="analyst",
                        help="role in the company (default analyst)")  # fmt: skip
    parser.add_argument("--superuser", action="store_true",
                        help="may create companies and manage all members")  # fmt: skip
    parser.add_argument(
        "--reset-password", action="store_true", help="change the password of an existing user"
    )
    args = parser.parse_args()
    if args.company_name and not args.company:
        sys.exit("--company-name needs --company (the new company's code).")

    with SessionLocal() as db:
        user = find_by_email(db, args.email)
        if user is None and args.reset_password:
            sys.exit(f"No user with email {args.email}.")
        try:
            if user is None:
                user = create_user(db, args.email, read_password(), is_superuser=args.superuser)
                print(f"Created user {user.email}.")
            elif args.reset_password:
                set_password(user, read_password())
                print(f"Changed the password of {user.email}.")
            elif not args.company and not args.superuser:
                sys.exit(f"{user.email} already exists. Use --company or --reset-password.")
            if args.superuser and not user.is_superuser:
                user.is_superuser = True
                print(f"{user.email} is now a superuser.")

            if args.company:
                company = find_company(db, args.company)
                if company is None:
                    if not args.company_name:
                        sys.exit(f"No company with code {args.company}. Add --company-name to "
                                 "create it.")  # fmt: skip
                    company = create_company(db, args.company, args.company_name)
                    print(f"Created company {company.name} ({company.code}).")
                member = membership(db, company.id, user.id)
                if member is None:
                    add_member(db, company, user, args.role)
                    print(f"Added {user.email} to {company.name} as {args.role}.")
                elif member.role != args.role:
                    change_role(db, member, args.role)
                    print(f"Changed {user.email}'s role in {company.name} to {args.role}.")
                else:
                    print(f"{user.email} is already {args.role} in {company.name}.")
        except (ValueError, CompanyError) as error:
            sys.exit(f"Not saved: {error}.")
        db.commit()


if __name__ == "__main__":
    main()
