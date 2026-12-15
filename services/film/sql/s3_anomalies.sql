-- Logical Output Contract: s3_anomalies.sql (Film V2)
WITH ord AS (
    SELECT
        COUNT(*) FILTER (WHERE status = 'payment') AS paid_cnt,
        COUNT(*) FILTER (WHERE status = 'payment' AND issue_status IN ('failed', 'timeout')) AS issue_fail_cnt,
        COUNT(*) FILTER (WHERE promotion_code IS NOT NULL AND promotion_status IN ('timeout', 'hold', 'release')) AS promo_err_cnt
    FROM film.orders
    WHERE DATE(created_date) = DATE %(report_date)s
),
notif AS (
    SELECT
        COUNT(*) AS total_n,
        COUNT(*) FILTER (WHERE status = 'failed') AS fail_n
    FROM (
        SELECT status, created_date FROM film.notify_sms
        UNION ALL
        SELECT status, created_date FROM film.notify_ott
    ) u
    WHERE DATE(created_date) = DATE %(report_date)s
)
SELECT
    DATE %(report_date)s AS report_date,
    'film'::TEXT AS service_id,
    'HIGH'::TEXT AS severity,
    'TICKET_ISSUE_FAILURE'::TEXT AS alert_group,
    'Tỷ lệ đơn đã trừ tiền nhưng rạp lỗi xuất vé vượt ngưỡng SLA 2%' AS issue_title,
    'Cụm rạp StarCine (khung giờ 18h–21h VN)' AS hotspot,
    ROUND(100.0 * ord.issue_fail_cnt / NULLIF(ord.paid_cnt, 0), 1) AS metric_value,
    '<= 2.0%' AS threshold,
    'Kiểm tra API xuất vé kết nối hệ thống StarCine khung 18h–21h và ưu tiên hoàn tiền tự động (order_refund) cho các đơn bị timeout/failed.' AS suggested_action,
    '[Tech]' AS owner_team
FROM ord
WHERE (100.0 * ord.issue_fail_cnt / NULLIF(ord.paid_cnt, 0)) > 2.0

UNION ALL

SELECT
    DATE %(report_date)s, 'film', 'HIGH', 'NOTIFY_DELIVERY',
    'Tỷ lệ gửi thông báo vé SMS/OTT thất bại vượt ngưỡng 1.5%',
    'Cổng SMSC_TIMEOUT_504 & OTT_GATEWAY_ERR',
    ROUND(100.0 * notif.fail_n / NULLIF(notif.total_n, 0), 1),
    '<= 1.5%',
    'Kiểm tra kết nối cổng SMSC và OTT Gateway để tránh khách đã có vé nhưng không nhận được mã QR.',
    '[Tech]'
FROM notif
WHERE (100.0 * notif.fail_n / NULLIF(notif.total_n, 0)) > 1.5

UNION ALL

SELECT
    DATE %(report_date)s, 'film', 'MEDIUM', 'PROMO_TIMEOUT',
    'Phát sinh các giao dịch mã giảm giá không commit được (timeout/hold/release)',
    'Mã STAR40K trên cổng voucher system',
    ord.promo_err_cnt::NUMERIC(20,1),
    '<= 2 đơn',
    'Rà soát độ trễ API Voucher System cho chiến dịch STAR40K và giải phóng mã hold đúng hạn.',
    '[Marketing]'
FROM ord
WHERE ord.promo_err_cnt > 2;
