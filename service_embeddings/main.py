"""
Service to generate embeddings for FreshService tickets and store them in BigQuery.
This service reads tickets and notes from BigQuery, generates embeddings using Gemini,
and stores them for vector similarity search.
"""

import os
import logging
import time
from datetime import datetime
from typing import List, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from google.cloud import bigquery
from google.cloud import storage
import google.generativeai as genai
from utils.gcloud_helpers import retrieve_secret_manager_secret_value

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
EMBED_MODEL = "models/gemini-embedding-001"
BATCH_SIZE = 100  # BigQuery insert batch size
PARALLEL_WORKERS = 5  # Number of parallel embedding API calls (reduced for rate limits)
RATE_LIMIT_DELAY = 0.5  # Delay between batches
MAX_RETRIES = 5  # Maximum retries for rate limit errors
RETRY_BASE_DELAY = 2  # Base delay for exponential backoff

CONFLUENCE_DATASET_ID = "confluence_data"
CONFLUENCE_EXPORTS_TABLE = "page_exports"
CONFLUENCE_EMBEDDINGS_TABLE = "page_embeddings"

MAX_CONFLUENCE_TEXT_CHARS = 20000  # Keep embedding payload bounded


def configure_gemini(project_id: str):
    """Configure Gemini API with credentials from Secret Manager."""
    logger.info("Configuring Gemini API")
    api_key = retrieve_secret_manager_secret_value(project_id, "GEMINI_API_KEY")
    genai.configure(api_key=api_key)


def combine_ticket_text(row: Dict[str, Any]) -> str:
    """
    Combine ticket fields into a single text for embedding.
    Solution field is weighted 3x higher by repeating it.
    
    Args:
        row: Dictionary with ticket data
        
    Returns:
        Combined text string
    """
    parts = []
    
    if row.get('subject'):
        parts.append(f"Subject: {row['subject']}")
    
    if row.get('description'):
        parts.append(f"Description: {row['description']}")
    
    if row.get('all_notes'):
        parts.append(f"Notes: {row['all_notes']}")
    
    # Weight solution 3x higher by repeating it
    if row.get('solution'):
        solution_text = f"Solution: {row['solution']}"
        parts.append(solution_text)
        parts.append(solution_text)  # Repeat 2x
        parts.append(solution_text)  # Repeat 3x
    
    return " | ".join(parts)


def generate_embedding(text: str) -> List[float]:
    """
    Generate embedding for text using Gemini API with retry logic.
    
    Args:
        text: Text to embed
        
    Returns:
        List of embedding values
    """
    for attempt in range(MAX_RETRIES):
        try:
            result = genai.embed_content(
                model=EMBED_MODEL,
                content=text,
            )
            return result['embedding']
        except Exception as e:
            error_str = str(e)
            
            # Handle rate limit errors with exponential backoff
            if '429' in error_str or 'quota' in error_str.lower() or 'rate limit' in error_str.lower():
                if attempt < MAX_RETRIES - 1:
                    delay = RETRY_BASE_DELAY * (2 ** attempt)  # Exponential backoff
                    logger.warning(f"Rate limit hit, retrying in {delay}s (attempt {attempt + 1}/{MAX_RETRIES})")
                    time.sleep(delay)
                    continue
                else:
                    logger.error(f"Max retries reached for rate limit: {e}")
                    raise
            else:
                # Non-rate-limit error, don't retry
                logger.error(f"Error generating embedding: {e}")
                raise
    
    raise Exception("Failed to generate embedding after all retries")


