# NTT-ES: Email Ingestion Pipeline

## Project Overview

NTT-ES is an indexing system that ingests email data from the NTT (file enumeration and storage) database into Elasticsearch. The goal is to create a searchable, queryable archive of 35+ years of email across multiple client formats, enabling full-text search, temporal analysis, and AI-powered summarization.

**Scale:**
- ~1.2M unique email blobs (deduplicated)
- 6+ email client formats from 1990s-present
- Expected ES index size: 9-12TB
- Source: NTT PostgreSQL database + ZFS storage

## Elasticsearch Architecture

### Core Concepts

**Indices:**
An index is a collection of documents with similar characteristics. For email, we'll likely use time-based indices:
- `email-archive-1990`, `email-archive-1991`, etc.
- Or monthly: `email-archive-1998-01`, `email-archive-1998-02`

**Documents:**
Each email becomes a JSON document with fields like:
```json
{
  "blob_hash": "sha256...",
  "from": "sender@example.com",
  "to": ["recipient@example.com"],
  "subject": "...",
  "date": "1998-03-15T10:30:00Z",
  "body_text": "...",
  "body_html": "...",
  "paths": ["/archive/mail/1998/...", ...],
  "format": "eml"
}
```

**Mappings:**
Define how fields are indexed and stored:
- `text` fields: analyzed for full-text search (subject, body)
- `keyword` fields: exact match, aggregations (from, to, blob_hash)
- `date` fields: temporal queries
- Multi-fields: e.g., `from` as both text (searchable) and keyword (aggregatable)

**Shards:**
Indices are divided into shards for distributed storage/search. Each shard is a Lucene index.

**Replicas:**
Copies of shards for redundancy and query throughput.

### Search Capabilities

**Full-text search:**
```json
{
  "query": {
    "match": {
      "body_text": "Guatemala project"
    }
  }
}
```

**Temporal queries:**
```json
{
  "query": {
    "range": {
      "date": {
        "gte": "1998-01-01",
        "lte": "1998-12-31"
      }
    }
  }
}
```

**Aggregations:**
Email volume by year, top senders, etc.

**Highlighting:**
Show matching text snippets in search results.

### Bulk Indexing

ES provides a bulk API for efficient batch indexing:
```python
from elasticsearch import helpers

actions = [
    {
        "_index": "email-archive-1998",
        "_id": blob_hash,
        "_source": email_document
    }
    for email_document in batch
]
helpers.bulk(es, actions)
```

Typical batch sizes: 1000-5000 documents.

## Email Format Landscape

### Format Distribution (Unique Blobs)

From NTT database analysis:

| Format | Unique Blobs | Notes |
|--------|--------------|-------|
| .eml files | 431,462 | Standard RFC822 |
| message/rfc822 MIME | 543,570 | RFC822 via MIME type |
| .emlx (Apple Mail) | 561,674 | Apple's XML wrapper + RFC822 |
| Maildir | ~227,000 | Unix maildir format |
| .mbox files | 5,769 | Unix mbox (multi-message containers) |
| application/mbox MIME | 13,474 | mbox via MIME type |
| .msg (Outlook) | 365 | Microsoft Outlook format |
| Eudora .mbx | 90 | Eudora mailbox format |
| .dbx (Outlook Express) | 23 | Outlook Express format |
| TNEF (winmail.dat) | 85 | Microsoft TNEF attachments |

**Total: ~1.1-1.2M unique blobs**

**Key insight:** Massive file duplication (e.g., 21.9M .eml files → 431K unique blobs). We index unique blobs and store all paths as an array field.

### Format Characteristics

**RFC822 (.eml, message/rfc822):**
- Standard internet message format (RFC 2822/5322)
- Headers + body, MIME multipart support
- Most common, well-supported

**EMLX (Apple Mail):**
- Proprietary Apple format
- XML plist header + byte count + RFC822 message
- Requires custom parser

**Maildir:**
- One file per message
- Stored in `cur/`, `new/`, `tmp/` directories
- Filename encodes flags (`:2,S` = seen, etc.)

**Mbox:**
- Multiple messages in single file
- Messages separated by `From ` lines
- One blob → multiple ES documents

