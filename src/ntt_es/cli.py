# Author: PB and Claude
# Date: 2025-11-22
# License: (c) HRDAG, 2025, GPL-2 or newer
#
# ---
# ntt-es/src/ntt_es/cli.py

"""CLI entrypoint for NTT-ES email ingestion."""

import argparse
import logging
import sys
from pathlib import Path

from tqdm import tqdm

from ntt_es.db import Database
from ntt_es.es_client import EmailIndexer
from ntt_es.parsers.rfc822 import RFC822Parser

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def ingest_emails(
    db_conn: str,
    es_url: str,
    es_index: str,
    batch_size: int,
    limit: int | None,
) -> None:
    """
    Ingest emails from database to Elasticsearch.

    Args:
        db_conn: PostgreSQL connection string
        es_url: Elasticsearch URL
        es_index: Elasticsearch index name
        batch_size: Number of emails to process per batch
        limit: Maximum number of emails to process (None = all)
    """
    logger.info("Starting email ingestion")
    logger.info(f"Database: {db_conn}")
    logger.info(f"Elasticsearch: {es_url} -> {es_index}")
    logger.info(f"Batch size: {batch_size}")

    # Initialize components
    db = Database(db_conn)
    indexer = EmailIndexer(es_url, es_index)
    parser = RFC822Parser()

    try:
        # Ensure ES index exists
        logger.info("Creating Elasticsearch index if needed...")
        indexer.create_index()

        # Connect to database
        db.connect()

        total_processed = 0
        total_success = 0
        total_failed = 0

        with tqdm(desc="Processing emails", unit="email") as pbar:
            while True:
                # Get batch of pending blobs
                blobs = list(db.get_pending_email_blobs(limit=batch_size))

                if not blobs:
                    logger.info("No more pending emails to process")
                    break

                logger.info(f"Processing batch of {len(blobs)} emails")

                batch_for_es = []

                for blob in blobs:
                    try:
                        # Read blob file
                        blob_path = Path(blob.blob_path)
                        if not blob_path.exists():
                            logger.warning(f"Blob file not found: {blob.blob_path}")
                            db.mark_failed(blob.blobid, "file_not_found", f"File not found: {blob.blob_path}")
                            total_failed += 1
                            pbar.update(1)
                            continue

                        # Parse email
                        email_data = parser.parse_file(blob_path)

                        # Detect format (simple heuristic for now)
                        email_format = "rfc822"
                        if blob_path.suffix.lower() == ".emlx":
                            email_format = "emlx"
                        elif blob_path.suffix.lower() == ".eml":
                            email_format = "eml"

                        # Add to batch
                        batch_for_es.append((blob.blobid, email_data, email_format))

                    except Exception as e:
                        logger.error(f"Error parsing {blob.blobid}: {e}")
                        db.mark_failed(blob.blobid, "parse_error", str(e))
                        total_failed += 1
                        pbar.update(1)

                # Bulk index to Elasticsearch
                if batch_for_es:
                    try:
                        success_count, failed_ids = indexer.bulk_index_emails(batch_for_es)
                        total_success += success_count

                        # Mark successful in database
                        for blobid, _, email_format in batch_for_es:
                            if blobid not in failed_ids:
                                db.mark_indexed(blobid, email_format, es_index)
                            else:
                                db.mark_failed(blobid, "es_error", "Elasticsearch indexing failed")
                                total_failed += 1

                        pbar.update(len(batch_for_es))

                    except Exception as e:
                        logger.error(f"Batch indexing error: {e}")
                        # Mark all as failed
                        for blobid, _, _ in batch_for_es:
                            db.mark_failed(blobid, "es_error", str(e))
                        total_failed += len(batch_for_es)
                        pbar.update(len(batch_for_es))

                total_processed += len(blobs)

                # Check limit
                if limit and total_processed >= limit:
                    logger.info(f"Reached limit of {limit} emails")
                    break

        logger.info(f"Ingestion complete: {total_success} success, {total_failed} failed")

    finally:
        db.close()
        indexer.close()


def main():
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="NTT Elasticsearch email ingestion")

    parser.add_argument(
        "--db",
        default="dbname=copyjob",
        help="PostgreSQL connection string (default: dbname=copyjob)",
    )
    parser.add_argument(
        "--es-url",
        default="http://localhost:9200",
        help="Elasticsearch URL (default: http://localhost:9200)",
    )
    parser.add_argument(
        "--index",
        default="ntt-emails",
        help="Elasticsearch index name (default: ntt-emails)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=100,
        help="Batch size for processing (default: 100)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Maximum number of emails to process (default: unlimited)",
    )

    args = parser.parse_args()

    try:
        ingest_emails(
            db_conn=args.db,
            es_url=args.es_url,
            es_index=args.index,
            batch_size=args.batch_size,
            limit=args.limit,
        )
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
