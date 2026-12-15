-- Logical Output Contract: s1_overview.sql
-- Required columns: report_date, service_id, fulfilled_orders, gross_gmv, net_gmv, active_users, completion_rate
WITH taxi_day AS (
    SELECT
        DATE(created_at + INTERVAL '7 hours') AS report_date,
        CASE
            WHEN (company_code = 'GREENEV' AND status IN (5, 6, 7))
              OR (company_code <> 'GREENEV' AND paid = TRUE AND status NOT IN (8, 9))
            THEN 1 ELSE 0
        END AS is_fulfilled,
        total_price,
        real_amount,
        customer_mobile_no_hash
    FROM taxi.trips
    WHERE DATE(created_at + INTERVAL '7 hours') BETWEEN (DATE %(report_date)s - INTERVAL '7 days') AND DATE %(report_date)s
      AND COALESCE(service_type, 0) <> 1
)
SELECT
    report_date,
    'taxi'::TEXT AS service_id,
    SUM(is_fulfilled)::BIGINT AS fulfilled_orders,
    COALESCE(SUM(CASE WHEN is_fulfilled = 1 THEN total_price ELSE 0 END), 0)::NUMERIC(20,0) AS gross_gmv,
    COALESCE(SUM(CASE WHEN is_fulfilled = 1 THEN real_amount ELSE 0 END), 0)::NUMERIC(20,0) AS net_gmv,
    COUNT(DISTINCT CASE WHEN is_fulfilled = 1 THEN customer_mobile_no_hash END)::BIGINT AS active_users,
    ROUND(100.0 * SUM(is_fulfilled) / NULLIF(COUNT(*), 0), 1) AS completion_rate
FROM taxi_day
GROUP BY report_date
ORDER BY report_date;
