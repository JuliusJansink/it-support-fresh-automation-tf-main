import pandas as pd
import requests
import time
import os
import logging
from datetime import datetime as dt
import datetime
import urllib3
from google.cloud import bigquery
from utils.gcloud_helpers import retrieve_secret_manager_secret_value

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

VERIFY_SSL = False
MAX_RETRIES = 5
SLEEP_BETWEEN_REQUESTS = 0.3  # seconds
CHUNK_SIZE = 1000  # Upload to BigQuery every 1000 tickets


def get_tickets(api_key, domain, days_back=2):
    """Generator that yields tickets updated in the last N days, or all tickets if days_back is None"""
    page = 1
    
    # Build URL with optional date filter
    if days_back is not None:
        # Calculate date for filtering
        from_date = (dt.now(datetime.timezone.utc) - datetime.timedelta(days=days_back)).strftime('%Y-%m-%dT%H:%M:%SZ')
        base_url = f"https://{domain}/api/v2/tickets?per_page=100&updated_since={from_date}"
        logging.info(f"Fetching tickets updated since {from_date}")
    else:
        base_url = f"https://{domain}/api/v2/tickets?per_page=100"
        logging.info("Fetching ALL tickets (full sync mode)")
    
    while True:
        # Filter by updated_at to get only recent tickets
        url = f"{base_url}&page={page}"
        r = requests.get(url, auth=(api_key, "X"), verify=VERIFY_SSL)
        if r.status_code != 200:
            logging.error(f"Error fetching tickets page {page}: {r.status_code}")
            break
        data = r.json().get("tickets", [])
        if not data:
            break
        for ticket in data:
            yield ticket
        page += 1
        time.sleep(SLEEP_BETWEEN_REQUESTS)


def get_notes(ticket_id, api_key, domain, retries=MAX_RETRIES):
    """Return list of note bodies for a given ticket, with retry on 429 and pagination support"""
    all_notes = []
    page = 1
    
    while True:
        delay = 1
        success = False
        
        for attempt in range(retries):
            try:
                r = requests.get(
                    f"https://{domain}/api/v2/tickets/{ticket_id}/conversations?per_page=100&page={page}",
                    auth=(api_key, "X"),
                    verify=VERIFY_SSL
                )
                if r.status_code == 200:
                    response_data = r.json()
                    conversations = response_data.get("conversations", [])
                    
                    # Debug: Log first response to see structure
                    if page == 1 and conversations:
                        logging.info(f"Ticket {ticket_id} - Sample conversation keys: {list(conversations[0].keys())}")
                    
                    if not conversations:
                        # No more conversations, exit pagination loop
                        return all_notes
                    
                    # Add all conversations from this page
                    # Try body_text first, fall back to body (HTML) if not available
                    notes_from_page = []
                    for n in conversations:
                        note_text = n.get("body_text") or n.get("body", "")
                        if note_text:
                            # Clean up the text
                            clean_text = note_text.replace("\n", " ").strip()
                            notes_from_page.append(clean_text)
                    
                    all_notes.extend(notes_from_page)
                    logging.info(f"Ticket {ticket_id} page {page}: fetched {len(notes_from_page)} conversations (total so far: {len(all_notes)})")
                    success = True
                    break
                elif r.status_code == 429:
                    time.sleep(delay)
                    delay *= 2
                elif r.status_code == 404:
                    # Ticket not found or no conversations endpoint access
                    logging.warning(f"Ticket {ticket_id}: 404 response, skipping")
                    return all_notes
                else:
                    logging.error(f"Error fetching notes for ticket {ticket_id} page {page}: {r.status_code} - {r.text[:200]}")
                    return all_notes
            except Exception as e:
                logging.error(f"Exception fetching notes for ticket {ticket_id} page {page}: {e}")
                return all_notes
        
        if not success:
            # Max retries exceeded
            return all_notes
        
        # Move to next page
        page += 1
        time.sleep(SLEEP_BETWEEN_REQUESTS)
    
    return all_notes


