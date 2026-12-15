# ERD & LUẬT NGHIỆP VỤ DỊCH VỤ VÉ PHIM (`schema: film`)

> **Tài liệu dành riêng cho Sub-agent 2 (Lazy-loaded khi `service_id = 'film'`).**

## 1. Các luật nghiệp vụ BẮT BUỘC (Không được vi phạm)
1. **Múi giờ:** Toàn bộ cột `created_date` trong schema `film` đã lưu theo **giờ Việt Nam (`UTC+7`)** — **KHÔNG** cộng thêm 7 giờ.
2. **Đơn thành công Vé Phim V2 (`film.orders`):**
   - BẮT BUỘC thỏa mãn đồng thời: `status = 'payment' AND issue_status = 'issued'`.
   - Các đơn có `status = 'payment'` nhưng `issue_status IN ('failed', 'timeout')` là **lỗi đã trừ tiền nhưng rạp không xuất được vé** — KHÔNG tính vào số đơn thành công hay GMV thực.
3. **Đơn thành công Vé Phim V1 (`film.film_query`):** `status = '05'`.
4. **Voucher hợp lệ (`film.orders`):**
   - BẮT BUỘC: `promotion_status = 'commit' AND promotion_amount > 0` (loại bỏ `hold`, `release`, `timeout`).
   - Nguồn tài trợ tách thành 3 cột: `promotion_platform_amount`, `promotion_vendor_amount`, `promotion_bank_amount`.
5. **Ước lượng số khách theo loại ghế (`film.order_seat.platform_seat_type`):**
   - `LOWER(platform_seat_type) IN ('couple', 'bed', 'sweetbox', 'couple pack')` → **2 khách**.
   - `LOWER(platform_seat_type) = 'triple'` → **3 khách**.
   - Các loại khác (`standard`, `vip`) → **1 khách**.
6. **Chống hiểu nhầm cột:** `film.film.age` là **giới hạn độ tuổi của bộ phim** (`0, 13, 16, 18`), **KHÔNG phải độ tuổi khách hàng**. DB Vé Phim hoàn toàn không lưu độ tuổi hay giới tính khách hàng.
7. **Cột bảo mật CẤM `SELECT`:**
   - `Security.Secret`: `film.vendor.secret`
   - `PII.Sensitive`: `bank_identity`, `identity_name`, `identity_code`, `identity_email`, `receiver`, `app_mobile` *(dùng `bank_identity_hash` hoặc `app_mobile_hash` khi cần đếm `COUNT(DISTINCT ...)` khách hàng)*.

## 2. Sơ đồ quan hệ bảng cốt lõi (ERD)

```mermaid
erDiagram
    film_pre_order ||--o| film_orders : "pre_order_id -> id"
    film_orders ||--o| film_order_film : "id -> id"
    film_orders ||--o{ film_order_seat : "order_id -> id"
    film_orders ||--o{ film_order_concession : "order_id -> id"
    film_orders ||--o{ film_order_refund : "order_id -> id"
    film_orders ||--o{ film_notify_sms : "order_id -> id"
    film_orders ||--o{ film_notify_ott : "order_id -> id"
    film_orders }o--|| film_bank : "bank_id -> id"
    film_order_film }o--|| film_vendor : "vendor_id -> id"
    film_order_film }o--|| film_cinema : "cinema_id -> id"
    film_order_film }o--|| film_film : "film_id -> id"
    film_order_film }o--|| film_location : "location_id -> id"
    film_query ||--o{ film_book_ticket_type : "query_id"
    film_query ||--o{ film_book_seats : "query_id"
```

## 3. Bảng tra cứu nhanh các khóa JOIN hay dùng
- Kênh Ngân hàng / Ví: `film.orders.bank_id = film.bank.id` (cột `bank.bank_group`: `PLATFORM_WALLET`, `BIG4`, `OTHER_BANK`).
- Cụm rạp / Phim / Tỉnh thành của đơn V2: `film.orders.id = film.order_film.id` (dùng luôn `order_film.vendor_name`, `order_film.cinema_name_vi`, `order_film.film_name_vi`, nối `film.location` qua `order_film.location_id = film.location.id`).
- Ghế & Combo bỏng nước: `film.order_seat.order_id = film.orders.id`, `film.order_concession.order_id = film.orders.id`.
