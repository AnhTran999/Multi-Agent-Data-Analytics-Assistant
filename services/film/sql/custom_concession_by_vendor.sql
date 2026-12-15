-- Custom Section Level 1: Concession Attach Rate by Cinema Vendor
SELECT
    ofm.vendor_name,
    COUNT(*) AS fulfilled_orders,
    COUNT(*) FILTER (WHERE o.number_of_concessions > 0) AS orders_with_concession,
    ROUND(100.0 * COUNT(*) FILTER (WHERE o.number_of_concessions > 0) / NULLIF(COUNT(*), 0), 1) AS concession_attach_rate_pct,
    ROUND(COALESCE(AVG(o.platform_total_amount) FILTER (WHERE o.number_of_concessions > 0), 0), 0) AS aov_with_concession,
    ROUND(COALESCE(AVG(o.platform_total_amount) FILTER (WHERE o.number_of_concessions = 0), 0), 0) AS aov_ticket_only
FROM film.orders o
JOIN film.order_film ofm ON ofm.id = o.id
WHERE DATE(o.created_date) = DATE %(report_date)s
  AND o.status = 'payment'
  AND o.issue_status = 'issued'
GROUP BY ofm.vendor_name
ORDER BY concession_attach_rate_pct DESC, fulfilled_orders DESC;
