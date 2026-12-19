"""Platform operators (S8.5): who may log into the console. The platform's
team is managed here, as faclab_worker, never over HTTP. An operator is a user
(a global identity) with a row in `platform_operators`; the user logs into the
console with its own password. It needs no company (ADR-0013): a fresh
platform has no user at all, so `operator-create` makes its first operator, and
`operator-add` turns a user who already exists into one.

`operator-create` and `password-reset` ask the password twice on the
terminal; without one (a script) they read OPERATOR_PASSWORD. Never in the
arguments: they stay in the shell's history and in the process list.

The password of an operator who forgot it (QA FQA-H-6): no company may reset
it and the console asks the current one, so `password-reset` gives a new one
of their own, ends every session and is audited in each of their companies,
with the `--by` as the actor. Only for an operator; the second factor stays.

The second factor of a user who lost the phone and the recovery codes, when
no company's administrator can reset it (S9.5): an operator, or a user of
several companies. It is audited in each of the user's companies, with the
`--by` as the actor; check who is asking first (docs/onboarding-guide.md).

Usage:
    python -m src.platform_console.cli operators
    python -m src.platform_console.cli operator-create --username ana \
        --email ana@faclab.ec [--full-name "Ana Pérez"] --by NAME
    python -m src.platform_console.cli operator-add --username ana --by NAME
    python -m src.platform_console.cli operator-remove --username ana --by NAME
    python -m src.platform_console.cli password-reset --username ana --by NAME
    python -m src.platform_console.cli two-factor-reset --username ana --by NAME
"""

import argparse
import getpass
import os
import sys
from datetime import datetime
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

import src
from config import config
from src.auth.app.repositories import AuthSessionRepository, TwoFactorRepository
from src.auth.domain.exceptions import (
    EmailAlreadyExistsError,
    UsernameAlreadyExistsError,
)
from src.auth.domain.identity import normalize_identifier
from src.auth.infra.models import UserModel
from src.platform_console.app.commands.operators import (
    CreatePlatformOperatorCommand,
    CreatePlatformOperatorCommandHandler,
    ResetOperatorPasswordCommand,
    ResetOperatorPasswordCommandHandler,
)
from src.platform_console.domain.exceptions import PlatformOperatorNotFoundError
from src.platform_console.infra.models import PlatformOperatorModel
from src.shared.app.audit import AuditAction, AuditTrail
from src.shared.domain.exceptions import InvalidValueError
from src.shared.domain.tenant import TenantContext, TenantSource
from src.shared.infra.database import worker_session_maker
from src.shared.infra.events.scope import create_sync_scope
from src.shared.infra.logging import configure_logging
from src.tenancy.infra.models import MembershipModel

