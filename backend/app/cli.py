"""Admin command line.

python -m app.cli migrate                      apply database migrations
python -m app.cli create-superadmin --email x  password from NDR_ADMIN_PASSWORD or prompt
python -m app.cli seed-demo                    synthetic demo brands/users (free_dev only)
"""

import argparse
import asyncio
import getpass
import os
import secrets
import sys

from sqlalchemy import select

from app.core.config import Profile, get_settings
from app.core.rbac import Role
from app.core.security import hash_password
from app.db.session import create_engine, create_session_factory, set_tenant
from app.models import Brand, Membership, User
from app.services.passwords import check_password_policy


def migrate() -> None:
    from pathlib import Path

    from alembic.config import Config

    from alembic import command

    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent.parent / "alembic"))
    command.upgrade(cfg, "head")


async def create_superadmin(email: str, name: str) -> None:
    settings = get_settings()
    password = os.environ.get("NDR_ADMIN_PASSWORD") or getpass.getpass("Password for super admin: ")
    check_password_policy(settings, password, email)
    engine = create_engine(settings)
    async with create_session_factory(engine)() as s:
        await set_tenant(s, None, bypass=True)
        user = await s.scalar(select(User).where(User.email == email.lower()))
        if user:
            user.is_super_admin, user.password_hash = True, hash_password(password)
        else:
            s.add(
                User(
                    email=email.lower(),
                    full_name=name,
                    password_hash=hash_password(password),
                    is_super_admin=True,
                )
            )
        await s.commit()
    await engine.dispose()
    print(f"Super admin ready: {email.lower()}")


async def seed_demo() -> None:
    """Creates two fictional brands and one user per role. Synthetic data only."""
    settings = get_settings()
    if settings.app_profile != Profile.FREE_DEV:
        sys.exit("seed-demo is only allowed in the free_dev profile")
    password = os.environ.get("NDR_DEMO_PASSWORD") or secrets.token_urlsafe(12)
    engine = create_engine(settings)
    async with create_session_factory(engine)() as s:
        await set_tenant(s, None, bypass=True)
        if await s.scalar(select(Brand).where(Brand.slug == "demo-fashion")):
            sys.exit("Demo data already exists")
        pw = hash_password(password)
        brands = {
            "demo-fashion": Brand(name="Demo Fashion Co", slug="demo-fashion", default_language="hi"),
            "demo-electronics": Brand(name="Demo Electronics", slug="demo-electronics", default_language="gu"),
        }
        s.add_all(brands.values())
        s.add(
            User(
                email="superadmin@demo.example.com",
                full_name="Demo Super Admin",
                password_hash=pw,
                is_super_admin=True,
            )
        )
        await s.flush()
        people = [
            ("admin@fashion.demo.example.com", "demo-fashion", Role.BRAND_ADMIN),
            ("ops@fashion.demo.example.com", "demo-fashion", Role.OPS_MANAGER),
            ("agent@fashion.demo.example.com", "demo-fashion", Role.CALLING_AGENT),
            ("analyst@fashion.demo.example.com", "demo-fashion", Role.ANALYST),
            ("admin@electronics.demo.example.com", "demo-electronics", Role.BRAND_ADMIN),
        ]
        for email, slug, role in people:
            u = User(email=email, full_name=email.split("@")[0].title(), password_hash=pw)
            s.add(u)
            await s.flush()
            s.add(Membership(user_id=u.id, brand_id=brands[slug].id, role=role.value))
        await s.commit()
    await engine.dispose()
    print("Demo data created (synthetic). Users:")
    print("  superadmin@demo.example.com")
    for email, slug, role in people:
        print(f"  {email:40} {slug:18} {role.value}")
    if "NDR_DEMO_PASSWORD" not in os.environ:
        print(f"Shared demo password (shown once): {password}")


async def seed_models() -> None:
    from app.services.lab import seed_catalog

    settings = get_settings()
    engine = create_engine(settings)
    async with create_session_factory(engine)() as s:
        added = await seed_catalog(s)
        await s.commit()
    await engine.dispose()
    print(f"Model catalogue up to date ({added} new entries)")


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    c = sub.add_parser("create-superadmin")
    c.add_argument("--email", required=True)
    c.add_argument("--name", default="Super Admin")
    sub.add_parser("seed-demo")
    args = p.parse_args()
    if args.cmd == "migrate":
        migrate()
        asyncio.run(seed_models())
    elif args.cmd == "create-superadmin":
        asyncio.run(create_superadmin(args.email, args.name))
    else:
        asyncio.run(seed_demo())


if __name__ == "__main__":
    main()
