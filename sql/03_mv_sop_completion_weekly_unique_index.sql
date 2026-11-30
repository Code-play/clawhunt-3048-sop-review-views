-- S6-SOPR-002 / unique index on mv_sop_completion_weekly
--
-- REFRESH MATERIALIZED VIEW CONCURRENTLY only works when the materialized view
-- has at least one unique index that is built from plain column names only
-- (no expression, no WHERE predicate) and covers every row. The dashboard key
-- is exactly the aggregation key, so the index is the composite of the six
-- deterministic group columns: every one of them is NOT NULL here, which means
-- the uniqueness constraint is total (no NULL "always distinct" rows).

CREATE UNIQUE INDEX ux_mv_sop_completion_weekly_key
    ON mv_sop_completion_weekly (org_id, site_id, template_id, version_no, iso_year, iso_week);