def fetch_tickets_to_embed(client: bigquery.Client, project_id: str, dataset_id: str, full_sync: bool = False) -> List[Dict[str, Any]]:
    """
    Fetch tickets that need embeddings generated.
    
    Args:
        client: BigQuery client
        project_id: GCP project ID
        dataset_id: BigQuery dataset ID
        full_sync: If True, regenerate embeddings for all tickets
        
    Returns:
        List of ticket dictionaries
    """
    logger.info(f"Fetching tickets to embed (full_sync={full_sync})")
    
    # Join tickets with notes
    # Note: Column names from freshservice_data table
    # ID column has format like "INC-15268", need to extract numeric part
    if full_sync:
        query = f"""
        SELECT 
            CAST(REGEXP_EXTRACT(t.id, r'\\d+') AS INT64) as ticket_id,
            COALESCE(t.subject, '') as subject,
            COALESCE(t.description, '') as description,
            COALESCE(t.status, '') as status,
            COALESCE(t.priority, '') as priority,
            COALESCE(t.resolution_notes, '') as solution,
            PARSE_TIMESTAMP('%Y-%m-%d %H:%M:%S', t.created_date) as created_at,
            PARSE_TIMESTAMP('%Y-%m-%d %H:%M:%S', t.last_updated_date) as updated_at,
            n.all_notes
        FROM `{project_id}.{dataset_id}.freshservice_data` t
        LEFT JOIN `{project_id}.{dataset_id}.freshservice_ticket_notes` n
            ON CAST(REGEXP_EXTRACT(t.id, r'\\d+') AS INT64) = n.ticket_id
        WHERE LOWER(COALESCE(t.status, '')) IN ('closed', 'resolved')
        """
    else:
        # Only fetch tickets that don't have embeddings
        query = f"""
        SELECT 
            CAST(REGEXP_EXTRACT(t.id, r'\\d+') AS INT64) as ticket_id,
            COALESCE(t.subject, '') as subject,
            COALESCE(t.description, '') as description,
            COALESCE(t.status, '') as status,
            COALESCE(t.priority, '') as priority,
            COALESCE(t.resolution_notes, '') as solution,
            PARSE_TIMESTAMP('%Y-%m-%d %H:%M:%S', t.created_date) as created_at,
            PARSE_TIMESTAMP('%Y-%m-%d %H:%M:%S', t.last_updated_date) as updated_at,
            n.all_notes
        FROM `{project_id}.{dataset_id}.freshservice_data` t
        LEFT JOIN `{project_id}.{dataset_id}.freshservice_ticket_notes` n
            ON CAST(REGEXP_EXTRACT(t.id, r'\\d+') AS INT64) = n.ticket_id
        LEFT JOIN `{project_id}.{dataset_id}.ticket_embeddings` e
            ON CAST(REGEXP_EXTRACT(t.id, r'\\d+') AS INT64) = e.ticket_id
        WHERE 
            LOWER(COALESCE(t.status, '')) IN ('closed', 'resolved')
            AND e.ticket_id IS NULL
        """
    
    query_job = client.query(query)
    results = query_job.result()
    
    tickets = []
    for row in results:
        tickets.append({
            'ticket_id': row.ticket_id,
            'subject': row.subject,
            'description': row.description,
            'all_notes': row.all_notes,
            'solution': row.solution,
            'status': row.status,
            'priority': row.priority,
            'created_at': row.created_at,
            'updated_at': row.updated_at,
        })
    
    logger.info(f"Found {len(tickets)} tickets to process")
    return tickets


def generate_single_embedding(ticket: Dict[str, Any]) -> Dict[str, Any]:
    """
    Generate embedding for a single ticket.
    
    Args:
        ticket: Ticket dictionary
        
    Returns:
        Ticket dictionary with embedding added, or None if failed
    """
    try:
        # Combine ticket text
        combined_text = combine_ticket_text(ticket)
        
        if not combined_text.strip():
            logger.warning(f"Ticket {ticket['ticket_id']} has no text, skipping")
            return None
        
        # Generate embedding
        embedding = generate_embedding(combined_text)
        
        # Add embedding and combined text to ticket
        ticket['combined_text'] = combined_text
        ticket['embedding'] = embedding
        ticket['embedding_generated_at'] = datetime.utcnow().isoformat()
        
        return ticket
        
    except Exception as e:
        logger.error(f"Error generating embedding for ticket {ticket['ticket_id']}: {e}")
        return None


