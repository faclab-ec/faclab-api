"""Platform operators (S8.5): who may log into the console. The platform's
team is managed here, as faclab_worker, never over HTTP. An operator is an
existing user (a global identity) with a row in `platform_operators`; the user
logs into the console with its own password.

The second factor of a user who lost the phone and the recovery codes, when
no company's administrator can reset it (S9.5): an operator, or a user of
several companies. It is audited in each of the user's companies, with the
`--by` as the actor; check who is asking first (docs/onboarding-guide.md).

Usage:
    python -m src.platform_console.cli operators
    python -m src.platform_console.cli operator-add --username ana --by NAME
    python -m src.platform_console.cli operator-remove --username ana --by NAME
    python -m src.platform_console.cli two-factor-reset --username ana --by NAME
"""

import argparse
import sys
from datetime import datetime

import structlog
from sqlalchemy import select

import src
from config import config
from src.auth.app.repositories import AuthSessionRepository, TwoFactorRepository
from src.auth.infra.models import UserModel
from src.platform_console.infra.models import PlatformOperatorModel
from src.shared.app.audit import AuditAction, AuditTrail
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
    for name, text in (
        (
            "operator-add",
            "Let an existing user log into the console (or reactivate it)",
        ),
        ("operator-remove", "Take a user's console access away"),
        (
            "two-factor-reset",
            "Remove a user's second factor and end their sessions (audited)",
        ),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--username", required=True)
        command.add_argument("--by", required=True, help="Who does it (log, audit)")
    return parser


def reset_two_factor(username: str, by: str) -> int:
    """The user's second factor and recovery codes go, every session of theirs
    ends and each of their companies' audit logs says so, in one transaction"""
    if src.wireup_container is None:
        from src.container import create_wireup_container

        src.wireup_container = create_wireup_container()
    with worker_session_maker()() as session:
        user_id = session.scalar(
            select(UserModel.id).where(UserModel.username == username)
        )
        if user_id is None:
            print(f"No user '{username}'", file=sys.stderr)
            return 1
        tenant_ids = list(
            session.scalars(
                select(MembershipModel.tenant_id)
                .where(MembershipModel.user_id == user_id)
                .order_by(MembershipModel.tenant_id)
            )
        )
        with create_sync_scope(session) as scope:
            if not scope.get(TwoFactorRepository).delete_for_user(user_id):
                print(f"'{username}' has no second factor", file=sys.stderr)
                return 1
            sessions = scope.get(AuthSessionRepository).revoke_all_for_user(
                user_id, datetime.now()
            )
        for tenant_id in tenant_ids:
            context = TenantContext(tenant_id, TenantSource.TASK, user_name=by)
            with create_sync_scope(session, tenant=context) as scope:
                scope.get(AuditTrail).record(AuditAction.USER_TWO_FACTOR_RESET, user_id)
                session.flush()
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
    if args.command == "two-factor-reset":
        return reset_two_factor(args.username, args.by)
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

        user_id = session.scalar(
            select(UserModel.id).where(UserModel.username == args.username)
        )
        if user_id is None:
            print(f"No user '{args.username}'", file=sys.stderr)
            return 1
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
    logger.info(
        "platform_operator_changed",
        action=args.command,
        username=args.username,
        by=args.by,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
