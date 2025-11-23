# Author: PB and Claude
# Date: 2025-11-22
# License: (c) HRDAG, 2025, GPL-2 or newer
#
# ---
# ntt-es/src/ntt_es/parsers/rfc822.py

"""RFC822/EML email format parser."""

import email
from email import policy
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import chardet


class RFC822Parser:
    """Parser for RFC822/EML email messages."""

    def parse_file(self, file_path: Path) -> dict[str, Any]:
        """
        Parse an RFC822/EML email file.

        Args:
            file_path: Path to email file

        Returns:
            Dictionary with extracted email fields

        Raises:
            ValueError: If file cannot be parsed
        """
        # Read file with encoding detection
        raw_data = file_path.read_bytes()
        detected = chardet.detect(raw_data)
        encoding = detected.get("encoding") or "utf-8"

        try:
            text = raw_data.decode(encoding)
        except (UnicodeDecodeError, AttributeError, LookupError):
            # Fallback to utf-8 with error handling
            text = raw_data.decode("utf-8", errors="replace")

        # Parse email
        msg: EmailMessage = email.message_from_string(text, policy=policy.default)

        # Extract fields
        return self._extract_fields(msg)

    def parse_bytes(self, data: bytes) -> dict[str, Any]:
        """
        Parse RFC822 email from bytes.

        Args:
            data: Raw email bytes

        Returns:
            Dictionary with extracted email fields
        """
        detected = chardet.detect(data)
        encoding = detected.get("encoding") or "utf-8"

        try:
            text = data.decode(encoding)
        except (UnicodeDecodeError, AttributeError, LookupError):
            text = data.decode("utf-8", errors="replace")

        msg: EmailMessage = email.message_from_string(text, policy=policy.default)
        return self._extract_fields(msg)

    def _parse_date(self, date_str: str) -> str | None:
        """
        Parse RFC822 date to ISO 8601 format for Elasticsearch.

        Args:
            date_str: RFC822 date string

        Returns:
            ISO 8601 formatted date string or None if parsing fails
        """
        if not date_str or not date_str.strip():
            return None

        try:
            dt = parsedate_to_datetime(date_str)
            return dt.isoformat()
        except (TypeError, ValueError):
            return None

    def _extract_fields(self, msg: EmailMessage) -> dict[str, Any]:
        """
        Extract structured fields from email message.

        Args:
            msg: Parsed email message

        Returns:
            Dictionary with email metadata and content
        """
        # Get body content
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    payload = part.get_payload(decode=True)
                    if payload:
                        try:
                            body = payload.decode("utf-8", errors="replace")
                        except AttributeError:
                            body = str(payload)
                    break
        else:
            payload = msg.get_payload(decode=True)
            if payload:
                try:
                    body = payload.decode("utf-8", errors="replace")
                except AttributeError:
                    body = str(payload)

        # Extract attachments info
        attachments = []
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_disposition() == "attachment":
                    attachments.append(
                        {
                            "filename": part.get_filename(),
                            "content_type": part.get_content_type(),
                            "size": len(part.get_payload(decode=True) or b""),
                        }
                    )

        # Parse and convert date to ISO 8601
        date_iso = self._parse_date(str(msg.get("Date", "")))

        result = {
            "from": str(msg.get("From", "")),
            "to": str(msg.get("To", "")),
            "cc": str(msg.get("Cc", "")),
            "bcc": str(msg.get("Bcc", "")),
            "subject": str(msg.get("Subject", "")),
            "message_id": str(msg.get("Message-ID", "")),
            "in_reply_to": str(msg.get("In-Reply-To", "")),
            "references": str(msg.get("References", "")),
            "body": body,
            "attachments": attachments,
            "has_attachments": len(attachments) > 0,
        }

        # Only include date if it parsed successfully
        if date_iso:
            result["date"] = date_iso

        return result
