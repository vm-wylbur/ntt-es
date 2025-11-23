# Author: PB and Claude
# Date: 2025-11-22
# License: (c) HRDAG, 2025, GPL-2 or newer
#
# ---
# ntt-es/src/ntt_es/db.py

"""Database access for NTT copyjob database."""

from dataclasses import dataclass
from typing import Iterator

import psycopg
from psycopg.rows import class_row


@dataclass
class EmailBlob:
    """Email blob record from database."""

    blobid: str
    mime_type: str | None
    size: int

    @property
    def blob_path(self) -> str:
        """Construct blob path from blobid hash."""
        return f"/data/fast/ntt/by-hash/{self.blobid[:2]}/{self.blobid[2:4]}/{self.blobid}"


class Database:
    """Database connection manager for NTT copyjob database."""

    def __init__(self, conninfo: str = "dbname=copyjob"):
        """
        Initialize database connection.

        Args:
            conninfo: PostgreSQL connection string
        """
        self.conninfo = conninfo
        self._conn: psycopg.Connection | None = None

    def connect(self) -> None:
        """Establish database connection."""
        self._conn = psycopg.connect(self.conninfo)

    def close(self) -> None:
        """Close database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self):
        """Context manager entry."""
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.close()

    def get_pending_email_blobs(self, limit: int = 1000) -> Iterator[EmailBlob]:
        """
        Get email blobs that need to be indexed to Elasticsearch.

        Yields blobs where:
        - assigned_filetype = 1 (email)
        - exclude_from_index IS NULL OR exclude_from_index = FALSE
        - NOT EXISTS in email_index_progress OR status != 'success'

        Args:
            limit: Maximum number of blobs to return per batch

        Yields:
            EmailBlob objects with blobid, path, mime_type, size
        """
        if not self._conn:
            raise RuntimeError("Database not connected")

        query = """
            SELECT
                b.blobid,
                b.mime_type,
                b.size
            FROM blobs b
            WHERE b.assigned_filetype = 1
              AND (b.exclude_from_index IS NULL OR b.exclude_from_index = FALSE)
              AND NOT EXISTS (
                  SELECT 1 FROM email_index_progress eip
                  WHERE eip.blobid = b.blobid
                    AND eip.status = 'success'
              )
            ORDER BY b.blobid
            LIMIT %s
        """

        with self._conn.cursor(row_factory=class_row(EmailBlob)) as cur:
            cur.execute(query, (limit,))
            yield from cur

    def mark_indexed(
        self, blobid: str, email_format: str, es_index: str
    ) -> None:
        """
        Mark a blob as successfully indexed to Elasticsearch.

        Args:
            blobid: Blob ID that was indexed
            email_format: Detected email format
            es_index: Elasticsearch index name
        """
        if not self._conn:
            raise RuntimeError("Database not connected")

        query = """
            INSERT INTO email_index_progress
                (blobid, status, email_format, es_index, indexed_at)
            VALUES
                (%s, 'success', %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (blobid) DO UPDATE SET
                status = 'success',
                email_format = EXCLUDED.email_format,
                es_index = EXCLUDED.es_index,
                indexed_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
        """

        with self._conn.cursor() as cur:
            cur.execute(query, (blobid, email_format, es_index))
        self._conn.commit()

    def mark_failed(
        self, blobid: str, error_type: str, error_message: str
    ) -> None:
        """
        Mark a blob as failed during indexing.

        Args:
            blobid: Blob ID that failed
            error_type: Type of error (parse_error, encoding_error, es_error)
            error_message: Detailed error message
        """
        if not self._conn:
            raise RuntimeError("Database not connected")

        query = """
            INSERT INTO email_index_progress
                (blobid, status, error_type, error_message)
            VALUES
                (%s, 'failed', %s, %s)
            ON CONFLICT (blobid) DO UPDATE SET
                status = 'failed',
                error_type = EXCLUDED.error_type,
                error_message = EXCLUDED.error_message,
                updated_at = CURRENT_TIMESTAMP
        """

        with self._conn.cursor() as cur:
            cur.execute(query, (blobid, error_type, error_message))
        self._conn.commit()