def upload_chunk_to_bigquery(chunk_data, project_id, dataset_id, table_id, chunk_number, is_first_chunk=False):
    """Upload a chunk of data to BigQuery using MERGE to avoid duplicates"""
    if not chunk_data:
        return
    
    df = pd.DataFrame(chunk_data)
    
    # Deduplicate by ticket_id - keep the last occurrence (most recent data)
    df = df.drop_duplicates(subset=['ticket_id'], keep='last')
    
    if len(df) == 0:
        logging.info(f"Chunk {chunk_number} is empty after deduplication, skipping")
        return
    
    logging.info(f"Uploading chunk {chunk_number} with {len(df)} unique tickets to BigQuery (deduplicated from {len(chunk_data)})")
    
    # Explicitly define schema to ensure only ticket_id and all_notes columns
    schema = [
        bigquery.SchemaField("ticket_id", "INTEGER", mode="REQUIRED"),
        bigquery.SchemaField("all_notes", "STRING", mode="NULLABLE"),
    ]
    
    client = bigquery.Client(project=project_id)
    table_ref = f"{project_id}.{dataset_id}.{table_id}"
    temp_table_ref = f"{table_ref}_temp_{chunk_number}"
    
    # First, load data to a temporary table
    job_config = bigquery.LoadJobConfig(
        schema=schema,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )
    
    job = client.load_table_from_dataframe(
        df, temp_table_ref, job_config=job_config
    )
    job.result()  # Wait for job to complete
    
    # Use MERGE to insert or update records based on ticket_id
    merge_query = f"""
    MERGE `{table_ref}` T
    USING `{temp_table_ref}` S
    ON T.ticket_id = S.ticket_id
    WHEN MATCHED THEN
      UPDATE SET all_notes = S.all_notes
    WHEN NOT MATCHED THEN
      INSERT (ticket_id, all_notes) VALUES (S.ticket_id, S.all_notes)
    """
    
    client.query(merge_query).result()
    
    # Clean up temporary table
    client.delete_table(temp_table_ref, not_found_ok=True)
    
    logging.info(f"Successfully uploaded and merged chunk {chunk_number}")


def get_existing_tickets_with_notes(project_id, dataset_id, table_id):
    """
    Get set of ticket IDs that already have notes stored in BigQuery.
    Returns a set of ticket_ids that have non-empty notes.
    """
    try:
        client = bigquery.Client(project=project_id)
        query = f"""
        SELECT ticket_id
        FROM `{project_id}.{dataset_id}.{table_id}`
        WHERE all_notes IS NOT NULL AND LENGTH(all_notes) > 0
        """
        
        query_job = client.query(query)
        results = query_job.result()
        
        existing_tickets = {row.ticket_id for row in results}
        logging.info(f"Found {len(existing_tickets)} tickets with existing notes in BigQuery")
        return existing_tickets
    except Exception as e:
        logging.warning(f"Could not fetch existing tickets (table may not exist yet): {e}")
        return set()


