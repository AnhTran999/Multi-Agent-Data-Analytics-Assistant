-- ============================================================================
-- 02_schema_vntaxi.sql
-- VNPAY VnTaxi Service Mock Schema (Mapped from MongoDB dwhtaxi / Excel Schema)
-- NOTE: Intentionally omits COMMENT ON TABLE/COLUMN so Task 4 Onboarding Agent
--       populates clean descriptions, PII/Secret tags, and Glossary into OpenMetadata.
-- CRITICAL TIMEZONE CONVENTION:
--       created_at, updated_at, paid_time are stored in UTC (+00:00) without tz,
--       replicating MongoDB ISODate in VNPAY Lakehouse.
--       Analytics queries MUST apply (+ INTERVAL '7 hours') for Vietnam time!
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS vntaxi;

CREATE TABLE vntaxi.dim_bank (
    bank_id VARCHAR(20) PRIMARY KEY,
    bank_code VARCHAR(30) NOT NULL,
    bank_name VARCHAR(100) NOT NULL,
    bank_group VARCHAR(30) NOT NULL
);

CREATE TABLE vntaxi.taxi_companies (
    id VARCHAR(32) PRIMARY KEY,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    code VARCHAR(50) NOT NULL UNIQUE,
    name VARCHAR(150) NOT NULL,
    created_at TIMESTAMP NOT NULL
);

CREATE TABLE vntaxi.merchants (
    id VARCHAR(32) PRIMARY KEY,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    merchant_code VARCHAR(50) NOT NULL,
    merchant_brand VARCHAR(100),
    merchant_name VARCHAR(200) NOT NULL,
    merchant_city VARCHAR(100),
    merchant_type VARCHAR(20) DEFAULT '4121',
    terminal_id VARCHAR(50),
    terminal_name VARCHAR(100),
    wallet_account_no VARCHAR(50),
    beneficiary_wallet_account_no VARCHAR(50),
    pay_on_behalf_tmncode VARCHAR(50),
    pay_on_behalf_user_name VARCHAR(100),
    pay_on_behalf_password VARCHAR(200),
    pay_on_behalf_secret VARCHAR(200),
    taxi_company_id VARCHAR(32) REFERENCES vntaxi.taxi_companies(id),
    brand_code VARCHAR(50),
    brand_name VARCHAR(150),
    master_merchant_code VARCHAR(50) DEFAULT 'A000000775',
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP
);

CREATE TABLE vntaxi.trips (
    id VARCHAR(32) PRIMARY KEY,
    partner_trip_id VARCHAR(64),
    trip_no VARCHAR(50) NOT NULL UNIQUE,
    txn_id BIGINT,
    customer_id VARCHAR(32),
    customer_name VARCHAR(150),
    customer_mobile_no VARCHAR(20),
    customer_mobile_no_hash VARCHAR(64) NOT NULL,
    customer_session_id VARCHAR(64),
    driver_code VARCHAR(50),
    driver_name VARCHAR(150),
    driver_mobile_no VARCHAR(20),
    origin_address VARCHAR(300),
    origin_full_address VARCHAR(500),
    destination_address VARCHAR(300),
    total_price NUMERIC(18,0) NOT NULL DEFAULT 0,
    real_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    payment_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    discount_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    tx_discount_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    discount_status INT NOT NULL DEFAULT 0,
    voucher VARCHAR(50) DEFAULT '',
    tip_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    surcharge NUMERIC(18,0) NOT NULL DEFAULT 0,
    refunded_amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    payment_method INT NOT NULL DEFAULT 2,
    auto_payment_enabled BOOLEAN NOT NULL DEFAULT TRUE,
    payment_status INT NOT NULL DEFAULT 0,
    rating INT DEFAULT 0,
    status INT NOT NULL DEFAULT 0,
    no_driver_found BOOLEAN NOT NULL DEFAULT FALSE,
    cancel_by_driver BOOLEAN NOT NULL DEFAULT FALSE,
    cancel_by_call_center BOOLEAN NOT NULL DEFAULT FALSE,
    cancel_by_partner BOOLEAN NOT NULL DEFAULT FALSE,
    paid BOOLEAN NOT NULL DEFAULT FALSE,
    paid_time TIMESTAMP,
    refunded BOOLEAN NOT NULL DEFAULT FALSE,
    distance NUMERIC(10,3) DEFAULT 0,
    duration NUMERIC(10,2) DEFAULT 0,
    service_type INT DEFAULT 0,
    vehicle_type_name VARCHAR(50) DEFAULT 'Taxi 4 chỗ',
    company_code VARCHAR(50) NOT NULL,
    company_name VARCHAR(150) NOT NULL,
    brand_code VARCHAR(50),
    brand_name VARCHAR(150),
    merchant_id VARCHAR(50),
    merchant_name VARCHAR(150),
    merchant_city VARCHAR(100),
    bank_id VARCHAR(20) REFERENCES vntaxi.dim_bank(bank_id),
    paid_bank_id VARCHAR(20),
    stages JSONB,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP
);

