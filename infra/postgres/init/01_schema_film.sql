-- ============================================================================
-- 01_schema_film.sql
-- Cinema Ticketing Service Mock Schema (V2 + V1 core tables)
-- NOTE: Intentionally omits COMMENT ON TABLE/COLUMN so Offline Metadata Onboarding Agent
--       populates clean descriptions, PII/Secret tags, and Glossary into OpenMetadata.
-- Timezone convention: CREATED_DATE is stored in Vietnam time (UTC+7).
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS film;

-- ----------------------------------------------------------------------------
-- FILM V2 MASTER / DIMENSION TABLES
-- ----------------------------------------------------------------------------

CREATE TABLE film.location (
    id BIGINT PRIMARY KEY,
    city_name VARCHAR(100) NOT NULL,
    display_order INT NOT NULL DEFAULT 9999,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.bank (
    id BIGINT PRIMARY KEY,
    name_vi VARCHAR(100) NOT NULL,
    name_en VARCHAR(100) NOT NULL,
    gateway_bank_code VARCHAR(20) NOT NULL UNIQUE,
    ott_bank_code VARCHAR(20) NOT NULL,
    promotion_bank_code VARCHAR(20) NOT NULL,
    bank_group VARCHAR(30) NOT NULL DEFAULT 'OTHER_BANK',
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.vendor (
    id BIGINT PRIMARY KEY,
    name_vi VARCHAR(100) NOT NULL UNIQUE,
    name_en VARCHAR(100) NOT NULL UNIQUE,
    local_domain VARCHAR(100) NOT NULL,
    logo VARCHAR(200) NOT NULL,
    secret VARCHAR(200),
    max_seat INT NOT NULL DEFAULT 10,
    multiple_seat_support VARCHAR(20) NOT NULL DEFAULT 'unsupported',
    seat_discount_percent NUMERIC(5,2) NOT NULL DEFAULT 0,
    max_concession INT NOT NULL DEFAULT -1,
    concession_discount_percent NUMERIC(5,2) NOT NULL DEFAULT 0,
    concession_support VARCHAR(20) NOT NULL DEFAULT 'supported',
    display_order INT NOT NULL DEFAULT 99,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.cinema (
    id BIGINT PRIMARY KEY,
    name_vi VARCHAR(150) NOT NULL,
    name_en VARCHAR(150) NOT NULL,
    phone VARCHAR(50),
    logo VARCHAR(200),
    address VARCHAR(250) NOT NULL,
    latitude NUMERIC(10,6),
    longitude NUMERIC(10,6),
    vendor_id BIGINT NOT NULL REFERENCES film.vendor(id),
    location_id BIGINT NOT NULL REFERENCES film.location(id),
    vendor_cinema_id VARCHAR(100) NOT NULL,
    display_order INT NOT NULL DEFAULT 99,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.film (
    id BIGINT PRIMARY KEY,
    name_vi VARCHAR(150) NOT NULL,
    name_en VARCHAR(150) NOT NULL,
    country VARCHAR(100),
    category VARCHAR(150),
    duration INT NOT NULL DEFAULT 99,
    language VARCHAR(100),
    publish_date TIMESTAMP,
    pg_rating VARCHAR(20),
    age INT NOT NULL DEFAULT 0,
    director VARCHAR(100),
    status_id VARCHAR(20) NOT NULL DEFAULT 'nowShowing',
    vendor_id BIGINT NOT NULL REFERENCES film.vendor(id),
    vendor_film_id VARCHAR(100) NOT NULL,
    mapping_status VARCHAR(20) NOT NULL DEFAULT 'mapped',
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.sessions (
    id BIGINT PRIMARY KEY,
    vendor_session_id VARCHAR(100) NOT NULL,
    session_time TIMESTAMP NOT NULL,
    session_version VARCHAR(20) NOT NULL DEFAULT 'subtitling',
    session_dimension VARCHAR(20) NOT NULL DEFAULT 'Film2D',
    version_type VARCHAR(50) NOT NULL DEFAULT 'VER_2D_SUB',
    session_type VARCHAR(50) NOT NULL DEFAULT 'nowShowing',
    vendor_id BIGINT NOT NULL REFERENCES film.vendor(id),
    film_id BIGINT NOT NULL REFERENCES film.film(id),
    cinema_id BIGINT NOT NULL REFERENCES film.cinema(id),
    location_id BIGINT NOT NULL REFERENCES film.location(id),
    vendor_room_id VARCHAR(100),
    vendor_room_name_vi VARCHAR(100),
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.seat_definition (
    id BIGINT PRIMARY KEY,
    name_vi VARCHAR(100) NOT NULL,
    name_en VARCHAR(100) NOT NULL,
    color_code VARCHAR(20) NOT NULL,
    type VARCHAR(30) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.campaign (
    id BIGINT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    description VARCHAR(500),
    vendor_campaign_id VARCHAR(100) NOT NULL,
    vendor_id BIGINT NOT NULL REFERENCES film.vendor(id),
    seat_quantity INT DEFAULT 0,
    concession_quantity INT DEFAULT 0,
    booking_date_from TIMESTAMP NOT NULL,
    booking_date_to TIMESTAMP NOT NULL,
    session_date_from TIMESTAMP NOT NULL,
    session_date_to TIMESTAMP NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    mode VARCHAR(20) NOT NULL DEFAULT 'live',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.sub_campaign (
    id BIGINT PRIMARY KEY,
    campaign_id BIGINT NOT NULL REFERENCES film.campaign(id),
    name VARCHAR(150) NOT NULL,
    code VARCHAR(100) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'active',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.cinema_favourite (
    id BIGINT PRIMARY KEY,
    bank_identity VARCHAR(100) NOT NULL,
    bank_id BIGINT NOT NULL REFERENCES film.bank(id),
    cinema_id BIGINT NOT NULL REFERENCES film.cinema(id),
    vendor_id BIGINT NOT NULL REFERENCES film.vendor(id),
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

-- ----------------------------------------------------------------------------
-- FILM V2 TRANSACTION TABLES (PRE_ORDER & ORDERS)
-- ----------------------------------------------------------------------------

CREATE TABLE film.pre_order (
    id BIGINT PRIMARY KEY,
    api_version VARCHAR(10) NOT NULL DEFAULT 'v4',
    bank_id BIGINT REFERENCES film.bank(id),
    bank_name VARCHAR(100),
    bank_identity VARCHAR(100),
    bank_identity_hash VARCHAR(64),
    promotion_id VARCHAR(100),
    promotion_code VARCHAR(100),
    promotion_amount NUMERIC(18,0) DEFAULT 0,
    promotion_platform_amount NUMERIC(18,0) DEFAULT 0,
    promotion_vendor_amount NUMERIC(18,0) DEFAULT 0,
    promotion_bank_amount NUMERIC(18,0) DEFAULT 0,
    campaign_id BIGINT REFERENCES film.campaign(id),
    sub_campaign_id BIGINT REFERENCES film.sub_campaign(id),
    campaign_type VARCHAR(50) DEFAULT 'normal',
    cinema_id BIGINT REFERENCES film.cinema(id),
    cinema_name_vi VARCHAR(150),
    cinema_address VARCHAR(250),
    film_id BIGINT REFERENCES film.film(id),
    film_name_vi VARCHAR(150),
    location_id BIGINT REFERENCES film.location(id),
    session_id BIGINT REFERENCES film.sessions(id),
    session_type VARCHAR(20),
    session_dimension VARCHAR(20),
    session_time TIMESTAMP,
    vendor_id BIGINT REFERENCES film.vendor(id),
    vendor_name VARCHAR(100),
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.pre_order_customer (
    id BIGINT PRIMARY KEY REFERENCES film.pre_order(id),
    identity_name VARCHAR(100),
    identity_code VARCHAR(100) NOT NULL,
    identity_email VARCHAR(200),
    tax_code VARCHAR(50),
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.pre_order_seat (
    id BIGINT PRIMARY KEY,
    pre_order_id BIGINT NOT NULL REFERENCES film.pre_order(id),
    vendor_seat_id VARCHAR(100) NOT NULL,
    vendor_seat_type VARCHAR(100) NOT NULL,
    vendor_seat_name VARCHAR(100) NOT NULL,
    vendor_seat_price NUMERIC(18,0) NOT NULL,
    platform_seat_type VARCHAR(30) NOT NULL,
    platform_seat_price NUMERIC(18,0) NOT NULL,
    platform_final_price NUMERIC(18,0) NOT NULL,
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE film.pre_order_concession (
    id BIGINT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    pre_order_id BIGINT NOT NULL REFERENCES film.pre_order(id),
    quantity INT NOT NULL DEFAULT 1,
    vendor_concession_name VARCHAR(200),
    platform_concession_price NUMERIC(18,0) NOT NULL,
    platform_final_price NUMERIC(18,0) NOT NULL,
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE film.orders (
    id BIGINT PRIMARY KEY,
    pre_order_id BIGINT REFERENCES film.pre_order(id),
    pay_code VARCHAR(50) NOT NULL UNIQUE,
    status VARCHAR(20) NOT NULL DEFAULT 'initial',
    issue_status VARCHAR(20) NOT NULL DEFAULT 'initial',
    expire_date TIMESTAMP,
    bank_id BIGINT NOT NULL REFERENCES film.bank(id),
    bank_identity VARCHAR(100) NOT NULL,
    bank_identity_hash VARCHAR(64) NOT NULL,
    vendor_seat_original_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    vendor_total_original_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    platform_seat_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    platform_concession_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    platform_total_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    platform_final_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    promotion_id VARCHAR(100),
    promotion_code VARCHAR(100),
    promotion_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    promotion_platform_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    promotion_vendor_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    promotion_bank_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    promotion_status VARCHAR(20),
    billing_id VARCHAR(100),
    billing_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    billing_date TIMESTAMP,
    billing_status VARCHAR(20),
    vendor_booking_no VARCHAR(100),
    number_of_seats INT NOT NULL DEFAULT 0,
    number_of_concessions INT NOT NULL DEFAULT 0,
    campaign_id BIGINT REFERENCES film.campaign(id),
    campaign_type VARCHAR(50) NOT NULL DEFAULT 'normal',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM',
    modified_date TIMESTAMP
);

CREATE TABLE film.order_film (
    id BIGINT PRIMARY KEY REFERENCES film.orders(id),
    cinema_id BIGINT NOT NULL REFERENCES film.cinema(id),
    cinema_name_vi VARCHAR(150) NOT NULL,
    cinema_address VARCHAR(250) NOT NULL,
    film_id BIGINT NOT NULL REFERENCES film.film(id),
    film_name_vi VARCHAR(150) NOT NULL,
    film_category VARCHAR(150),
    film_duration INT NOT NULL DEFAULT 99,
    location_id BIGINT NOT NULL REFERENCES film.location(id),
    session_id BIGINT NOT NULL REFERENCES film.sessions(id),
    session_type VARCHAR(20) NOT NULL DEFAULT 'nowShowing',
    session_dimension VARCHAR(20) NOT NULL DEFAULT 'Film2D',
    session_time TIMESTAMP NOT NULL,
    vendor_id BIGINT NOT NULL REFERENCES film.vendor(id),
    vendor_name VARCHAR(100) NOT NULL,
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE film.order_customer (
    id BIGINT PRIMARY KEY REFERENCES film.orders(id),
    identity_name VARCHAR(100),
    identity_code VARCHAR(100) NOT NULL,
    identity_email VARCHAR(200),
    tax_code VARCHAR(50),
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(100) NOT NULL DEFAULT 'SYSTEM'
);

CREATE TABLE film.order_seat (
    id BIGINT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    order_id BIGINT NOT NULL REFERENCES film.orders(id),
    vendor_seat_id VARCHAR(100) NOT NULL,
    vendor_seat_type VARCHAR(100) NOT NULL,
    vendor_seat_name VARCHAR(100) NOT NULL,
    platform_seat_type VARCHAR(30) NOT NULL,
    platform_seat_price NUMERIC(18,0) NOT NULL,
    platform_final_price NUMERIC(18,0) NOT NULL,
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE film.order_concession (
    id BIGINT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    order_id BIGINT NOT NULL REFERENCES film.orders(id),
    quantity INT NOT NULL DEFAULT 1,
    vendor_concession_name VARCHAR(200),
    platform_concession_price NUMERIC(18,0) NOT NULL,
    platform_final_price NUMERIC(18,0) NOT NULL,
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE film.order_refund (
    id BIGINT PRIMARY KEY,
    refund_code VARCHAR(50) NOT NULL UNIQUE,
    order_id BIGINT NOT NULL REFERENCES film.orders(id),
    pay_code VARCHAR(50) NOT NULL,
    original_amount NUMERIC(18,0) NOT NULL,
    payment_amount NUMERIC(18,0) NOT NULL,
    billing_amount NUMERIC(18,0) NOT NULL,
    refund_request_amount NUMERIC(18,0) NOT NULL,
    refund_amount NUMERIC(18,0) DEFAULT 0,
    status VARCHAR(20) NOT NULL DEFAULT 'initial',
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    approved_date TIMESTAMP
);

CREATE TABLE film.notify_sms (
    id BIGINT PRIMARY KEY,
    order_id BIGINT REFERENCES film.orders(id),
    order_refund_id BIGINT REFERENCES film.order_refund(id),
    receiver VARCHAR(20) NOT NULL,
    type VARCHAR(20) NOT NULL DEFAULT 'order',
    content VARCHAR(2000),
    status VARCHAR(20) NOT NULL DEFAULT 'init',
    server_response_data VARCHAR(1000),
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE film.notify_ott (
    id BIGINT PRIMARY KEY,
    order_id BIGINT REFERENCES film.orders(id),
    order_refund_id BIGINT REFERENCES film.order_refund(id),
    bank_identity VARCHAR(100) NOT NULL,
    type VARCHAR(20) NOT NULL DEFAULT 'order',
    content VARCHAR(2000),
    status VARCHAR(20) NOT NULL DEFAULT 'init',
    server_response_data VARCHAR(1000),
    created_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ----------------------------------------------------------------------------
-- FILM V1 LEGACY TABLES (Matching Film service-Database-Description.xlsx & README)
-- ----------------------------------------------------------------------------

CREATE TABLE film.film_query (
    query_id BIGINT PRIMARY KEY,
    cinema_id BIGINT REFERENCES film.cinema(id),
    film_id BIGINT REFERENCES film.film(id),
    source_book VARCHAR(100),
    created_date TIMESTAMP NOT NULL,
    status CHAR(2) NOT NULL,
    pay_date TIMESTAMP,
    pay_status CHAR(2),
    pay_source VARCHAR(20),
    ss_id BIGINT,
    amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    discount_value NUMERIC(18,0) NOT NULL DEFAULT 0,
    app_mobile VARCHAR(20),
    app_mobile_hash VARCHAR(64) NOT NULL,
    channel_book VARCHAR(100),
    vendor_id BIGINT REFERENCES film.vendor(id),
    promotion_code VARCHAR(50),
    concession_total_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    billing_real_amount NUMERIC(18,0) NOT NULL DEFAULT 0
);

CREATE TABLE film.film_book_ticket_type (
    ticket_type_id BIGINT PRIMARY KEY,
    ss_id BIGINT,
    area_name VARCHAR(100),
    code VARCHAR(20),
    price NUMERIC(18,0) NOT NULL,
    type_name VARCHAR(100),
    quantity INT NOT NULL DEFAULT 1,
    created_date TIMESTAMP NOT NULL,
    status CHAR(1) DEFAULT '1',
    query_id BIGINT NOT NULL REFERENCES film.film_query(query_id)
);

CREATE TABLE film.film_book_seats (
    seat_id BIGINT PRIMARY KEY,
    seat_code VARCHAR(20) NOT NULL,
    seat_type INT,
    seat_status INT DEFAULT 1,
    created_date TIMESTAMP NOT NULL,
    query_id BIGINT NOT NULL REFERENCES film.film_query(query_id)
);

-- Useful indexes for query performance
CREATE INDEX idx_film_orders_created_date ON film.orders(created_date);
CREATE INDEX idx_film_orders_status ON film.orders(status, issue_status);
CREATE INDEX idx_film_pre_order_created_date ON film.pre_order(created_date);
CREATE INDEX idx_film_query_created_date ON film.film_query(created_date);
