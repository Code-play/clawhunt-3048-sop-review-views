-- S6-SOPR-002 / refresh_sop_review_views()
--
-- Entry point for the daily 02:00 scheduled refresh. It refreshes the weekly
-- materialized view CONCURRENTLY, so dashboard readers keep their snapshot while
-- the new data is swapped in; CONCURRENTLY is what the unique index in
-- 03_mv_sop_completion_weekly_unique_index.sql makes possible.
--
-- v_sop_instance_fact is a plain view: it always reads live base tables and
-- needs no refresh at all.
--
-- Returns the moment the refresh finished so the scheduler can log it.
-- Object names are resolved with the caller's search_path (usually "public").

CREATE OR REPLACE FUNCTION refresh_sop_review_views()
RETURNS timestamptz
LANGUAGE plpgsql
AS $$
BEGIN
    REFRESH MATERIALIZED VIEW CONCURRENTLY mv_sop_completion_weekly;
    RETURN now();
END;
$$;
