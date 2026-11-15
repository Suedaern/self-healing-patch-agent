"""Database schema management.

python scripts/migrate.py upgrade            # to head (also run automatically at startup)
python scripts/migrate.py current
python scripts/migrate.py downgrade 0003     # explicit, never automatic
python scripts/migrate.py upgrade --database-url sqlite:///./other.db
"""

from __future__ import annotations

import argparse

from app.core.config import get_settings
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import (
    current_revision,
    downgrade_database,
    head_revision,
    upgrade_database,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage the database schema (Alembic).")
    parser.add_argument("command", choices=("upgrade", "downgrade", "current", "head"))
    parser.add_argument("revision", nargs="?", default=None)
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)

    if args.command == "head":
        print(head_revision())
        return 0
    database = Database(args.database_url or get_settings().database_url)
    try:
        if args.command == "upgrade":
            print(upgrade_database(database.engine, args.revision or "head"))
        elif args.command == "downgrade":
            if not args.revision:
                parser.error("downgrade requires an explicit target revision")
            print(downgrade_database(database.engine, args.revision))
        else:
            print(current_revision(database.engine))
    finally:
        database.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