CREATE TABLE vntaxi.booking_places (
    id VARCHAR(32) PRIMARY KEY,
    trip_id VARCHAR(32) NOT NULL REFERENCES vntaxi.trips(id),
    phone_number VARCHAR(20),
    customer_name VARCHAR(150),
    address VARCHAR(300),
    country VARCHAR(50) DEFAULT 'Vietnam',
    city VARCHAR(100) NOT NULL,
    district VARCHAR(100) NOT NULL,
    ward VARCHAR(100),
    route VARCHAR(200),
    distance NUMERIC(10,2),
    status INT NOT NULL DEFAULT 1,
    payment_amount NUMERIC(18,0) DEFAULT 0,
    discount_amount NUMERIC(18,0) DEFAULT 0,
    total_price NUMERIC(18,0) DEFAULT 0,
    real_amount NUMERIC(18,0) DEFAULT 0,
    payment_method INT NOT NULL DEFAULT 2,
    company_code VARCHAR(50),
    company_name VARCHAR(150),
    merchant_id VARCHAR(50),
    merchant_name VARCHAR(150),
    driver_name VARCHAR(150),
    driver_mobile_no VARCHAR(20),
    created_at TIMESTAMP NOT NULL
);

CREATE TABLE vntaxi.session_trackings (
    id VARCHAR(32) PRIMARY KEY,
    session_id VARCHAR(64) NOT NULL,
    client_id VARCHAR(32),
    user_name VARCHAR(30),
    user_name_hash VARCHAR(64) NOT NULL,
    full_name VARCHAR(150),
    lang VARCHAR(10) DEFAULT 'vi',
    request_count INT NOT NULL DEFAULT 1,
    fail_count INT NOT NULL DEFAULT 0,
    bought_count INT NOT NULL DEFAULT 0,
    cancel_count INT NOT NULL DEFAULT 0,
    customer_cancels_count INT NOT NULL DEFAULT 0,
    driver_cancels_count INT NOT NULL DEFAULT 0,
    partner_cancels_count INT NOT NULL DEFAULT 0,
    cash_paid_count INT NOT NULL DEFAULT 0,
    online_paid_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL
);

CREATE TABLE vntaxi.trip_ratings (
    id VARCHAR(32) PRIMARY KEY,
    trip_id VARCHAR(32) NOT NULL REFERENCES vntaxi.trips(id),
    customer_id VARCHAR(32),
    customer_mobile_no VARCHAR(20),
    customer_name VARCHAR(150),
    message VARCHAR(500),
    rating INT NOT NULL,
    updated_at TIMESTAMP NOT NULL
);

CREATE TABLE vntaxi.payments (
    id VARCHAR(32) PRIMARY KEY,
    trip_id VARCHAR(32) REFERENCES vntaxi.trips(id),
    txn_id VARCHAR(50) NOT NULL,
    bank_code VARCHAR(30),
    mobile VARCHAR(20),
    account_no VARCHAR(50),
    real_amount NUMERIC(18,0) DEFAULT 0,
    voucher_code VARCHAR(50) DEFAULT '',
    amount NUMERIC(18,0) NOT NULL DEFAULT 0,
    pay_date VARCHAR(20),
    code VARCHAR(10) DEFAULT '00',
    message VARCHAR(200),
    created_at TIMESTAMP NOT NULL
);

CREATE INDEX idx_vntaxi_trips_created_at ON vntaxi.trips(created_at);
CREATE INDEX idx_vntaxi_trips_company_status ON vntaxi.trips(company_code, status);
CREATE INDEX idx_vntaxi_booking_places_trip_id ON vntaxi.booking_places(trip_id);
CREATE INDEX idx_vntaxi_booking_places_district ON vntaxi.booking_places(district);
CREATE INDEX idx_vntaxi_sessions_created_at ON vntaxi.session_trackings(created_at);
