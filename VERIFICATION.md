# Verification record - S6-SOPR-002 (ClawHunt #3048)

Criterion -> command -> expected -> measured, executed on the delivered
repository. Copy the commands verbatim to reproduce.

## Environment

| item | value |
| --- | --- |
| PostgreSQL | 16.15 (Debian build, `pgvector/pgvector:pg16` image; also verified with `postgres:16-alpine`) |
| Python | 3.13.14 |
| alembic | 1.20.1 |
| SQLAlchemy | 2.1.9 |
| psycopg | 3.3.9 |
| pytest | 9.2.0 |
| database used for the manual run | throwaway container `ch3048-pg`, database `verify_3048` |
| data | fictitious only; generated from a fixed UUID namespace with invented names |

Reproduce the whole suite, including the temporary PostgreSQL 16 instance:

```bash
python scripts/run_tests_with_pg.py -v
```

Measured:

```
starting postgres:16-alpine as ch3048-pg-92ac2726 on 127.0.0.1:61451
PostgreSQL 16 ready; running pytest
...................                                                      [100%]
19 passed in 8.48s
removed container ch3048-pg-92ac2726
```

Manual run against the existing container (`TEST_DATABASE_URL=postgresql+psycopg://postgres:***@127.0.0.1:55499/postgres python -m pytest -v`):

```
tests/test_completion_rates.py ...                                       [ 15%]
tests/test_fact_view.py ....                                             [ 36%]
tests/test_migrations.py .....                                           [ 63%]
tests/test_refresh_concurrently.py ....                                  [ 84%]
tests/test_zero_denominator.py ...                                       [100%]
19 passed in 8.48s
```

## Criterion 1 - `alembic upgrade head` and `downgrade -1` succeed, both views dropped

```bash
export DATABASE_URL=postgresql+psycopg://postgres:***@127.0.0.1:55499/verify_3048
alembic upgrade head
alembic current
alembic downgrade -1
psql "$DATABASE_URL" -c "SELECT to_regclass('public.v_sop_instance_fact') AS fact_view,
          to_regclass('public.mv_sop_completion_weekly') AS weekly_mv,
          to_regprocedure('public.refresh_sop_review_views()') AS refresh_fn,
          to_regclass('public.sop_instance') AS base_table"
alembic upgrade head
```

Measured - upgrade:

```
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_stub_sop_engine, Stub source tables ...
INFO  [alembic.runtime.migration] Running upgrade 0001_stub_sop_engine -> 0002_sop_review_views, Statistical views ...
0002_sop_review_views (head)
```

Measured - after `downgrade -1` (revision is `0001_stub_sop_engine`):

```
 fact_view | weekly_mv | refresh_fn |  base_table
-----------+-----------+------------+--------------
           |           |            | sop_instance
(1 row)
```

Both views and the refresh function are gone; the stub base tables survive, as
intended for a one-step downgrade. `alembic upgrade head` afterwards restores the
objects (`to_regclass` returns both names again).

Also measured - full chain `downgrade base` then `upgrade head`:

```
Running downgrade 0002_sop_review_views -> 0001_stub_sop_engine ...
Running downgrade 0001_stub_sop_engine -> ...
 base_table | fact_view
------------+-----------
            |
 alembic_rows
--------------
            0
Running upgrade  -> 0001_stub_sop_engine ...
Running upgrade 0001_stub_sop_engine -> 0002_sop_review_views ...
0002_sop_review_views (head)
```

Automated: `tests/test_migrations.py` (5 cases) asserts the same round trip,
including that the five documented fact columns and the `numeric(9,4)` ratio
columns exist.

```
tests/test_migrations.py .....                                           [ 63%]
```

## Criterion 2 - pytest green, 200 instances match the hand calculation

```bash
python scripts/seed_demo.py --dataset weekly --refresh
psql "$DATABASE_URL" -c "
  SELECT (SELECT count(*) FROM sop_instance)  AS instances_total,
         (SELECT count(*) FROM sop_instance WHERE deleted_at IS NOT NULL) AS soft_deleted,
         (SELECT count(*) FROM sop_instance WHERE status = 'cancelled')   AS cancelled,
         (SELECT count(*) FROM v_sop_instance_fact)                      AS fact_rows,
         (SELECT count(*) FROM mv_sop_completion_weekly)                 AS mv_rows"
psql "$DATABASE_URL" -c "
  SELECT sum(instance_total) AS cohort_instances,
         sum(instance_completed) AS completed_instances,
         count(*) FILTER (WHERE completion_rate IS NULL) AS null_completion_groups,
         count(*) FILTER (WHERE step_skip_rate IS NULL)  AS null_skip_groups
    FROM mv_sop_completion_weekly"
```

