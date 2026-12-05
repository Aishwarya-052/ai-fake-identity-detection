import json
import logging
import os
import sqlite3
from pathlib import Path


CREATE_SQLITE = """
CREATE TABLE IF NOT EXISTS screenings (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    document_type TEXT NOT NULL,
    image_name TEXT NOT NULL,
    heatmap_name TEXT NOT NULL,
    reference_name TEXT,
    image_hash TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    ocr_json TEXT NOT NULL,
    forensics_json TEXT NOT NULL,
    face_json TEXT NOT NULL,
    duplicate_json TEXT NOT NULL
)
"""

CREATE_MYSQL = """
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
)
"""


class ScreeningDatabase:
    def __init__(self, sqlite_path):
        self.sqlite_path = Path(sqlite_path)
        self.mysql_config = {
            "host": os.environ.get("MYSQL_HOST", "127.0.0.1"),
            "port": int(os.environ.get("MYSQL_PORT", "3306")),
            "user": os.environ.get("MYSQL_USER", "root"),
            "password": os.environ.get("MYSQL_PASSWORD", ""),
            "database": os.environ.get("MYSQL_DATABASE", "identity_screening"),
            "connection_timeout": 2,
        }
        self.backend = "sqlite"
        if os.environ.get("USE_MYSQL", "true").lower() not in {"0", "false", "no"}:
            try:
                self._connect_mysql().close()
                self.backend = "mysql"
                self._initialize_mysql()
            except Exception as error:
                logging.warning("MySQL unavailable; using local SQLite database: %s", error)
                self.backend = "sqlite"
        self._initialize_sqlite()

    def _connect_mysql(self):
        import mysql.connector

        return mysql.connector.connect(**self.mysql_config)

    def _initialize_mysql(self):
        connection = self._connect_mysql()
        try:
            cursor = connection.cursor()
            cursor.execute(CREATE_MYSQL)
            connection.commit()
        finally:
            connection.close()

    def _connect_sqlite(self):
        connection = sqlite3.connect(str(self.sqlite_path), timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize_sqlite(self):
        with self._connect_sqlite() as connection:
            connection.execute(CREATE_SQLITE)

    def _execute(self, sql, values=(), fetch=None):
        if self.backend == "mysql":
            connection = None
            try:
                connection = self._connect_mysql()
                cursor = connection.cursor(dictionary=True)
                cursor.execute(sql.replace("?", "%s"), values)
                result = cursor.fetchall() if fetch == "all" else cursor.fetchone() if fetch == "one" else None
                if fetch is None:
                    connection.commit()
                return result
            except Exception as error:
                logging.error("MySQL operation failed; switching to SQLite: %s", error)
                self.backend = "sqlite"
            finally:
                if connection is not None:
                    connection.close()
        with self._connect_sqlite() as connection:
            cursor = connection.execute(sql, values)
            if fetch == "all":
                return cursor.fetchall()
            if fetch == "one":
                return cursor.fetchone()
            return None

    def _record(self, row):
        if row is None:
            return None
        item = dict(row)
        for key in ("ocr", "forensics", "face", "duplicate"):
            item[key] = json.loads(item.pop(key + "_json"))
        return item

    def save_record(self, record):
        columns = (
            "id, created_at, document_type, image_name, heatmap_name, reference_name, "
            "image_hash, risk_level, ocr_json, forensics_json, face_json, duplicate_json"
        )
        values = (
            record["id"], record["created_at"], record["document_type"], record["image_name"],
            record["heatmap_name"], record["reference_name"], record["image_hash"], record["risk_level"],
            json.dumps(record["ocr"]), json.dumps(record["forensics"]), json.dumps(record["face"]),
            json.dumps(record["duplicate"]),
        )
        self._execute(f"INSERT INTO screenings ({columns}) VALUES ({','.join('?' for _ in values)})", values)

    def get_record(self, screening_id):
        row = self._execute("SELECT * FROM screenings WHERE id = ?", (screening_id,), "one")
        return self._record(row)

    def list_records(self):
        rows = self._execute("SELECT * FROM screenings ORDER BY created_at DESC", fetch="all")
        return [self._record(row) for row in rows]

    def find_duplicate(self, id_number, image_hash):
        compact_id = "".join(id_number.upper().split()).replace("-", "") if id_number else ""
        prior = self.list_records()
        matches = []
        for item in prior:
            old_id = "".join(item["ocr"]["fields"].get("id_number", "").upper().split()).replace("-", "")
            same_id = bool(compact_id if id_number else "") and old_id == compact_id
            same_image = item["image_hash"] == image_hash
            if same_id or same_image:
                matches.append(item["id"])
        return {"is_duplicate": bool(matches), "matches": matches, "match_reason": "ID number or image hash" if matches else None}
