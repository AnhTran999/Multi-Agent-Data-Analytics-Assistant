-- Logical Output Contract: s4_channel_partner.sql (Film V2)
WITH base AS (
    SELECT
        DATE(o.created_date) AS rdate,
        COALESCE(b.bank_group, 'OTHER_BANK') AS bank_group,
        COALESCE(ofm.vendor_name, 'UNKNOWN') AS vendor_name,
        CASE WHEN o.status = 'payment' AND o.issue_status = 'issued' THEN 1 ELSE 0 END AS is_ok,
        o.platform_total_amount
    FROM film.orders o
    LEFT JOIN film.bank b ON b.id = o.bank_id
    LEFT JOIN film.order_film ofm ON ofm.id = o.id
    WHERE DATE(o.created_date) IN (DATE %(report_date)s, DATE %(report_date)s - INTERVAL '7 days')
),
bank_agg AS (
    SELECT
        'BANK'::TEXT AS dim_type,
        bank_group AS dim_name,
        SUM(CASE WHEN rdate = DATE %(report_date)s THEN is_ok ELSE 0 END) AS cur_orders,
        SUM(CASE WHEN rdate = DATE %(report_date)s - INTERVAL '7 days' THEN is_ok ELSE 0 END) AS prev_orders,
        SUM(CASE WHEN rdate = DATE %(report_date)s AND is_ok = 1 THEN platform_total_amount ELSE 0 END) AS cur_gmv,
        COUNT(*) FILTER (WHERE rdate = DATE %(report_date)s) AS cur_total
    FROM base
    GROUP BY bank_group
),
partner_agg AS (
    SELECT
        'PARTNER'::TEXT AS dim_type,
        vendor_name AS dim_name,
        SUM(CASE WHEN rdate = DATE %(report_date)s THEN is_ok ELSE 0 END) AS cur_orders,
        SUM(CASE WHEN rdate = DATE %(report_date)s - INTERVAL '7 days' THEN is_ok ELSE 0 END) AS prev_orders,
        SUM(CASE WHEN rdate = DATE %(report_date)s AND is_ok = 1 THEN platform_total_amount ELSE 0 END) AS cur_gmv,
        COUNT(*) FILTER (WHERE rdate = DATE %(report_date)s) AS cur_total
    FROM base
    GROUP BY vendor_name
)
SELECT
    DATE %(report_date)s AS report_date,
    'film'::TEXT AS service_id,
    dim_type,
    dim_name,
    cur_orders::BIGINT AS orders,
    cur_gmv::NUMERIC(20,0) AS gmv,
    ROUND(100.0 * (cur_orders - prev_orders) / NULLIF(prev_orders, 0), 1) AS wow_pct,
    ROUND(100.0 * cur_orders / NULLIF(cur_total, 0), 1) AS cr_pct
FROM (SELECT * FROM bank_agg UNION ALL SELECT * FROM partner_agg) u
ORDER BY dim_type, orders DESC;
