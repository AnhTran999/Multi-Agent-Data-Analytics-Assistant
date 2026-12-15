-- Logical Output Contract: s2_funnel_status.sql (Film V2)
WITH po AS (
    SELECT COUNT(*)::BIGINT AS total_pre_orders
    FROM film.pre_order
    WHERE DATE(created_date) = DATE %(report_date)s
),
ord AS (
    SELECT
        COUNT(*)::BIGINT AS total_orders,
        COUNT(*) FILTER (WHERE status = 'payment')::BIGINT AS paid_orders,
        COUNT(*) FILTER (WHERE status = 'payment' AND issue_status = 'issued')::BIGINT AS issued_orders,
        COUNT(*) FILTER (WHERE status = 'payment' AND issue_status IN ('failed', 'timeout'))::BIGINT AS issue_failed_orders,
        COUNT(*) FILTER (WHERE status = 'expired')::BIGINT AS expired_orders,
        COUNT(*) FILTER (WHERE status = 'initial')::BIGINT AS init_orders
    FROM film.orders
    WHERE DATE(created_date) = DATE %(report_date)s
)
SELECT DATE %(report_date)s AS report_date, 'film'::TEXT AS service_id, 1 AS step_order,
       'Chọn suất & ghế (PRE_ORDER)' AS step_name, po.total_pre_orders AS step_count,
       'Bỏ giỏ trước khi tạo đơn' AS drop_reason, GREATEST(po.total_pre_orders - ord.total_orders, 0) AS drop_count,
       ROUND(100.0 * GREATEST(po.total_pre_orders - ord.total_orders, 0) / NULLIF(po.total_pre_orders, 0), 1) AS drop_pct
FROM po, ord
UNION ALL
SELECT DATE %(report_date)s, 'film', 2, 'Tạo đơn thanh toán (ORDERS)', ord.total_orders,
       'Hết hạn / Chưa thanh toán (expired/initial)', ord.expired_orders + ord.init_orders,
       ROUND(100.0 * (ord.expired_orders + ord.init_orders) / NULLIF(ord.total_orders, 0), 1)
FROM ord
UNION ALL
SELECT DATE %(report_date)s, 'film', 3, 'Thanh toán thành công (payment)', ord.paid_orders,
       'Trừ tiền nhưng rạp lỗi xuất vé (failed/timeout)', ord.issue_failed_orders,
       ROUND(100.0 * ord.issue_failed_orders / NULLIF(ord.paid_orders, 0), 1)
FROM ord
UNION ALL
SELECT DATE %(report_date)s, 'film', 4, 'Xuất vé thành công (issued)', ord.issued_orders,
       'Không có thất thoát thêm', 0, 0.0
FROM ord
ORDER BY step_order;
