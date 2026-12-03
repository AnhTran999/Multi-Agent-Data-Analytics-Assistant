# Film Service Data Loader

## Overview

The Film service provides data loading and transformation capabilities for VNPay's movie ticketing platform. It supports two versions:

- **V1** - Legacy film booking system
- **V2** - Enhanced film booking system with concession support

Each version has `Query` (browsing/pre-order) and `Order` (confirmed booking) loaders.

---

## Entity Relationship Diagrams

### V1 Data Model

```mermaid
erDiagram
    FILM_QUERY ||--o{ FILM_BOOK_TICKET_TYPE : "query_id"
    FILM_QUERY ||--o{ FILM_BOOK_SEATS : "query_id"
    FILM_QUERY ||--o{ FILM_SESSIONS : "ss_id"
    FILM_QUERY ||--o{ FILM_CINEMA : "cinema_id"
    FILM_CINEMA ||--o{ FILM_LOCATION : "location_id"

    FILM_QUERY {
        string query_id PK
        string app_mobile_hash "→ CUSTOMER_MOBILE_HASH"
        string ss_id FK "Session ID"
        string cinema_id FK
        decimal billing_real_amount "→ amount"
        decimal discount_value "→ discount_amount"
        date created_date
        string status "05=success"
    }

    FILM_BOOK_TICKET_TYPE {
        string query_id FK
        string area_name "COUPLE=2 customers"
        int quantity
        date created_date
    }

    FILM_BOOK_SEATS {
        string query_id FK
        string seat_code
        date created_date
    }

    FILM_SESSIONS {
        string ss_id PK
        timestamp session_time
        timestamp last_update
    }

    FILM_CINEMA {
        string cinema_id PK
        string cinema_name
        string cinema_address
        string location_id FK
    }

    FILM_LOCATION {
        string location_id PK
        string city_name "→ province"
    }
```

### V2 Data Model

```mermaid
erDiagram
    FILMV2_PRE_ORDER ||--o{ FILMV2_PRE_ORDER_SEAT : "id"
    FILMV2_PRE_ORDER ||--o{ FILMV2_PRE_ORDER_CONCESSION : "id"
    FILMV2_PRE_ORDER ||--o{ FILMV2_SESSIONS : "session_id"
    FILMV2_PRE_ORDER ||--o{ FILMV2_BANK : "bank_id"
    FILMV2_PRE_ORDER ||--o{ FILMV2_LOCATIONS : "location_id"

    FILMV2_ORDERS ||--o{ FILMV2_ORDER_SEAT : "id"
    FILMV2_ORDERS ||--o{ FILMV2_ORDER_FILM : "id"
    FILMV2_ORDERS ||--o{ FILMV2_BANK : "bank_id"

    FILMV2_PRE_ORDER {
        string id PK "→ query_id"
        string bank_identity_hash "→ CUSTOMER_MOBILE_HASH"
        string session_id FK
        string bank_id FK
        string location_id FK
        decimal promotion_amount "→ discount_value"
        date created_date
    }

    FILMV2_ORDERS {
        string id PK "→ order_id"
        string bank_identity_hash "→ CUSTOMER_MOBILE_HASH"
        string bank_id FK
        decimal billing_amount "→ amount"
        decimal promotion_amount "→ discount_value"
        decimal vnpay_concession_amount "→ concession_total_amount"
        string status "payment=success"
        date created_date
    }

    FILMV2_PRE_ORDER_SEAT {
        string pre_order_id FK "→ id"
        string vnpay_seat_type "couple/bed/triple"
        string vendor_seat_name
        decimal vnpay_seat_price
        date created_date
    }

    FILMV2_ORDER_SEAT {
        string order_id FK "→ id"
        string vnpay_seat_type
        date created_date
    }

    FILMV2_BANK {
        string id PK "→ bank_id"
        string name_en "→ channel_book"
    }

    FILMV2_LOCATIONS {
        string id PK "→ location_id"
        string city_name "→ province"
    }

    FILMV2_ORDER_FILM {
        string id FK
        string film_id
        int film_duration
        timestamp session_time
        string location_id FK
    }

    FILMV2_PRE_ORDER_CONCESSION {
        string pre_order_id FK "→ id"
        decimal vnpay_concession_price "→ concession_total_amount"
    }

    FILMV2_SESSIONS {
        string id PK "→ session_id"
        timestamp session_time
    }
```

---

## Version Comparison

