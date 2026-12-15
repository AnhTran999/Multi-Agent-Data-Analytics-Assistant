# ERD & LUẬT NGHIỆP VỤ DỊCH VỤ TAXI (`schema: taxi`)

> **Tài liệu dành riêng cho Sub-agent 2 (Lazy-loaded khi `service_id = 'taxi'`).**

## 1. Các luật nghiệp vụ BẮT BUỘC (Không được vi phạm)
1. **BẪY MÚI GIỜ UTC (`+7h`):**
   - Toàn bộ cột `created_at`, `updated_at`, `paid_time` trong `taxi` lưu theo **UTC (`+00:00`)**.
   - BẮT BUỘC quy đổi sang giờ Việt Nam bằng `+ INTERVAL '7 hours'` trong mọi điều kiện ngày/giờ:
     - Lọc ngày: `DATE(t.created_at + INTERVAL '7 hours') = DATE '2026-11-29'`
     - Lọc giờ: `EXTRACT(HOUR FROM t.created_at + INTERVAL '7 hours') BETWEEN 18 AND 21`
2. **Đơn / Cuốc xe Taxi thành công (`taxi.trips`):**
   - Hãng `GREENEV`: `company_code = 'GREENEV' AND status IN (5, 6, 7)`.
   - Các hãng khác (`CITYCAB`, `METROTAXI`, `URBANCAB`...): `company_code <> 'GREENEV' AND paid = TRUE AND status NOT IN (8, 9)`.
3. **BẪY XE MÁY (BIKE):**
   - `service_type = 1` là Bike (xe máy), `0` hoặc `NULL` là Taxi ô tô.
   - Mọi truy vấn Taxi BẮT BUỘC lọc: `COALESCE(t.service_type, 0) <> 1` *(phải có `COALESCE` để không làm rớt các cuốc `service_type IS NULL`)*.
4. **Enum `payment_method` (đã ghép từ `booking_places`):**
   - `0` = Tiền mặt (`CASH`)
   - `1` = QR-Pay (`ONLINE`)
   - `2` = Billing / Trừ tự động (`ONLINE`)
5. **Voucher hợp lệ:**
   - BẮT BUỘC: `discount_status <> 3 AND discount_amount > 0 AND COALESCE(voucher, '') <> ''`.
6. **Phân rã lý do hủy (`status = 8`):**
   - Không tìm thấy xe: `no_driver_found = TRUE`
   - Tài xế hủy: `status = 8 AND cancel_by_driver = TRUE`
   - Khách hủy: `status = 8 AND no_driver_found = FALSE AND cancel_by_driver = FALSE AND cancel_by_call_center = FALSE AND cancel_by_partner = FALSE`
7. **Tín hiệu gian lận Bot (`stages` JSONB):**
   - Quét cuốc có thời gian chuyển từ `status = 0` sang `status = 6` dưới `15 giây` (`(stages->1->>'duration_sec')::INT < 15`) với `distance > 3` và mã `TAXI50K`.
8. **CẢNH BÁO JOIN:**
   - **KHÔNG** được `INNER JOIN taxi.session_trackings` với `taxi.trips` vì `session_id` không khớp 100%.
   - Muốn lọc theo **Quận/Huyện (`district`) hoặc Thành phố (`city`)**: `JOIN taxi.booking_places bp ON bp.trip_id = t.id`.
9. **Cột không có trong DB:** CityTaxi **KHÔNG** lưu độ tuổi, giới tính hay thu nhập khách hàng (chỉ có `customer_mobile_no_hash` để đếm khách).
10. **Cột bảo mật CẤM `SELECT`:**
    - `Security.Secret`: `taxi.merchants.pay_on_behalf_password`, `taxi.merchants.pay_on_behalf_secret`
    - `PII.Sensitive`: `customer_name`, `customer_mobile_no`, `driver_name`, `driver_mobile_no`, `phone_number`, `user_name`, `full_name`, `mobile`, `account_no`, `wallet_account_no`, `beneficiary_wallet_account_no`.

## 2. Sơ đồ quan hệ bảng cốt lõi (ERD)

```mermaid
erDiagram
    taxi_trips ||--o| taxi_booking_places : "trip_id -> id"
    taxi_trips ||--o{ taxi_trip_ratings : "trip_id -> id"
    taxi_trips ||--o{ taxi_payments : "trip_id -> id"
    taxi_trips }o--|| taxi_dim_bank : "bank_id -> bank_id"
    taxi_taxi_companies ||--o{ taxi_merchants : "taxi_company_id -> id"
    taxi_session_trackings {
        string session_id "KHONG INNER JOIN voi trips"
    }
```