**Outlook .msg:**
- Microsoft's compound document format
- Requires specialized parser
- Contains rich metadata, attachments

**Eudora .mbx:**
- Variant of mbox format
- Uses `???@???` in From lines
- Companion .toc index files

**Outlook Express .dbx:**
- Proprietary binary format
- Requires external tool (undbx) for extraction

**TNEF (winmail.dat):**
- Microsoft's transport format
- Often contains attachments or rich formatting
- Appears as email attachment

## Parser Libraries

### Python Standard Library

**email.parser (RFC822, .eml):**
```python
import email
from email import policy

with open('message.eml', 'rb') as f:
    msg = email.message_from_binary_file(f, policy=policy.default)

from_addr = msg.get('From')
subject = msg.get('Subject')
body = msg.get_body(preferencelist=('plain',)).get_content()
```

**mailbox.mbox (mbox, Eudora .mbx):**
```python
import mailbox

mbox = mailbox.mbox('mailbox.mbox')
for message in mbox:
    # Standard email.message.Message objects
    subject = message['subject']
```

**mailbox.Maildir (Maildir):**
```python
import mailbox

maildir = mailbox.Maildir('/path/to/maildir')
for message in maildir:
    # Standard parsing
```

### Third-Party Libraries

**extract-msg (Outlook .msg):**
```bash
pip install extract-msg
```

```python
import extract_msg

msg = extract_msg.Message('message.msg')
print(msg.sender)      # 'sender@example.com'
print(msg.date)        # datetime object
print(msg.subject)
print(msg.body)        # Plain text body
print(msg.htmlBody)    # HTML body if present

# Attachments
for attachment in msg.attachments:
    print(attachment.longFilename)
```

**tnefparse (TNEF/winmail.dat):**
```bash
pip install tnefparse
```

```python
from tnefparse import TNEF

with open('winmail.dat', 'rb') as f:
    tnef = TNEF(f.read())

for attachment in tnef.attachments:
    print(attachment.name)
    # attachment.data contains bytes
```

**undbx (Outlook Express .dbx):**

Not a Python library - C tool that extracts .dbx to .eml files:

```bash
# Install from source or package manager
git clone https://github.com/ZungBang/undbx
cd undbx
make
sudo make install

# Usage
undbx -o output_dir input.dbx
# Creates individual .eml files
```

For Python integration:
```python
import subprocess
import tempfile
import os

def extract_dbx(dbx_path):
    """Extract .dbx to .eml files, return list of paths"""
    with tempfile.TemporaryDirectory() as tmpdir:
        subprocess.run(['undbx', '-o', tmpdir, dbx_path], check=True)
        eml_files = [os.path.join(tmpdir, f) for f in os.listdir(tmpdir) if f.endswith('.eml')]
        # Parse EML files with standard library
        return eml_files
```

**eudora2unix (Eudora edge cases):**

For problematic Eudora files:

```bash
git clone https://github.com/jonabbey/eudora2unix
# Python 2/3 compatible scripts
```

Most Eudora .mbx files work with stdlib mailbox.mbox. Use eudora2unix as fallback.

### EMLX Parser (Custom)

Apple Mail's .emlx format structure:
```
[byte count as ASCII digits]\n
[XML plist with metadata]\n
[RFC822 message]
```

Example parser:
```python
import email
from email import policy
import plistlib

def parse_emlx(filepath):
    """Parse Apple Mail .emlx file"""
    with open(filepath, 'rb') as f:
        # Read byte count line
        byte_count_line = f.readline()
        byte_count = int(byte_count_line.strip())
        
        # Read XML plist (optional metadata)
        # Format: until we hit start of RFC822
        # Simple approach: read to first blank line or "From:" header
        
        # Read RFC822 message
        msg = email.message_from_binary_file(f, policy=policy.default)
        
    return msg
```

Note: Many .emlx files may not have plist metadata. Robust parser should handle both cases.

## Project Structure: ntt-es