logger = structlog.get_logger(__name__)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.platform_console.cli",
        description="Manage the platform console's operators",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("operators", help="List the operators")
    create = commands.add_parser(
        "operator-create",
        help="Create a user without a company that may log into the console",
    )
    create.add_argument("--username", required=True)
    create.add_argument("--email", required=True)
    create.add_argument("--full-name")
    create.add_argument("--by", required=True, help="Who does it (log)")
    for name, text in (
        (
            "operator-add",
            "Let an existing user log into the console (or reactivate it)",
        ),
        ("operator-remove", "Take a user's console access away"),
        (
            "password-reset",
            "Give an operator who forgot it a new password of their own and end "
            "their sessions (asks the password; audited)",
        ),
        (
            "two-factor-reset",
            "Remove a user's second factor and end their sessions (audited)",
        ),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--username", required=True)
        command.add_argument("--by", required=True, help="Who does it (log, audit)")
    return parser


def _container() -> None:
    if src.wireup_container is None:
        from src.container import create_wireup_container

        src.wireup_container = create_wireup_container()


def _new_password() -> str | None:
    """The operator's password: OPERATOR_PASSWORD, or asked twice on the
    terminal without echo"""
    password = os.environ.get("OPERATOR_PASSWORD", "")
    if password:
        return password
    if not sys.stdin.isatty():
        print(
            "No terminal to ask the password on: set OPERATOR_PASSWORD",
            file=sys.stderr,
        )
        return None
    password = getpass.getpass("Password: ")
    if getpass.getpass("Repeat the password: ") != password:
        print("The passwords differ: nothing was done", file=sys.stderr)
        return None
    return password


def create_operator(username: str, email: str, full_name: str | None, by: str) -> int:
    """A user without a company and its operator row, in one transaction"""
    password = _new_password()
    if password is None:
        return 1
    _container()
    with worker_session_maker()() as session:
        try:
            with create_sync_scope(session) as scope:
                scope.get(CreatePlatformOperatorCommandHandler).handle(
                    CreatePlatformOperatorCommand(
                        username=username,
                        email=email,
                        password=password,
                        full_name=full_name,
                    )
                )
        except (UsernameAlreadyExistsError, EmailAlreadyExistsError) as error:
            print(
                f"{error.message}: an existing user becomes an operator with "
                "operator-add",
                file=sys.stderr,
            )
            return 1
        except InvalidValueError as error:
            # A weak password (its reason) or an invalid email
            print(f"{error.message}: nothing was created", file=sys.stderr)
            return 1
        session.commit()
    # The email is personal data: it stays out of the log (S8.7)
    logger.info(
        "platform_operator_changed",
        action="operator-create",
        username=username,
        by=by,
    )
    return 0


def _tenants_of(session: Session, user_id: int) -> list[UUID]:
    """The companies where the user has a membership, for their audit logs"""
    return list(
        session.scalars(
            select(MembershipModel.tenant_id)
            .where(MembershipModel.user_id == user_id)
            .order_by(MembershipModel.tenant_id)
        )
    )


def _audit_everywhere(
    session: Session, tenant_ids: list[UUID], action: AuditAction, user_id: int, by: str
) -> None:
    """One entry in each company's audit log, with `--by` as the actor"""
    for tenant_id in tenant_ids:
        context = TenantContext(tenant_id, TenantSource.TASK, user_name=by)
        with create_sync_scope(session, tenant=context) as scope:
            scope.get(AuditTrail).record(action, user_id)
            session.flush()


def reset_password(username: str, by: str) -> int:
    """An operator's new password, the end of their sessions and an entry in
    each of their companies' audit logs, in one transaction"""
    password = _new_password()
    if password is None:
        return 1
    _container()
    with worker_session_maker()() as session:
        try:
            with create_sync_scope(session) as scope:
                result = scope.get(ResetOperatorPasswordCommandHandler).handle(
                    ResetOperatorPasswordCommand(username=username, password=password)
                )
        except PlatformOperatorNotFoundError:
            print(
                f"'{username}' is not a platform operator: their companies' "
                "administrators reset their password",
                file=sys.stderr,
            )
            return 1
        except InvalidValueError as error:
            # A weak password: its reason
            print(f"{error.message}: nothing was changed", file=sys.stderr)
            return 1
        tenant_ids = _tenants_of(session, result["user_id"])
        _audit_everywhere(
            session, tenant_ids, AuditAction.USER_PASSWORD_RESET, result["user_id"], by
        )
        session.commit()
    # Never the password nor the email (S8.7)
    logger.info(
        "operator_password_reset",
        username=username,
        by=by,
        tenants=len(tenant_ids),
        sessions=result["sessions"],
    )
    return 0


def reset_two_factor(username: str, by: str) -> int:
    """The user's second factor and recovery codes go, every session of theirs
    ends and each of their companies' audit logs says so, in one transaction"""
    _container()
    with worker_session_maker()() as session:
        user_id = session.scalar(
            select(UserModel.id).where(UserModel.username == username)
        )
        if user_id is None:
            print(f"No user '{username}'", file=sys.stderr)
            return 1
        tenant_ids = _tenants_of(session, user_id)
        with create_sync_scope(session) as scope:
            if not scope.get(TwoFactorRepository).delete_for_user(user_id):
                print(f"'{username}' has no second factor", file=sys.stderr)
                return 1
            sessions = scope.get(AuthSessionRepository).revoke_all_for_user(
                user_id, datetime.now()
            )
        _audit_everywhere(
            session, tenant_ids, AuditAction.USER_TWO_FACTOR_RESET, user_id, by
        )
        session.commit()
    # An operator without companies leaves only this line
    logger.info(
        "two_factor_reset",
        username=username,
        by=by,
        tenants=len(tenant_ids),
        sessions=sessions,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_logging(log_level=config.LOG_LEVEL)
    args = _parser().parse_args(argv)
    if "username" in args:
        args.username = normalize_identifier(args.username)
    if args.command == "two-factor-reset":
        return reset_two_factor(args.username, args.by)
    if args.command == "password-reset":
        return reset_password(args.username, args.by)
    if args.command == "operator-create":
        return create_operator(args.username, args.email, args.full_name, args.by)
    with worker_session_maker()() as session:
        if args.command == "operators":
            rows = session.execute(
                select(UserModel.username, PlatformOperatorModel.is_active)
                .join(
                    PlatformOperatorModel, PlatformOperatorModel.user_id == UserModel.id
                )
                .order_by(UserModel.username)
            )
            for username, active in rows:
                print(f"{username}\t{'active' if active else 'inactive'}")
            return 0

        user = session.execute(
            select(UserModel.id, UserModel.must_change_password).where(
                UserModel.username == args.username
            )
        ).first()
        if user is None:
            print(f"No user '{args.username}'", file=sys.stderr)
            return 1
        user_id, temporary_password = user
        operator = session.scalar(
            select(PlatformOperatorModel).where(
                PlatformOperatorModel.user_id == user_id
            )
        )
        if args.command == "operator-add":
            if operator is None:
                session.add(PlatformOperatorModel(user_id=user_id, is_active=True))
            else:
                operator.is_active = True
        elif operator is not None:
            operator.is_active = False
        session.commit()
    if args.command == "operator-add" and temporary_password:
        # The console refuses a temporary password (PASSWORD_CHANGE_REQUIRED)
        print(
            f"'{args.username}' still has a temporary password: they change it "
            "at their company's login before entering the console",
            file=sys.stderr,
        )
    logger.info(
        "platform_operator_changed",
        action=args.command,
        username=args.username,
        by=args.by,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