Measured (200 seeded instances = 3 templates / 4 template versions / 2 venues /
12 ISO weeks):

```
 instances_total | soft_deleted | cancelled | fact_rows | mv_rows
-----------------+--------------+-----------+-----------+---------
             200 |            8 |        18 |       174 |      96

 cohort_instances | completed_instances | null_completion_groups | null_skip_groups
------------------+---------------------+------------------------+------------------
              174 |                  62 |                      2 |               17
```

96 weekly rows = 4 template versions x 2 venues x 12 ISO weeks of the calendar
spine. `tests/test_completion_rates.py` recomputes all 96 rows with an independent
plain-Python implementation of the metric dictionary (`tests/expectations.py`) and
asserts every `instance_total`, `instance_completed`, `completion_rate` and
`step_skip_rate`; it additionally pins two groups whose arithmetic is written out
in the test:

| group | arithmetic | measured |
| --- | --- | --- |
| opportunity-matching v1, venue A, ISO week 41 | 0 completed / 2 instances = `0.0000`; (1+1) skipped / (4+4) steps = `0.2500` | `0.0000` / `0.2500` |
| member-onboarding v1, venue B, ISO week 46 | 2 completed / 2 instances = `1.0000`; 0 skipped / 6 steps = `0.0000` | `1.0000` / `0.0000` |

Sample of the materialized view for one venue (same query as above, restricted to
ISO weeks 37/41/44/46):

```
 iso_week | version_no | instance_total | instance_completed | completion_rate | step_skip_rate
----------+------------+----------------+--------------------+-----------------+----------------
       37 |          1 |              2 |                  2 |          1.0000 |
       41 |          1 |              2 |                  0 |          0.0000 |         0.2500
       44 |          1 |              2 |                  0 |          0.0000 |         1.0000
       46 |          1 |              2 |                  2 |          1.0000 |         0.0000
       46 |          2 |              0 |                  0 |                 |
```

Hand-calculated dataset (6 instances, 3 weeks, 2 venues), measured rows:

```
   site   | iso_year | iso_week | instance_total | instance_completed | completion_rate | step_skip_rate
----------+----------+----------+----------------+--------------------+-----------------+----------------
 09659bcf |     2026 |       37 |              2 |                  1 |          0.5000 |         0.2857
 09659bcf |     2026 |       38 |              1 |                  0 |          0.0000 |
 09659bcf |     2026 |       39 |              1 |                  1 |          1.0000 |         0.0000
 13937a62 |     2026 |       37 |              1 |                  1 |          1.0000 |         1.0000
 13937a62 |     2026 |       38 |              0 |                  0 |                 |
 13937a62 |     2026 |       39 |              0 |                  0 |                 |
```

Arithmetic for row 1: A1 completed (4 steps: 3 completed + 1 skipped) and A2 in
progress (3 steps: 1 completed + 1 skipped + 1 pending) -> completion
`1/2 = 0.5000`, skip `2/7 = 0.2857`. Row 5/6: venue B has no instance in those
weeks -> `instance_total = 0`, ratios NULL. The cancelled instance A3 is excluded:
`SELECT sum(instance_total) FROM mv_sop_completion_weekly` = 5 although the seed
inserts 6 instances.

Automated: `tests/test_completion_rates.py` (3 cases) and
`tests/test_fact_view.py` (4 cases) assert these numbers plus the fact-view
population (174 rows = 200 - 8 soft-deleted - 18 cancelled, no cancelled row, all
three owner roles present).

## Criterion 3 - denominator 0 gives NULL completion_rate, with a dedicated test

```bash
psql "$DATABASE_URL" -c "
  SELECT iso_week, version_no, instance_total, completion_rate, step_skip_rate
    FROM mv_sop_completion_weekly WHERE instance_total = 0 ORDER BY iso_week"
```

Measured (200-instance cohort):

```
 iso_week | version_no | instance_total | completion_rate | step_skip_rate
----------+------------+----------------+-----------------+----------------
       42 |          1 |              0 |                 |
       46 |          2 |              0 |                 |
```

* ISO week 42: `member-onboarding` v1 at venue A was deliberately given no
  instance that week (a gap in the series).
* ISO week 46: every instance of `opportunity-matching` v2 at venue A that week is
  cancelled, so the denominator is 0 even though raw rows exist.

Both are real rows with `NULL` ratios - the metric dictionary rule "NULL instead of
0" is visible in the data, not only in a branch.

Dedicated tests: `tests/test_zero_denominator.py` (3 cases):