```
ntt-es/
├── README.md
├── requirements.txt
├── setup.py
├── config/
│   ├── __init__.py
│   └── settings.py          # Environment variables, constants
├── ntt_es/
│   ├── __init__.py
│   ├── db.py                # NTT Postgres connection
│   ├── es_client.py         # Elasticsearch connection, bulk indexing
│   ├── orchestrator.py      # Main ingestion loop
│   ├── progress.py          # Progress tracking in Postgres
│   ├── enrichment.py        # Post-parse enrichment (dates, threads, etc.)
│   ├── handlers/
│   │   ├── __init__.py
│   │   ├── base.py          # Abstract handler interface
│   │   ├── rfc822.py        # .eml, message/rfc822
│   │   ├── emlx.py          # Apple Mail .emlx
│   │   ├── maildir.py       # Maildir format
│   │   ├── mbox.py          # Unix mbox (handles Eudora too)
│   │   ├── outlook_msg.py   # .msg files
│   │   ├── outlook_dbx.py   # .dbx files (via undbx)
│   │   └── tnef.py          # winmail.dat
│   └── models/
│       ├── __init__.py
│       └── email.py         # EmailDocument data class
├── tests/
│   ├── test_handlers.py
│   └── fixtures/            # Sample email files for testing
├── scripts/
│   └── create_indices.py    # ES index creation with mappings
└── docs/
    └── architecture.md
```

## Dependencies

### System Requirements

**Python:** 3.8+

**Elasticsearch:** 8.x recommended (or 7.x)
- Single node for testing
- Cluster for production

**PostgreSQL:** (NTT database)
- Already in place

**System Tools:**
- `undbx`: For .dbx extraction

### Python Dependencies

**requirements.txt:**
```
# Core
elasticsearch>=8.0.0,<9.0.0
psycopg2-binary>=2.9.0

# Email parsing
extract-msg>=0.40.0
tnefparse>=1.4.0

# Utilities
python-dateutil>=2.8.0
chardet>=5.0.0              # Encoding detection for legacy emails
tqdm>=4.65.0                # Progress bars

# Development
pytest>=7.0.0
pytest-cov>=4.0.0
black>=23.0.0
flake8>=6.0.0
```

**Installation:**
```bash
# Create virtual environment
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install Python dependencies
pip install -r requirements.txt

# Install system dependency (undbx)
# On Ubuntu/Debian:
sudo apt-get install build-essential
git clone https://github.com/ZungBang/undbx
cd undbx && make && sudo make install

# Or on macOS with Homebrew:
brew install undbx
```

## Handler Interface

All handlers implement a common interface:

```python
from abc import ABC, abstractmethod
from typing import Optional, List, Dict
from dataclasses import dataclass

@dataclass
class EmailDocument:
    """Normalized email document for ES indexing"""
    blob_hash: str
    paths: List[str]
    from_addr: Optional[str]
    to_addrs: List[str]
    cc_addrs: List[str]
    subject: Optional[str]
    date: Optional[str]  # ISO format
    body_text: Optional[str]
    body_html: Optional[str]
    message_id: Optional[str]
    in_reply_to: Optional[str]
    references: List[str]
    headers: Dict[str, str]
    format: str  # 'eml', 'emlx', 'msg', etc.
    has_attachments: bool
    attachment_names: List[str]

class EmailHandler(ABC):
    """Base class for email format handlers"""
    
    @abstractmethod
    def can_handle(self, blob_hash: str, path: str, mime_type: Optional[str]) -> bool:
        """Determine if this handler can process the given file"""
        pass
    
    @abstractmethod
    def parse(self, file_path: str) -> List[EmailDocument]:
        """
        Parse email file and return list of EmailDocument objects.
        
        Returns list because formats like mbox contain multiple messages.
        Most handlers return single-item list.
        """
        pass
    
    def extract_metadata(self, parsed_msg) -> Dict:
        """
        Extract metadata from parsed message.
        Common implementation provided in base class.
        """
        pass
```

## Elasticsearch Index Configuration

### Index Template