| Feature                | V1                                         | V2                                           |
| ---------------------- | ------------------------------------------ | -------------------------------------------- |
| **Query Table**        | `film_query`                               | `filmV2_pre_order`                           |
| **Order Table**        | `film_query` (status=05)                   | `filmV2_orders`                              |
| **Seat Tables**        | `film_book_ticket_type`, `film_book_seats` | `filmV2_pre_order_seat`, `filmV2_order_seat` |
| **Concessions**        | ❌ Not supported                           | ✅ `filmV2_pre_order_concession`             |
| **Bank/Channel**       | ❌ Not included                            | ✅ `channel_book` column                     |
| **Customer ID Column** | `app_mobile_hash`                          | `bank_identity_hash`                         |

---

## `dsteam_status` Logic

| Version | Class   | Success Condition     | Description                                 |
| ------- | ------- | --------------------- | ------------------------------------------- |
| V1      | `Order` | `status == "05"`      | Status code 05 indicates successful booking |
| V2      | `Order` | `status == "payment"` | Payment status indicates successful booking |
| V1/V2   | `Query` | ❌ Not applicable     | Query data has no status                    |

---

## Estimated Customer Count Logic

### V1 (area_name based)

```python
# COUPLE seats count as 2 customers
customers = 2^(1 if "COUPLE" in area_name else 0) * quantity
```

### V2 (seat_type based)

| Seat Type                                  | Customers |
| ------------------------------------------ | --------- |
| `bed`, `couple pack`, `couple`, `sweetbox` | 2         |
| `triple`                                   | 3         |
| Others                                     | 1         |

---

## Tables Reference

### V1 Tables

| Table                   | Description                |
| ----------------------- | -------------------------- |
| `film_query`            | Main query/order table     |
| `film_book_ticket_type` | Ticket type selections     |
| `film_book_seats`       | Individual seat selections |
| `film_sessions`         | Movie showtimes            |
| `film_cinema`           | Cinema information         |
| `film_location`         | Location/province data     |

### V2 Tables

| Table                         | Description               |
| ----------------------------- | ------------------------- |
| `filmV2_pre_order`            | Pre-order/browsing data   |
| `filmV2_orders`               | Confirmed orders          |
| `filmV2_pre_order_seat`       | Pre-order seat selections |
| `filmV2_order_seat`           | Order seat selections     |
| `filmV2_order_film`           | Order film details        |
| `filmV2_sessions`             | Movie showtimes           |
| `filmV2_bank`                 | Bank/channel info         |
| `filmV2_locations`            | Location/province data    |
| `filmV2_pre_order_concession` | Snack/drink purchases     |

---

## Usage

```python
from ew_loader.ecosystems.data_version.film.v1 import Query as V1Query, Order as V1Order
from ew_loader.ecosystems.data_version.film.v2 import Query as V2Query, Order as V2Order
from ew_loader.utils.systems.spark import get_session

# Initialize
spark = get_session("film-analysis")

# V1 Loaders
v1_order = V1Order(client=None, session=spark)
v1_data = v1_order.load("2024-01-01", "2024-01-31")

# V2 Loaders
v2_order = V2Order(client=None, session=spark)
v2_data = v2_order.load("2024-01-01", "2024-01-31")

# Analyze success rate
df = v1_data.data
success = df.filter(df.dsteam_status == 1).count()
total = df.count()
print(f"V1 Success rate: {success/total:.2%}")
```

---

## Configuration

### Environment Variables

| Variable             | Description                       |
| -------------------- | --------------------------------- |
| `FILM_SOURCE_READER` | Data source: `iceberg` or `trino` |

---

## Output Schema

### Query Output (V1/V2)

| Category     | Key Columns                                     |
| ------------ | ----------------------------------------------- |
| **Customer** | `CUSTOMER_MOBILE_HASH`                          |
| **Booking**  | `query_id`, `amount`, `discount_amount`         |
| **Seats**    | `number_of_seats`, `estimated_number_customers` |
| **Session**  | `session_time`                                  |
| **Location** | `cinema_name`, `cinema_address`, `province`     |
| **Version**  | `version` (V1/V2)                               |

### Order Output (V1/V2)

| Category     | Key Columns                                                           |
| ------------ | --------------------------------------------------------------------- |
| **Customer** | `CUSTOMER_MOBILE_HASH`                                                |
| **Order**    | `order_id`, `amount`, `discount_amount`, `dsteam_status`              |
| **Seats**    | `estimated_number_customers`                                          |
| **Session**  | `session_time`                                                        |
| **Location** | `province`                                                            |
| **V2 Only**  | `channel_book`, `concession_total_amount`, `film_id`, `film_duration` |

---

## Dependencies

- **Python**: `pandas`, `pyspark`, `loguru`
- **Internal**: `ew_loader.utils.base_models`, `ew_loader.utils.dataloader`