def batch_insert_embeddings(client: bigquery.Client, project_id: str, dataset_id: str, rows: List[Dict[str, Any]]) -> int:
    """
    Insert a batch of embeddings into BigQuery.
    Uses streaming insert which automatically handles duplicates by ticket_id.
    
    Args:
        client: BigQuery client
        project_id: GCP project ID
        dataset_id: BigQuery dataset ID
        rows: List of rows to insert
        
    Returns:
        Number of successfully inserted rows
    """
    if not rows:
        return 0
    
    table_id = f"{project_id}.{dataset_id}.ticket_embeddings"
    
    try:
        errors = client.insert_rows_json(table_id, rows)
        
        if errors:
            # Log errors but don't fail - some might be duplicates
            duplicate_errors = [e for e in errors if 'already exists' in str(e).lower() or 'duplicate' in str(e).lower()]
            real_errors = [e for e in errors if e not in duplicate_errors]
            
            if duplicate_errors:
                logger.info(f"Skipped {len(duplicate_errors)} duplicate tickets")
            
            if real_errors:
                logger.error(f"Real errors inserting batch: {real_errors[:3]}")  # Show first 3
            
            return len(rows) - len(real_errors)
        
        return len(rows)
        
    except Exception as e:
        logger.error(f"Error batch inserting: {e}")
        return 0


def _parse_gs_uri(gs_uri: str) -> tuple[str, str]:
    """Parse a gs://bucket/blob URI."""
    if not gs_uri or not gs_uri.startswith("gs://"):
        raise ValueError(f"Invalid GCS URI: {gs_uri}")

    no_scheme = gs_uri[len("gs://"):]
    parts = no_scheme.split("/", 1)
    bucket_name = parts[0]
    blob_name = parts[1] if len(parts) > 1 else ""
    if not bucket_name or not blob_name:
        raise ValueError(f"Invalid GCS URI: {gs_uri}")
    return bucket_name, blob_name


def fetch_confluence_pages_to_embed(
    client: bigquery.Client,
    project_id: str,
    full_sync: bool = False,
) -> List[Dict[str, Any]]:
    """Fetch exported Confluence pages that need embeddings."""
    logger.info(f"Fetching Confluence pages to embed (full_sync={full_sync})")

    exports_ref = f"`{project_id}.{CONFLUENCE_DATASET_ID}.{CONFLUENCE_EXPORTS_TABLE}`"
    embeddings_ref = f"`{project_id}.{CONFLUENCE_DATASET_ID}.{CONFLUENCE_EMBEDDINGS_TABLE}`"

    # Backwards compatible: older page_exports schema may not include body_text/page_url
    exports_table_id = f"{project_id}.{CONFLUENCE_DATASET_ID}.{CONFLUENCE_EXPORTS_TABLE}"
    exports_table = client.get_table(exports_table_id)
    exports_columns = {f.name for f in exports_table.schema}
    has_body_text = "body_text" in exports_columns
    has_page_url = "page_url" in exports_columns

    optional_select = ""
    if has_page_url:
        optional_select += ", page_url"
    if has_body_text:
        optional_select += ", body_text"

    optional_select_p = optional_select.replace("page_url", "p.page_url").replace("body_text", "p.body_text")

    if full_sync:
        query = f"""
        SELECT
          page_id,
          space_key,
          title,
          version,
          gcs_uri,
          export_timestamp
                    {optional_select}
        FROM {exports_ref}
        """
    else:
        # Only embed (page_id, version) pairs that do not yet exist in embeddings table
        query = f"""
        SELECT
          p.page_id,
          p.space_key,
          p.title,
          p.version,
          p.gcs_uri,
          p.export_timestamp
                    {optional_select_p}
        FROM {exports_ref} p
        LEFT JOIN {embeddings_ref} e
          ON p.page_id = e.page_id AND p.version = e.version
        WHERE e.page_id IS NULL
        """

    results = client.query(query).result()

    pages: List[Dict[str, Any]] = []
    for row in results:
        page: Dict[str, Any] = {
            "page_id": row.page_id,
            "space_key": row.space_key,
            "title": row.title,
            "version": row.version,
            "gcs_uri": row.gcs_uri,
            "export_timestamp": row.export_timestamp.isoformat() if getattr(row, "export_timestamp", None) else None,
        }

        if has_page_url:
            page["page_url"] = getattr(row, "page_url", None)
        if has_body_text:
            page["body_text"] = getattr(row, "body_text", None)

        pages.append(page)

    logger.info(f"Found {len(pages)} Confluence pages to process")
    return pages