```python
# scripts/create_indices.py

email_mapping = {
    "settings": {
        "number_of_shards": 5,
        "number_of_replicas": 1,
        "analysis": {
            "analyzer": {
                "email_analyzer": {
                    "type": "custom",
                    "tokenizer": "standard",
                    "filter": ["lowercase", "stop", "snowball"]
                }
            }
        }
    },
    "mappings": {
        "properties": {
            "blob_hash": {"type": "keyword"},
            "paths": {"type": "keyword"},
            
            "from_addr": {
                "type": "text",
                "fields": {
                    "keyword": {"type": "keyword"}
                }
            },
            "to_addrs": {
                "type": "text",
                "fields": {
                    "keyword": {"type": "keyword"}
                }
            },
            "cc_addrs": {
                "type": "text",
                "fields": {
                    "keyword": {"type": "keyword"}
                }
            },
            
            "subject": {
                "type": "text",
                "analyzer": "email_analyzer",
                "fields": {
                    "keyword": {"type": "keyword"}
                }
            },
            
            "date": {"type": "date"},
            
            "body_text": {
                "type": "text",
                "analyzer": "email_analyzer"
            },
            "body_html": {
                "type": "text",
                "analyzer": "email_analyzer"
            },
            
            "message_id": {"type": "keyword"},
            "in_reply_to": {"type": "keyword"},
            "references": {"type": "keyword"},
            "thread_id": {"type": "keyword"},
            
            "headers": {"type": "object", "enabled": False},
            
            "format": {"type": "keyword"},
            "has_attachments": {"type": "boolean"},
            "attachment_names": {"type": "keyword"}
        }
    }
}

# Create index template for time-based indices
es.indices.put_index_template(
    name="email-archive-template",
    body={
        "index_patterns": ["email-archive-*"],
        "template": email_mapping
    }
)
```

### Index Strategy

**Time-based indices:**
- Yearly: `email-archive-1990`, `email-archive-1991`, etc.
- Monthly: `email-archive-1998-01`, `email-archive-1998-02`, etc.

**Rationale:**
- Easier to delete old data if needed
- Better query performance for temporal queries
- Manageable index sizes

**Index by date extracted from email, not path inference:**
Use the email's Date header primarily. Fallback to path parsing if Date header is missing/invalid.

## Ingestion Architecture

### Overall Flow

```
┌─────────────────────────────────────────────┐
│         NTT PostgreSQL Database              │
│   (blobs, paths, media tables)               │
└─────────────────┬───────────────────────────┘
                  │
                  ↓ Query for batch of unique blobs
┌─────────────────────────────────────────────┐
│           Orchestrator                       │
│  - Fetch batches (1000-10K blobs)            │
│  - Dispatch to handlers                      │
│  - Track progress                            │
└─────────────────┬───────────────────────────┘
                  │
                  ↓
┌─────────────────────────────────────────────┐
│         Handler Selection                    │
│  - Match blob to handler by path/MIME        │
│  - Load file from ZFS                        │
└─────────────────┬───────────────────────────┘
                  │
                  ↓
┌─────────────────────────────────────────────┐
│         Format-Specific Parsing              │
│  - Extract headers, body, attachments        │
│  - Handle encoding issues                    │
│  - Return EmailDocument(s)                   │
└─────────────────┬───────────────────────────┘
                  │
                  ↓
┌─────────────────────────────────────────────┐
│         Enrichment Pipeline                  │
│  - Normalize dates                           │
│  - Compute thread IDs                        │
│  - Clean headers                             │
│  - Aggregate paths for blob                  │
└─────────────────┬───────────────────────────┘
                  │
                  ↓
┌─────────────────────────────────────────────┐
│         Elasticsearch Bulk Index             │
│  - Batch 1000-5000 docs                      │
│  - Route to appropriate time-based index     │
│  - Retry on transient errors                 │
└─────────────────┬───────────────────────────┘
                  │
                  ↓
┌─────────────────────────────────────────────┐
│         Progress Tracking                    │
│  - Mark blob as indexed/failed in Postgres   │
│  - Log errors                                │
│  - Update metrics                            │
└─────────────────────────────────────────────┘
```

### Orchestrator Pseudocode

