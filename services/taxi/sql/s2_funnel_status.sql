-- Logical Output Contract: s2_funnel_status.sql
-- Required columns: report_date, service_id, step_order, step_name, step_count, drop_reason, drop_count, drop_pct
WITH sess AS (
    SELECT COUNT(*)::BIGINT AS sdk_sessions
    FROM taxi.session_trackings
    WHERE DATE(created_at + INTERVAL '7 hours') = DATE %(report_date)s
),
base AS (
    SELECT
        COUNT(*)::BIGINT AS total_trips,
        COUNT(*) FILTER (WHERE no_driver_found = FALSE)::BIGINT AS matched_driver,
        COUNT(*) FILTER (
            WHERE (company_code = 'GREENEV' AND status IN (5, 6, 7))
               OR (company_code <> 'GREENEV' AND paid = TRUE AND status NOT IN (8, 9))
        )::BIGINT AS fulfilled,
        COUNT(*) FILTER (WHERE no_driver_found = TRUE)::BIGINT AS no_driver,
        COUNT(*) FILTER (WHERE status = 8 AND cancel_by_driver = TRUE)::BIGINT AS driver_cancel,
        COUNT(*) FILTER (
            WHERE status = 8 AND no_driver_found = FALSE AND cancel_by_driver = FALSE
              AND cancel_by_call_center = FALSE AND cancel_by_partner = FALSE
        )::BIGINT AS customer_cancel,
        COUNT(*) FILTER (WHERE company_code <> 'GREENEV' AND status IN (5,6,7) AND paid = FALSE)::BIGINT AS unpaid_non_greenev
    FROM taxi.trips
    WHERE DATE(created_at + INTERVAL '7 hours') = DATE %(report_date)s
      AND COALESCE(service_type, 0) <> 1
)
SELECT DATE %(report_date)s AS report_date, 'taxi'::TEXT AS service_id, 1 AS step_order,
       'Mở SDK Taxi (Sessions)' AS step_name, sess.sdk_sessions AS step_count,
       'Thoát chưa đặt xe' AS drop_reason, GREATEST(sess.sdk_sessions - base.total_trips, 0) AS drop_count,
       ROUND(100.0 * GREATEST(sess.sdk_sessions - base.total_trips, 0) / NULLIF(sess.sdk_sessions, 0), 1) AS drop_pct
FROM sess, base
UNION ALL
SELECT DATE %(report_date)s, 'taxi', 2, 'Khởi tạo yêu cầu đặt xe', base.total_trips,
       'Không tìm thấy xe (noDriverFound)', base.no_driver,
       ROUND(100.0 * base.no_driver / NULLIF(base.total_trips, 0), 1)
FROM base
UNION ALL
SELECT DATE %(report_date)s, 'taxi', 3, 'Tìm được tài xế', base.matched_driver,
       'Tài xế hủy (cancelByDriver)', base.driver_cancel,
       ROUND(100.0 * base.driver_cancel / NULLIF(base.total_trips, 0), 1)
FROM base
UNION ALL
SELECT DATE %(report_date)s, 'taxi', 4, 'Hoàn tất cuốc xe', base.fulfilled,
       'Khách hủy / Chưa thanh toán', base.customer_cancel + base.unpaid_non_greenev,
       ROUND(100.0 * (base.customer_cancel + base.unpaid_non_greenev) / NULLIF(base.total_trips, 0), 1)
FROM base
ORDER BY step_order;