def _download_gcs_text(project_id: str, gs_uri: str) -> str:
    bucket_name, blob_name = _parse_gs_uri(gs_uri)
    storage_client = storage.Client(project=project_id)
    blob = storage_client.bucket(bucket_name).blob(blob_name)
    return blob.download_as_text(encoding="utf-8")


def generate_single_confluence_embedding(project_id: str, page: Dict[str, Any]) -> Dict[str, Any] | None:
    """Embed Confluence page text (prefer BigQuery body_text; fallback to GCS markdown)."""
    try:
        body_text = (page.get("body_text") or "").strip()
        if not body_text:
            # Backwards compat: older exports only had GCS markdown
            body_text = _download_gcs_text(project_id, page["gcs_uri"]).strip()

        url_line = f"URL: {page.get('page_url','')}\n" if page.get("page_url") else ""
        combined_text = f"Title: {page.get('title','')}\nSpace: {page.get('space_key','')}\n{url_line}\n{body_text}".strip()
        if len(combined_text) > MAX_CONFLUENCE_TEXT_CHARS:
            combined_text = combined_text[:MAX_CONFLUENCE_TEXT_CHARS]

        if not combined_text:
            logger.warning(f"Confluence page {page.get('page_id')} has empty content, skipping")
            return None

        embedding = generate_embedding(combined_text)

        return {
            "page_id": page["page_id"],
            "space_key": page["space_key"],
            "title": page["title"],
            "version": page["version"],
            "page_url": page.get("page_url"),
            "gcs_uri": page["gcs_uri"],
            "export_timestamp": page.get("export_timestamp"),
            "combined_text": combined_text,
            "embedding": embedding,
            "embedding_generated_at": datetime.utcnow().isoformat(),
        }
    except Exception as e:
        logger.error(f"Error generating embedding for Confluence page {page.get('page_id')}: {e}")
        return None


def batch_insert_confluence_embeddings(
    client: bigquery.Client,
    project_id: str,
    rows: List[Dict[str, Any]],
) -> int:
    if not rows:
        return 0

    table_id = f"{project_id}.{CONFLUENCE_DATASET_ID}.{CONFLUENCE_EMBEDDINGS_TABLE}"
    row_ids = [f"{r['page_id']}:{r['version']}" for r in rows]

    try:
        errors = client.insert_rows_json(
            table_id,
            rows,
            row_ids=row_ids,
            ignore_unknown_values=True,
        )
        if errors:
            logger.error(f"Errors inserting Confluence embeddings batch: {errors[:3]}")
            return 0
        return len(rows)
    except Exception as e:
        logger.error(f"Error inserting Confluence embeddings batch: {e}")
        return 0


def process_and_store_confluence_embeddings(
    client: bigquery.Client,
    project_id: str,
    pages: List[Dict[str, Any]],
):
    total_pages = len(pages)
    processed = 0
    errors = 0
    batch: List[Dict[str, Any]] = []

    logger.info(f"Processing {total_pages} Confluence pages with {PARALLEL_WORKERS} parallel workers")
    start_time = time.time()

    with ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as executor:
        future_to_page = {executor.submit(generate_single_confluence_embedding, project_id, page): page for page in pages}

        for future in as_completed(future_to_page):
            result = future.result()

            if result:
                batch.append(result)
                processed += 1

                if len(batch) >= BATCH_SIZE:
                    inserted = batch_insert_confluence_embeddings(client, project_id, batch)
                    elapsed = time.time() - start_time
                    rate = processed / elapsed if elapsed > 0 else 0
                    logger.info(f"Progress: {processed}/{total_pages} processed ({rate:.1f}/sec), {inserted} inserted in batch")
                    batch = []
                    time.sleep(RATE_LIMIT_DELAY)
            else:
                errors += 1

    if batch:
        inserted = batch_insert_confluence_embeddings(client, project_id, batch)
        logger.info(f"Final batch: {inserted} rows inserted")

    elapsed = time.time() - start_time
    logger.info(f"Completed: {processed} embeddings generated, {errors} errors in {elapsed/60:.1f} minutes")


