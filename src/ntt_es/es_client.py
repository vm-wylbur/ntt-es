# Author: PB and Claude
# Date: 2025-11-22
# License: (c) HRDAG, 2025, GPL-2 or newer
#
# ---
# ntt-es/src/ntt_es/es_client.py

"""Elasticsearch client for email indexing."""

from datetime import datetime, timezone
from typing import Any

from elasticsearch import Elasticsearch


class EmailIndexer:
    """Elasticsearch client for indexing emails."""

    def __init__(self, es_url: str = "http://localhost:9200", index_name: str = "ntt-emails"):
        """
        Initialize Elasticsearch client.

        Args:
            es_url: Elasticsearch server URL
            index_name: Index name for emails
        """
        # Disable SSL verification for local development
        self.es = Elasticsearch([es_url], verify_certs=False, ssl_show_warn=False)
        self.index_name = index_name

    def create_index(self) -> None:
        """Create the email index with appropriate mappings."""
        if self.es.indices.exists(index=self.index_name):
            return

        mappings = {
            "properties": {
                "blobid": {"type": "keyword"},
                "from": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
                "to": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
                "cc": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
                "bcc": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
                "subject": {"type": "text"},
                "date": {"type": "date", "format": "strict_date_optional_time||epoch_millis"},
                "message_id": {"type": "keyword"},
                "in_reply_to": {"type": "keyword"},
                "references": {"type": "keyword"},
                "body": {"type": "text"},
                "attachments": {
                    "type": "nested",
                    "properties": {
                        "filename": {"type": "keyword"},
                        "content_type": {"type": "keyword"},
                        "size": {"type": "long"},
                    },
                },
                "has_attachments": {"type": "boolean"},
                "email_format": {"type": "keyword"},
                "indexed_at": {"type": "date"},
            }
        }

        self.es.indices.create(index=self.index_name, mappings=mappings)

    def index_email(self, blobid: str, email_data: dict[str, Any], email_format: str) -> None:
        """
        Index an email document to Elasticsearch.

        Args:
            blobid: Unique blob ID
            email_data: Parsed email fields
            email_format: Email format (eml, emlx, mbox, etc.)
        """
        doc = {
            "blobid": blobid,
            **email_data,
            "email_format": email_format,
            "indexed_at": datetime.now(timezone.utc).isoformat(),
        }

        self.es.index(index=self.index_name, id=blobid, document=doc)

    def bulk_index_emails(
        self, emails: list[tuple[str, dict[str, Any], str]]
    ) -> tuple[int, list[str]]:
        """
        Bulk index multiple emails.

        Args:
            emails: List of (blobid, email_data, email_format) tuples

        Returns:
            Tuple of (success_count, failed_blobids)
        """
        from elasticsearch.helpers import bulk

        actions = []
        for blobid, email_data, email_format in emails:
            doc = {
                "blobid": blobid,
                **email_data,
                "email_format": email_format,
                "indexed_at": datetime.now(timezone.utc).isoformat(),
            }
            actions.append(
                {
                    "_index": self.index_name,
                    "_id": blobid,
                    **doc,  # Spread doc fields directly, not nested under _source
                }
            )

        success, failed = bulk(self.es, actions, raise_on_error=False, stats_only=False)

        # Extract failed IDs and log errors
        failed_ids = []
        if failed:
            for item in failed:
                # Handle both index and create operations
                op_result = item.get("index") or item.get("create") or {}
                if "_id" in op_result:
                    failed_ids.append(op_result["_id"])
                # Log error details
                if "error" in op_result:
                    print(f"ES indexing error for {op_result.get('_id')}: {op_result['error']}")

        return success, failed_ids

    def close(self) -> None:
        """Close Elasticsearch connection."""
        self.es.close()