def fetch_and_store_tickets():
    logging.info("retrieving environment variables")
    GCP_PROJECT_ID = os.environ["GCP_PROJECT_ID"]
    FULL_SYNC = os.environ.get("FULL_SYNC", "false").lower() == "true"
    
    logging.info("retrieving FreshService credentials")
    api_key = retrieve_secret_manager_secret_value(GCP_PROJECT_ID, "freshservice-api-key")
    domain = "kramp.freshservice.com"
    
    dataset_id = "freshservice_analytics"
    table_id = "freshservice_ticket_notes"
    
    # Determine sync mode
    days_back = None if FULL_SYNC else 2
    sync_mode = "FULL SYNC (all tickets)" if FULL_SYNC else "INCREMENTAL (last 2 days)"
    logging.info(f"Starting {sync_mode}")
    
    # For FULL_SYNC, get existing tickets to skip unchanged ones
    existing_tickets_with_notes = set()
    if FULL_SYNC:
        existing_tickets_with_notes = get_existing_tickets_with_notes(GCP_PROJECT_ID, dataset_id, table_id)
        logging.info(f"Will skip fetching notes for {len(existing_tickets_with_notes)} tickets that have notes and weren't updated in last 7 days")
    
    logging.info("fetching tickets from FreshService API")
    
    chunk_data = []
    chunk_number = 1
    total_processed = 0
    skipped_count = 0
    now = dt.now(datetime.timezone.utc)
    seven_days_ago = now - datetime.timedelta(days=7)
    
    for ticket in get_tickets(api_key, domain, days_back):
        ticket_id = ticket["id"]
        
        # For FULL_SYNC: Skip tickets that have notes and weren't updated recently
        if FULL_SYNC and ticket_id in existing_tickets_with_notes:
            # Check if ticket was updated in last 7 days
            try:
                updated_at_str = ticket.get("updated_at")
                if updated_at_str:
                    # Parse ISO format: "2024-01-15T10:30:00Z" or similar
                    # Remove 'Z' and replace with '+00:00' for proper parsing
                    updated_at_str = updated_at_str.replace('Z', '+00:00')
                    try:
                        updated_at = dt.fromisoformat(updated_at_str)
                    except:
                        # Fallback: try strptime for common formats
                        updated_at = dt.strptime(updated_at_str.split('+')[0].split('Z')[0], '%Y-%m-%dT%H:%M:%S')
                        updated_at = updated_at.replace(tzinfo=datetime.timezone.utc)
                    
                    if updated_at < seven_days_ago:
                        # Skip this ticket - has notes and not recently updated
                        skipped_count += 1
                        if skipped_count % 100 == 0:
                            logging.info(f"Skipped {skipped_count} unchanged tickets so far")
                        continue
            except Exception as e:
                # If we can't parse the date, fetch notes to be safe
                logging.debug(f"Could not parse updated_at for ticket {ticket_id}: {e}")
        
        # Get notes/conversations
        notes = get_notes(ticket_id, api_key, domain)
        
        # Log for debugging - log all tickets, not just ones with multiple notes
        if notes:
            logging.info(f"Ticket {ticket_id}: Found {len(notes)} notes")
        else:
            logging.debug(f"Ticket {ticket_id}: No notes found")
        
        # Store only ticket_id and all_notes
        row = {
            "ticket_id": ticket_id,
            "all_notes": " | ".join(notes) if notes else "",
        }
        
        chunk_data.append(row)
        total_processed += 1
        
        # Print progress every 100 tickets
        if total_processed % 100 == 0:
            print(f"Progress: {total_processed} tickets processed...")
            logging.info(f"Progress: {total_processed} tickets processed")
        
        # Upload when chunk is full
        if len(chunk_data) >= CHUNK_SIZE:
            upload_chunk_to_bigquery(chunk_data, GCP_PROJECT_ID, dataset_id, table_id, chunk_number, is_first_chunk=(chunk_number == 1))
            chunk_data = []  # Clear chunk to free memory
            chunk_number += 1
        
        time.sleep(SLEEP_BETWEEN_REQUESTS)
    
    # Upload any remaining tickets
    if chunk_data:
        upload_chunk_to_bigquery(chunk_data, GCP_PROJECT_ID, dataset_id, table_id, chunk_number, is_first_chunk=(chunk_number == 1))
    
    print(f"\n=== COMPLETE ===")
    print(f"Successfully processed and stored {total_processed} tickets in BigQuery")
    if FULL_SYNC and skipped_count > 0:
        print(f"Skipped {skipped_count} tickets (already have notes, not updated in last 7 days)")
        logging.info(f"Skipped {skipped_count} unchanged tickets")
    logging.info(f"Successfully processed and stored {total_processed} tickets in BigQuery")
