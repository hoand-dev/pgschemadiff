"""``pgsd inspect`` — implementation of the inspect command (task P1-CLI-01).

This module exposes ``inspect_cmd``, a plain Python callable that:

1. Constructs the infrastructure objects (``Pool`` + ``PgCatalogInspector``).
2. Calls the application use case ``inspect_schema``.
3. Prints the resulting JSON to stdout and exits non-zero on error.

The Typer parameter definitions live in ``presentation.cli.main`` so that
the ``@app.command`` decorator is not duplicated here.  This keeps the
composition root in one place.
"""

from __future__ import annotations

import asyncio
import sys

import psycopg
import psycopg_pool
import typer

from application.inspect.inspect_schema import inspect_schema
from infrastructure.postgres.inspector import PgCatalogInspector
from infrastructure.postgres.pool import Pool
from presentation import composition
from presentation.i18n import t
from shared.errors import InspectionError

# Timeout (seconds) for opening the connection pool.  A short value ensures
# that a bad/unreachable DSN fails quickly instead of hanging for ~30 s.
_POOL_OPEN_TIMEOUT: float = 5.0


def inspect_cmd(conn_url: str, schemas: list[str] | None) -> None:
    """Connect to *conn_url*, inspect the schema, and print JSON to stdout.

    Parameters
    ----------
    conn_url:
        A libpq connection URL, e.g. ``postgresql://user:pass@host/db``.
    schemas:
        Optional list of schema names to restrict introspection to.
        Pass ``None`` to inspect all user schemas.

    Raises
    ------
    typer.Exit
        With code 1 when an :class:`~shared.errors.InspectionError`
        is raised, or when the underlying connection cannot be established
        (``psycopg.OperationalError`` / ``psycopg_pool.PoolTimeout``), so the
        process terminates with a non-zero exit code.
    """

    async def _run() -> str:
        async with Pool(conn_url, open_timeout=_POOL_OPEN_TIMEOUT) as pool:
            inspector = PgCatalogInspector(pool, schemas=schemas or None)
            return await inspect_schema(inspector)

    # Driver and inspection messages can carry host, user or catalog details;
    # print fixed messages only, matching ``pgsd diff``.
    try:
        json_output = asyncio.run(_run(), loop_factory=composition.EVENT_LOOP_FACTORY)
    except (psycopg.Error, psycopg_pool.PoolTimeout):
        typer.echo(t("cli.error.connection_failed"), err=True)
        raise typer.Exit(code=1) from None
    except InspectionError:
        typer.echo(t("cli.error.schema_inspection_failed"), err=True)
        raise typer.Exit(code=1) from None

    typer.echo(json_output, file=sys.stdout)