* `test_hand_calculated_dataset_has_null_for_zero_denominators` - exact asserted
  table for all 6 rows, including `completion_rate = 0.0000` with
  `step_skip_rate IS NULL` for the week whose only instance has no steps;
* `test_cohort_gap_and_all_cancelled_week_report_null` - the gap week and the
  all-cancelled week above, plus the 17 groups that keep a real completion rate
  but a `NULL` step-skip rate because they contain no step;
* `test_zero_denominator_is_expressed_in_the_sql` - guards the compiled view
  definition against a future `COALESCE(..., 0)` rewrite.

```
tests/test_zero_denominator.py ...                                       [100%]
```

## Criterion 4 - `REFRESH MATERIALIZED VIEW CONCURRENTLY` works, no missing unique index

```bash
psql "$DATABASE_URL" -c "SELECT indexdef FROM pg_indexes
                          WHERE indexname = 'ux_mv_sop_completion_weekly_key'"
psql "$DATABASE_URL" -c "\timing on" \
  -c "REFRESH MATERIALIZED VIEW CONCURRENTLY mv_sop_completion_weekly" \
  -c "SELECT refresh_sop_review_views() AS refreshed_at"
```

Measured:

```
 CREATE UNIQUE INDEX ux_mv_sop_completion_weekly_key ON public.mv_sop_completion_weekly
   USING btree (org_id, site_id, template_id, version_no, iso_year, iso_week)

REFRESH MATERIALIZED VIEW
Time: 10.984 ms
         refreshed_at
------------------------------
 2026-11-30 12:42:10.70521+00
```

No "unique index" error, on a view holding data. The index has no `WHERE` clause
and no expression, and all six key columns are `NOT NULL`, so every row is covered.

Automated: `tests/test_refresh_concurrently.py` (4 cases) also proves causality:

* refresh concurrently keeps the snapshot (row set identical before/after);
* after `DROP INDEX ux_mv_sop_completion_weekly_key` the same statement fails with
  an error whose text contains `concurrently` and `unique index` (asserted);
* after recreating the index the concurrent refresh succeeds again;
* `refresh_sop_review_views()` returns a timestamp, both standalone and inside an
  explicit transaction, and `app.statistics.refresh_views()` works through SQLAlchemy.

```
tests/test_refresh_concurrently.py ....                                  [100%]
```

## Test inventory

| file | cases | focus |
| --- | --- | --- |
| `tests/test_migrations.py` | 5 | upgrade/downgrade round trips, column contract, `numeric(9,4)` |
| `tests/test_completion_rates.py` | 3 | 200 instances vs hand calculation, pinned arithmetic, fact population |
| `tests/test_zero_denominator.py` | 3 | NULL ratios for zero denominators, SQL guard |
| `tests/test_refresh_concurrently.py` | 4 | unique index shape, CONCURRENTLY success/failure/restore, function |
| `tests/test_fact_view.py` | 4 | exclusion, overdue rules, last-attempt roll-up, cancelled steps |
| total | 19 | all passing |

## Boundary rules of the metric dictionary (S6-SOPR-001) implemented here

| rule | implementation | test |
| --- | --- | --- |
| soft-deleted rows excluded | `deleted_at IS NULL` in the fact view | `test_excludes_cancelled_and_soft_deleted_instances` |
| cancelled instances excluded from the denominator | `status <> 'cancelled'` | same test, plus `sum(instance_total) = 5` in the hand-calc test |
| paused instances are not overdue | `status <> 'paused'` in `is_overdue` | `test_overdue_rules` |
| cross-period instances attributed by `created_at` | ISO week of `sop_instance.created_at` in the MV | `test_zero_denominator` (week placement), `test_two_hundred_instances_match_hand_calculated_rates` |
| re-executed step keeps the last valid record | `DISTINCT ON (instance_id, step_key) ... ORDER BY attempt_no DESC` | `test_step_rollup_uses_the_last_attempt_and_skips_cancelled_steps` |
| steps without `due_at` only measured for duration | step roll-up never uses `due_at`; duration from instance timestamps | `test_fact_view.py` |
| steps not executed (cancelled) are not in the denominator | `status <> 'cancelled'` in the step roll-up | `test_step_rollup_uses_the_last_attempt_and_skips_cancelled_steps` |

## Known limitations

* Refreshing requires ownership of the materialized view; the README documents the
  required grant for the read-only dashboard role.
* The base tables are the S3-SOP stub; on an integrated database the stub migration
  is skipped with `alembic stamp 0001_stub_sop_engine` (see README "Integration
  points").
* `is_overdue` is evaluated at query time (database clock); weekly ratios are
  stable once the view is refreshed.