def process_and_store_embeddings(client: bigquery.Client, project_id: str, dataset_id: str, tickets: List[Dict[str, Any]]):
    """
    Generate embeddings for tickets in parallel and store in BigQuery in batches.
    
    Args:
        client: BigQuery client
        project_id: GCP project ID
        dataset_id: BigQuery dataset ID
        tickets: List of ticket dictionaries
    """
    total_tickets = len(tickets)
    processed = 0
    errors = 0
    batch = []
    
    logger.info(f"Processing {total_tickets} tickets with {PARALLEL_WORKERS} parallel workers")
    logger.info(f"Batch size: {BATCH_SIZE}, Rate limit delay: {RATE_LIMIT_DELAY}s")
    
    start_time = time.time()
    
    # Process tickets in parallel
    with ThreadPoolExecutor(max_workers=PARALLEL_WORKERS) as executor:
        # Submit all tickets for processing
        future_to_ticket = {executor.submit(generate_single_embedding, ticket): ticket for ticket in tickets}
        
        for future in as_completed(future_to_ticket):
            result = future.result()
            
            if result:
                # Prepare row for BigQuery
                row = {
                    'ticket_id': result['ticket_id'],
                    'subject': result.get('subject'),
                    'description': result.get('description'),
                    'all_notes': result.get('all_notes'),
                    'combined_text': result['combined_text'],
                    'embedding': result['embedding'],
                    'status': result.get('status'),
                    'priority': result.get('priority'),
                    'created_at': result.get('created_at').isoformat() if result.get('created_at') else None,
                    'updated_at': result.get('updated_at').isoformat() if result.get('updated_at') else None,
                    'embedding_generated_at': result['embedding_generated_at']
                }
                
                batch.append(row)
                processed += 1
                
                # Insert batch when it reaches BATCH_SIZE
                if len(batch) >= BATCH_SIZE:
                    inserted = batch_insert_embeddings(client, project_id, dataset_id, batch)
                    elapsed = time.time() - start_time
                    rate = processed / elapsed if elapsed > 0 else 0
                    logger.info(f"Progress: {processed}/{total_tickets} processed ({rate:.1f}/sec), {inserted} inserted in batch")
                    batch = []
                    time.sleep(RATE_LIMIT_DELAY)  # Small delay between batches
            else:
                errors += 1
            
            # Progress logging every 100 tickets
            if processed % 100 == 0:
                elapsed = time.time() - start_time
                rate = processed / elapsed if elapsed > 0 else 0
                remaining = total_tickets - processed
                eta = remaining / rate if rate > 0 else 0
                logger.info(f"Progress: {processed}/{total_tickets} tickets ({errors} errors) - {rate:.1f}/sec - ETA: {eta/60:.1f} min")
    
    # Insert remaining rows
    if batch:
        inserted = batch_insert_embeddings(client, project_id, dataset_id, batch)
        logger.info(f"Final batch: {inserted} rows inserted")
    
    elapsed = time.time() - start_time
    logger.info(f"Completed: {processed} embeddings generated, {errors} errors in {elapsed/60:.1f} minutes")


def main():
    """Main function to generate and store embeddings."""
    logger.info("Starting embedding generation service")
    
    # Get configuration from environment
    project_id = os.environ["GCP_PROJECT_ID"]
    embed_source = os.environ.get("EMBED_SOURCE", "freshservice").lower().strip()
    full_sync = os.environ.get("FULL_SYNC", "false").lower() == "true"

    logger.info(f"Project: {project_id}, Embed Source: {embed_source}, Full Sync: {full_sync}")
    
    # Configure Gemini
    configure_gemini(project_id)
    
    # Initialize BigQuery client
    client = bigquery.Client(project=project_id)

    if embed_source == "confluence":
        pages = fetch_confluence_pages_to_embed(client, project_id, full_sync)

        if not pages:
            logger.info("No Confluence pages to process")
            return

        process_and_store_confluence_embeddings(client, project_id, pages)
    else:
        dataset_id = "freshservice_analytics"

        # Fetch tickets
        tickets = fetch_tickets_to_embed(client, project_id, dataset_id, full_sync)

        if not tickets:
            logger.info("No tickets to process")
            return

        # Process and store embeddings
        process_and_store_embeddings(client, project_id, dataset_id, tickets)
    
    logger.info("Embedding generation complete")


if __name__ == "__main__":
    main()
