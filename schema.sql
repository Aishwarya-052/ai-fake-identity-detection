CREATE DATABASE IF NOT EXISTS identity_screening
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE identity_screening;

CREATE TABLE IF NOT EXISTS screenings (
    id VARCHAR(64) PRIMARY KEY,
    created_at VARCHAR(40) NOT NULL,
    document_type VARCHAR(80) NOT NULL,
    image_name VARCHAR(255) NOT NULL,
    heatmap_name VARCHAR(255) NOT NULL,
    reference_name VARCHAR(255),
    image_hash CHAR(64) NOT NULL,
    risk_level VARCHAR(32) NOT NULL,
    ocr_json LONGTEXT NOT NULL,
    forensics_json LONGTEXT NOT NULL,
    face_json LONGTEXT NOT NULL,
    duplicate_json LONGTEXT NOT NULL
);
