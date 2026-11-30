"""Seed a database with one of the fictitious datasets, for manual inspection.

Usage:

    export DATABASE_URL=postgresql+psycopg://postgres:secret@127.0.0.1:5432/sop_review
    alembic upgrade head
    python scripts/seed_demo.py --dataset hand-calc
    psql "$DATABASE_URL" -c "SELECT * FROM mv_sop_completion_weekly ORDER BY iso_week, site_id"

Datasets: ``hand-calc`` (6 instances, small numbers), ``weekly`` (200 instances,
12 ISO weeks) and ``fact-rules`` (every boundary case of the fact view).

The data is fictitious and deterministic: no real person or enterprise appears,
and re-running the script on a fresh database reproduces the same rows.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.db import make_engine  # noqa: E402
from tests import factory  # noqa: E402

DATASETS = {
    "hand-calc": factory.seed_hand_calc,
    "weekly": factory.seed_weekly_cohort,
    "fact-rules": factory.seed_fact_rule_cases,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=sorted(DATASETS), default="hand-calc")
    parser.add_argument(
        "--database-url",
        default=None,
        help="SQLAlchemy URL; defaults to DATABASE_URL",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="refresh mv_sop_completion_weekly after seeding",
    )
    args = parser.parse_args()

    engine = make_engine(args.database_url)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        dataset = DATASETS[args.dataset](session)
        if args.refresh:
            session.execute(text("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_sop_completion_weekly"))
            session.commit()
        print(
            f"seeded dataset={args.dataset} instances={len(dataset.instances)} "
            f"step_runs={len(dataset.step_runs)} refreshed={bool(args.refresh)}"
        )
    finally:
        session.close()
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