```python
# ntt_es/orchestrator.py

def run_ingestion(format_type: str, batch_size: int = 1000):
    """Main ingestion loop"""
    
    # Get handler for format
    handler = get_handler_for_format(format_type)
    
    while True:
        # Fetch batch of unprocessed blobs from NTT
        blobs = fetch_unprocessed_blobs(format_type, batch_size)
        
        if not blobs:
            break
        
        documents = []
        
        for blob_hash, paths in blobs:
            try:
                # Parse email(s) from blob
                file_path = resolve_file_path(paths[0])  # Use first path
                email_docs = handler.parse(file_path)
                
                # Enrich each document
                for doc in email_docs:
                    doc.blob_hash = blob_hash
                    doc.paths = paths
                    enriched = enrich_document(doc)
                    documents.append(enriched)
                
                # Mark as processed
                mark_processed(blob_hash, 'success')
                
            except Exception as e:
                # Log error, mark as failed
                log_error(blob_hash, str(e))
                mark_processed(blob_hash, 'failed', error=str(e))
        
        # Bulk index to ES
        if documents:
            bulk_index_to_es(documents)
        
        print(f"Processed {len(blobs)} blobs, indexed {len(documents)} documents")
```

### Progress Tracking Schema

Add to NTT Postgres database:

```sql
CREATE TABLE email_index_progress (
    blob_hash VARCHAR(64) PRIMARY KEY,
    format VARCHAR(50) NOT NULL,
    status VARCHAR(20) NOT NULL,  -- 'pending', 'success', 'failed'
    error_message TEXT,
    indexed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_email_progress_status ON email_index_progress(status);
CREATE INDEX idx_email_progress_format ON email_index_progress(format);
```

### Error Handling Strategy

**Fail-fast errors (stop processing):**
- ES cluster unreachable
- NTT database unreachable
- Critical configuration error

**Fail-soft errors (log and continue):**
- Corrupt email file
- Unsupported encoding
- Missing/invalid Date header
- Parse exception for specific blob

**Retry errors:**
- ES bulk index timeout (429, 503)
- Temporary network issues

```python
from elasticsearch.exceptions import ConnectionError, TransportError

def bulk_index_with_retry(documents, max_retries=3):
    """Bulk index with exponential backoff retry"""
    for attempt in range(max_retries):
        try:
            helpers.bulk(es, documents)
            return
        except (ConnectionError, TransportError) as e:
            if attempt == max_retries - 1:
                raise
            sleep_time = 2 ** attempt
            time.sleep(sleep_time)
```

## Enrichment Pipeline

### Date Normalization

Priority order for date extraction:

1. **Date header** (parsed with email.utils.parsedate_to_datetime)
2. **Received headers** (use latest/first depending on convention)
3. **Path structure** (`/mail/1998/03/message.eml` → infer 1998-03)
4. **File mtime** from NTT metadata
5. **null** (mark as undated)

```python
from email.utils import parsedate_to_datetime
from dateutil import parser as dateutil_parser

def extract_date(msg, path, file_mtime):
    """Extract date with fallback chain"""
    
    # Try Date header
    date_header = msg.get('Date')
    if date_header:
        try:
            return parsedate_to_datetime(date_header).isoformat()
        except:
            pass
    
    # Try Received headers
    received = msg.get_all('Received', [])
    if received:
        # Parse timestamp from first Received header
        # Format: "from ... by ... ; <timestamp>"
        try:
            timestamp = received[0].split(';')[-1].strip()
            return parsedate_to_datetime(timestamp).isoformat()
        except:
            pass
    
    # Parse from path
    import re
    date_match = re.search(r'/(\d{4})/(\d{2})/', path)
    if date_match:
        year, month = date_match.groups()
        return f"{year}-{month}-01T00:00:00Z"
    
    # Use file mtime
    if file_mtime:
        return datetime.fromtimestamp(file_mtime).isoformat()
    
    return None
```

### Thread ID Computation

Build conversation threads from Message-ID, In-Reply-To, References headers:

```python
def compute_thread_id(message_id, in_reply_to, references):
    """
    Compute thread ID for conversation grouping.
    
    Use the first (oldest) Message-ID in the thread chain.
    """
    if references:
        # References header lists entire thread chain
        # Format: "<id1> <id2> <id3>"
        thread_root = references.split()[0].strip('<>')
        return thread_root
    
    if in_reply_to:
        return in_reply_to.strip[27;1:3u('<>')
    
    if message_id:
        return message_id.strip('<>')
    
    return None
```

### Encoding Handling

1990s-2000s emails have diverse character encodings:

```python
import chardet

def decode_body(raw_bytes, declared_encoding=None):
    """Decode email body with fallback detection"""
    
    # Try declared encoding first
    if declared_encoding:
        try:
            return raw_bytes.decode(declared_encoding)
        except (UnicodeDecodeError, LookupError):
            pass
    
    # Auto-detect encoding
    detected = chardet.detect(raw_bytes)
    if detected['confidence'] > 0.7:
        try:
            return raw_bytes.decode(detected['encoding'])
        except:
            pass
    
    # Fallback: latin-1 (never fails)
    return raw_bytes.decode('latin-1', errors='replace')
```

### HTML to Text Conversion

If email only has HTML body, extract text for body_text field:

```python
from html import unescape
import re

def html_to_text(html_content):
    """Simple HTML to text conversion"""
    # Remove scripts and styles
    text = re.sub(r'<script[^>]*>.*?</script>', '', html_content, flags=re.DOTALL)
    text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL)
    
    # Remove tags
    text = re.sub(r'<[^>]+>', '', text)
    
    # Unescape HTML entities
    text = unescape(text)
    
    # Clean up whitespace
    text = re.sub(r'\s+', ' ', text)
    
    return text.strip()
```

## Special Cases

### Mbox Multi-Message Handling

One mbox file blob → multiple ES documents:

```python
def parse_mbox(filepath, blob_hash):
    """Parse mbox, return list of EmailDocuments"""
    mbox = mailbox.mbox(filepath)
    documents = []
    
    for idx, msg in enumerate(mbox):
        doc = EmailDocument(
            blob_hash=blob_hash,
            # ... extract fields from msg
        )
        # Generate unique document ID
        doc.es_id = f"{blob_hash}-{idx}"
        documents.append(doc)
    
    return documents
```

### Path Aggregation

Multiple paths for same blob_hash:

```python
# Query NTT for all paths with same blob_hash
SELECT p.path
FROM paths p
JOIN blobs b ON p.blob_id = b.id
WHERE b.hash = %s

# Store as array in ES document
{
  "blob_hash": "abc123...",
  "paths": [
    "/archive/mail/1998/inbox/msg1.eml",
    "/backup/old-mail/1998/msg1.eml",
    "/recovered/disk3/msg1.eml"
  ]
}
```

### Attachment Handling

**Strategy 1: Metadata only (recommended for initial implementation)**
- Store attachment names and count
- Don't extract/index attachment content

**Strategy 2: Full extraction (future enhancement)**
- Extract attachment content with Apache Tika
- Index as separate ES documents with parent-child relationship

```python
def extract_attachment_metadata(msg):
    """Get attachment names without extracting content"""
    attachments = []
    
    for part in msg.iter_attachments():
        filename = part.get_filename()
        if filename:
            attachments.append(filename)
    
    return attachments
```

## Testing Strategy

### Unit Tests

Test each handler with sample files:

```python
# tests/test_handlers.py

def test_rfc822_handler():
    handler = RFC822Handler()
    docs = handler.parse('tests/fixtures/sample.eml')
    
    assert len(docs) == 1
    assert docs[0].from_addr == 'sender@example.com'
    assert docs[0].subject == 'Test Message'

def test_mbox_handler_multiple_messages():
    handler = MboxHandler()
    docs = handler.parse('tests/fixtures/sample.mbox')
    
    assert len(docs) > 1  # mbox contains multiple messages
```

### Integration Tests

Test end-to-end with real ES cluster:

```python
def test_full_ingestion_pipeline():
    # Set up test ES index
    # Insert test blobs in NTT database
    # Run orchestrator
    # Verify ES contains expected documents
    # Clean up
```

### Test Fixtures

