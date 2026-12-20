"""Advisory-locked PostgreSQL SQL migration runner executing versioned DDL files."""

import hashlib
from pathlib import Path
from typing import Any

from psycopg import AsyncConnection

_MIGRATION_ADVISORY_LOCK_KEY = 884_422_002


async def apply_postgres_migrations(
    conn: AsyncConnection[Any],
    migrations_dir: Path,
) -> tuple[str, ...]:
    """Acquire PostgreSQL advisory lock applying pending *.sql migrations in order."""
    applied_now: list[str] = []
    async with conn.cursor() as cur:
        await cur.execute("SELECT pg_advisory_lock(%s)", (_MIGRATION_ADVISORY_LOCK_KEY,))
        try:
            await cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version_name VARCHAR(128) PRIMARY KEY,
                    checksum_sha256 CHAR(64) NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
            await conn.commit()

            rows = await (
                await cur.execute("SELECT version_name, checksum_sha256 FROM schema_migrations")
            ).fetchall()
            existing = {str(r["version_name"]): str(r["checksum_sha256"]) for r in rows}

            sql_files = sorted(migrations_dir.glob("*.sql"))
            for sql_path in sql_files:
                sql_text = sql_path.read_text(encoding="utf-8")
                digest = hashlib.sha256(sql_text.encode("utf-8")).hexdigest()
                if sql_path.name in existing:
                    continue
                async with conn.transaction():
                    await cur.execute(sql_text)
                    await cur.execute(
                        "INSERT INTO schema_migrations (version_name, checksum_sha256) "
                        "VALUES (%s, %s)",
                        (sql_path.name, digest),
                    )
                applied_now.append(sql_path.name)
        finally:
            await cur.execute("SELECT pg_advisory_unlock(%s)", (_MIGRATION_ADVISORY_LOCK_KEY,))
            await conn.commit()
    return tuple(applied_now)
