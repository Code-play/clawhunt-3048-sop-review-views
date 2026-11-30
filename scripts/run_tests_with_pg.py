"""Run the pytest suite against a throwaway PostgreSQL 16 container.

Usage (from the repository root):

    python scripts/run_tests_with_pg.py            # full suite
    python scripts/run_tests_with_pg.py -k overdue # extra pytest arguments

The script starts ``postgres:16-alpine`` on a free loopback port, waits until it
accepts connections, exports ``TEST_DATABASE_URL`` for the suite and removes the
container afterwards (including on failure). Nothing outside that container is
touched, which is what makes the "temporary PostgreSQL 16 instance" reproducible
on a developer machine or in CI.

If Docker is not available here, point ``TEST_DATABASE_URL`` at an empty
PostgreSQL 16 database and run ``python -m pytest`` directly.
"""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import psycopg

REPO_ROOT = Path(__file__).resolve().parents[1]
IMAGE = os.environ.get("TEST_POSTGRES_IMAGE", "postgres:16-alpine")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], check=check, capture_output=True, text=True)


def wait_ready(dsn: str, timeout_seconds: float = 90.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with psycopg.connect(dsn, connect_timeout=2) as conn:
                conn.execute("SELECT 1")
            return
        except Exception as error:  # noqa: BLE001 - readiness probe
            last_error = error
            time.sleep(0.5)
    raise RuntimeError(f"PostgreSQL did not become ready: {last_error}")


def main(argv: list[str]) -> int:
    if docker("version", "--format", "{{.Server.Version}}", check=False).returncode != 0:
        print("docker is not available; set TEST_DATABASE_URL and run pytest directly", file=sys.stderr)
        return 2

    port = free_port()
    password = secrets.token_urlsafe(12)
    name = f"ch3048-pg-{secrets.token_hex(4)}"
    print(f"starting {IMAGE} as {name} on 127.0.0.1:{port}")
    docker(
        "run",
        "-d",
        "--rm",
        "--name",
        name,
        "-e",
        f"POSTGRES_PASSWORD={password}",
        "-e",
        "POSTGRES_DB=postgres",
        "-p",
        f"127.0.0.1:{port}:5432",
        IMAGE,
    )

    dsn = f"postgresql://postgres:{password}@127.0.0.1:{port}/postgres"
    env = dict(os.environ)
    env["TEST_DATABASE_URL"] = f"postgresql+psycopg://postgres:{password}@127.0.0.1:{port}/postgres"
    try:
        wait_ready(dsn)
        print("PostgreSQL 16 ready; running pytest")
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", *argv],
            cwd=str(REPO_ROOT),
            env=env,
        )
        return completed.returncode
    finally:
        docker("rm", "-f", name, check=False)
        print(f"removed container {name}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
