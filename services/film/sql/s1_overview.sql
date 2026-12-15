-- Logical Output Contract: s1_overview.sql (Film V2 — created_date is UTC+7)
WITH day_agg AS (
    SELECT
        DATE(created_date) AS report_date,
        CASE WHEN status = 'payment' AND issue_status = 'issued' THEN 1 ELSE 0 END AS is_ok,
        platform_total_amount,
        billing_amount,
        bank_identity_hash
    FROM film.orders
    WHERE DATE(created_date) BETWEEN (DATE %(report_date)s - INTERVAL '7 days') AND DATE %(report_date)s
)
SELECT
    report_date,
    'film'::TEXT AS service_id,
    SUM(is_ok)::BIGINT AS fulfilled_orders,
    COALESCE(SUM(CASE WHEN is_ok = 1 THEN platform_total_amount ELSE 0 END), 0)::NUMERIC(20,0) AS gross_gmv,
    COALESCE(SUM(CASE WHEN is_ok = 1 THEN billing_amount ELSE 0 END), 0)::NUMERIC(20,0) AS net_gmv,
    COUNT(DISTINCT CASE WHEN is_ok = 1 THEN bank_identity_hash END)::BIGINT AS active_users,
    ROUND(100.0 * SUM(is_ok) / NULLIF(COUNT(*), 0), 1) AS completion_rate
FROM day_agg
GROUP BY report_date
ORDER BY report_date;