Collect representative samples:
- `sample.eml` (clean RFC822)
- `sample-legacy-encoding.eml` (ISO-8859-1)
- `sample.emlx` (Apple Mail)
- `sample.mbox` (multiple messages)
- `sample.msg` (Outlook)
- `sample.dbx` (Outlook Express)
- `winmail.dat` (TNEF)

## Performance Targets

**Processing throughput:**
- Target: 100-1000 blobs/second depending on format complexity
- RFC822/EML: 500-1000/sec
- EMLX: 300-500/sec
- MSG: 100-200/sec (external library overhead)

**Total ingestion time:**
- 1.2M blobs at 500/sec: ~40 minutes
- More realistic with error handling, enrichment: 2-4 hours

**ES bulk indexing:**
- Batch size: 1000-5000 documents
- Bulk requests: 100-500/sec depending on cluster

**Bottlenecks:**
1. File I/O from ZFS
2. Parser performance (especially Outlook formats)
3. ES indexing throughput
4. Encoding detection for legacy files

**Optimization strategies:**
- Parallel processing (multiple workers)
- NVMe storage for temporary working set
- Pre-filter obviously broken files
- Cache parsed results for frequently-accessed paths

## Monitoring and Observability

### Metrics to Track

```python
from dataclasses import dataclass

@dataclass
class IngestionMetrics:
    total_blobs_processed: int
    successful_parses: int
    failed_parses: int
    es_documents_indexed: int
    encoding_errors: int
    missing_date_headers: int
    processing_time_seconds: float
    
    # Per-format breakdown
    format_counts: Dict[str, int]
    format_errors: Dict[str, int]
```

### Logging

```python
import logging
import json

# Structured logging for parsing errors
logger.error(json.dumps({
    'event': 'parse_error',
    'blob_hash': blob_hash,
    'format': format_type,
    'path': file_path,
    'error': str(e),
    'timestamp': datetime.utcnow().isoformat()
}))
```

## Deployment

### Development Setup

```bash
# Start ES locally
docker run -d -p 9200:9200 -e "discovery.type=single-node" \
  elasticsearch:8.11.0

# Set up project
git clone <repo>
cd ntt-es
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Configure environment
export NTT_DB_URL="postgresql://localhost/copyjob"
export ES_URL="http://localhost:9200"
export NTT_DST_ROOT="/data/cold/dst"

# Create ES indices
python scripts/create_indices.py

# Run ingestion (start with small batch)
python -m ntt_es.orchestrator --format eml --batch-size 100 --limit 1000
```

### Production Considerations

**ES Cluster:**
- 3+ nodes for redundancy
- Sufficient disk: ~12TB for email (1.5-2x raw data)
- 32-64GB RAM per node
- SSDs strongly recommended

**Processing:**
- Dedicated ingestion machine(s)
- Fast access to ZFS storage
- Multiple parallel workers
- Monitoring/alerting

**Backup:**
- ES snapshots to S3/NFS
- NTT progress table backed up
- Can re-run ingestion if needed (idempotent)

## Next Steps After Email

Once email ingestion is working:

1. **Code files** - Git repositories, source code
2. **Documents** - PDFs, Word docs, spreadsheets (via Apache Tika)
3. **Photos** - Metadata extraction, facial recognition (separate pipeline)
4. **Structured data** - CSV, databases (different approach)

Each requires different handling but can reuse:
- NTT database integration
- ES client infrastructure
- Progress tracking system
- Error handling patterns

## References

**Email Standards:**
- RFC 5322: Internet Message Format
- RFC 2045-2049: MIME specification
- RFC 2046: Media Types

**Elasticsearch:**
- [Official Documentation](https://www.elastic.co/guide/en/elasticsearch/reference/current/index.html)
- [Python Client](https://elasticsearch-py.readthedocs.io/)

**Parser Libraries:**
- [extract-msg](https://github.com/TeamMsgExtractor/msg-extractor)
- [tnefparse](https://github.com/koodaamo/tnefparse)
- [eudora2unix](https://github.com/jonabbey/eudora2unix)
- [undbx](https://github.com/ZungBang/undbx)

**NTT Project:**
- [GitHub Repository](https://github.com/vm-wylbur/ntt)
