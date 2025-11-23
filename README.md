<!--
Author: PB and Claude
Date: 2025-11-22
License: (c) HRDAG, 2025, GPL-2 or newer

---
ntt-es/README.md
-->

# NTT-ES: Email Elasticsearch Ingestion

Indexes email blobs from NTT's copyjob database into Elasticsearch for full-text search and analysis.

## Overview

NTT-ES processes deduplicated email blobs from the NTT disk archival system and indexes them to Elasticsearch. It supports multiple email formats including RFC822/EML, Apple Mail (EMLX), and Maildir.

## Architecture

- **Database Layer** (`db.py`): Queries copyjob database for email blobs marked with `assigned_filetype=1`
- **Parsers** (`parsers/`): Format-specific email parsers (RFC822, EMLX, etc.)
- **ES Client** (`es_client.py`): Elasticsearch indexing with bulk operations
- **CLI** (`cli.py`): Main ingestion orchestrator with progress tracking

## Installation

```bash
cd /home/pball/projects/ntt-es
python -m venv venv
source venv/bin/activate
pip install -e .
```

## Usage

```bash
# Basic usage (defaults: dbname=copyjob, localhost:9200, index=ntt-emails)
ntt-es-ingest

# Custom configuration
ntt-es-ingest --db "dbname=copyjob host=db.local" \
              --es-url "http://es.local:9200" \
              --index "my-emails" \
              --batch-size 500

# Test run with limit
ntt-es-ingest --limit 100
```

## Database Schema

Requires NTT database with:
- `blobs.assigned_filetype = 1` for email blobs
- `email_index_progress` table for tracking (created via `sql/create-email-index-progress-table.sql`)

## Status

**Phase 2 Complete**: Project structure, core modules, basic RFC822 parser, and CLI ingestion script.

**Next Steps**:
- Add parsers for EMLX, mbox, Maildir formats
- Implement attachment extraction
- Add retry logic and error recovery
- Performance tuning for 1M+ blob ingestion

## Related Documentation

See `docs/email-ingestion.md` for detailed architecture and design decisions.
