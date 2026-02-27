import os
import pickle
from typing import List, Tuple, Dict, Any
from datetime import datetime

import numpy as np
import pandas as pd
import joblib
import requests
import urllib3
import google.generativeai as genai
from google.cloud import secretmanager
from google.cloud import bigquery
from requests.auth import HTTPBasicAuth
import functions_framework

# =========================
# ====== CONFIG PART ======
# =========================

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ----- GCP Configuration -----
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "kg-it-support-fresh-auto-stg")
BQ_DATASET_ID = "freshservice_analytics"
BQ_TABLE_PREDICTIONS = "ticket_predictions"
BQ_TABLE_SIMILAR_TICKETS = "similar_tickets_log"

def get_secret(secret_id: str, version_id: str = "latest") -> str:
    """
    Retrieve a secret from GCP Secret Manager.
    
    Args:
        secret_id: The ID of the secret to retrieve
        version_id: The version of the secret (default: "latest")
    
    Returns:
        The secret value as a string
    """
    client = secretmanager.SecretManagerServiceClient()
    name = f"projects/{GCP_PROJECT_ID}/secrets/{secret_id}/versions/{version_id}"
    response = client.access_secret_version(request={"name": name})
    return response.payload.data.decode("UTF-8")

# ----- Freshservice configuration -----
VERIFY_SSL                  = os.getenv("VERIFY_SSL", "false").lower() == "true"
FRESHSERVICE_DOMAIN         = "kramp.freshservice.com"

# ----- BigQuery configuration for vector search -----
BQ_EMBEDDINGS_TABLE = "freshservice_analytics.ticket_embeddings"

EMBED_MODEL = "models/gemini-embedding-001"
GEN_MODEL   = "gemini-2.5-flash"

# Lazy-load secrets to avoid startup failures
_FRESHSERVICE_API_KEY = None
_WEBHOOK_SECRET = None
_API_KEY = None

def get_freshservice_api_key():
    global _FRESHSERVICE_API_KEY
    if _FRESHSERVICE_API_KEY is None:
        _FRESHSERVICE_API_KEY = get_secret("freshservice-api-key")
    return _FRESHSERVICE_API_KEY

def get_webhook_secret():
    global _WEBHOOK_SECRET
    if _WEBHOOK_SECRET is None:
        _WEBHOOK_SECRET = get_secret("webhook-secret")
    return _WEBHOOK_SECRET

def get_gemini_api_key():
    global _API_KEY
    if _API_KEY is None:
        _API_KEY = get_secret("GEMINI_API_KEY")
    return _API_KEY

TOP_K = 3
SIM_THRESHOLD = 0.7


# =========================
# ===== GEMINI SETUP ======
# =========================

def configure_genai() -> None:
    """Configure the Gemini client with the API key."""
    api_key = get_gemini_api_key()
    if not api_key:
        raise ValueError("No API key found. Please set GEMINI_API_KEY.")
    genai.configure(api_key=api_key)

def find_similar_tickets_from_bigquery(
    query_embedding: List[float],
    top_k: int = TOP_K,
) -> List[Dict[str, Any]]:
    """
    Find similar tickets using BigQuery vector search.
    
    Args:
        query_embedding: The embedding vector for the query
        top_k: Number of similar tickets to return
        
    Returns:
        List of similar ticket dictionaries
    """
    client = bigquery.Client(project=GCP_PROJECT_ID)
    
    # Use BigQuery's VECTOR_SEARCH function
    # Note: This requires proper formatting of the embedding array
    query = f"""
    WITH query_embedding AS (
        SELECT {query_embedding} AS embedding
    )
    SELECT 
        base.ticket_id,
        base.subject,
        base.description,
        base.all_notes,
        base.combined_text,
        base.status,
        base.priority,
        base.created_at,
        distance,
        (1.0 - distance) as similarity,
        -- Recency boost: newer tickets get higher scores
        CASE 
            WHEN DATE_DIFF(CURRENT_DATE(), DATE(base.created_at), MONTH) < 6 THEN 1.0
            WHEN DATE_DIFF(CURRENT_DATE(), DATE(base.created_at), MONTH) < 12 THEN 0.95
            WHEN DATE_DIFF(CURRENT_DATE(), DATE(base.created_at), YEAR) < 2 THEN 0.85
            ELSE 0.7
        END as recency_factor,
        (1.0 - distance) * 
        CASE 
            WHEN DATE_DIFF(CURRENT_DATE(), DATE(base.created_at), MONTH) < 6 THEN 1.0
            WHEN DATE_DIFF(CURRENT_DATE(), DATE(base.created_at), MONTH) < 12 THEN 0.95
            WHEN DATE_DIFF(CURRENT_DATE(), DATE(base.created_at), YEAR) < 2 THEN 0.85
            ELSE 0.7
        END as boosted_similarity
    FROM VECTOR_SEARCH(
        TABLE `{GCP_PROJECT_ID}.{BQ_EMBEDDINGS_TABLE}`,
        'embedding',
        (SELECT embedding FROM query_embedding),
        top_k => {top_k},
        distance_type => 'COSINE'
    )
    WHERE distance < {1 - SIM_THRESHOLD}  -- Convert similarity to distance
    ORDER BY boosted_similarity DESC
    """
    
    query_job = client.query(query)
    results = query_job.result()
    
    similar_tickets = []
    for row in results:
        similarity = row.boosted_similarity  # Use recency-boosted score
        url = f"https://{FRESHSERVICE_DOMAIN}/a/tickets/{row.ticket_id}"
        
        similar_tickets.append({
            "ticket_id": row.ticket_id,
            "similarity": float(similarity),
            "subject": row.subject or "",
            "description": row.description or "",
            "all_notes": row.all_notes or "",
            "combined_text": row.combined_text or "",
            "url": url,
            "status": row.status,
            "priority": row.priority,
        })
    
    return similar_tickets

def row_to_text_from_fields(query_text: str, all_notes: str) -> str:
    """
    Build text from your actual columns: query_text + all_notes.
    """
    parts = []

    if query_text and query_text.strip():
        parts.append(f"Query: {query_text.strip()}")

    if all_notes and all_notes.strip():
        parts.append(f"Notes: {all_notes.strip()}")

    if not parts:
        parts.append("Empty ticket")

    return " | ".join(parts)

def normalize_ticket_id(raw_id):
    """
    Freshservice API requires numeric ticket IDs.
    Remove prefixes like INC-, SR-, REQ-, SD-, etc.
    """
    if isinstance(raw_id, int):
        return raw_id

    if not raw_id:
        return None

    # Remove everything except digits
    import re
    digits = re.sub(r"\D", "", str(raw_id))

    return int(digits) if digits else None

def embed_text(text: str) -> List[float]:
    """
    Get an embedding for a single text using the embedding model.
    """
    resp = genai.embed_content(
        model=EMBED_MODEL,
        content=text,
        task_type="retrieval_query"
    )
    return resp["embedding"]

def get_notes_from_freshservice(ticket_id: int, max_retries: int = 5) -> List[str]:
    """
    Fetch all notes/conversations from a Freshservice ticket.
    
    Args:
        ticket_id: Freshservice ticket ID
        max_retries: Maximum number of retries on rate limit
        
    Returns:
        List of note text strings
    """
    all_notes = []
    page = 1
    sleep_between_requests = 0.3
    
    print(f"📖 Fetching notes for ticket {ticket_id}...")
    
    while True:
        delay = 1
        success = False
        
        for attempt in range(max_retries):
            try:
                url = f"https://{FRESHSERVICE_DOMAIN}/api/v2/tickets/{ticket_id}/conversations?per_page=100&page={page}"
                resp = requests.get(
                    url,
                    auth=HTTPBasicAuth(get_freshservice_api_key(), "X"),
                    verify=VERIFY_SSL,
                    timeout=15
                )
                
                if resp.status_code == 200:
                    conversations = resp.json().get("conversations", [])
                    if not conversations:
                        # No more conversations, exit pagination loop
                        print(f"✅ Fetched {len(all_notes)} total notes from {page-1} page(s)")
                        return all_notes
                    
                    # Add all conversations from this page
                    notes_from_page = [n["body_text"].replace("\n", " ").strip() for n in conversations if n.get("body_text")]
                    all_notes.extend(notes_from_page)
                    print(f"   Page {page}: {len(notes_from_page)} notes (total: {len(all_notes)})")
                    success = True
                    break
                elif resp.status_code == 429:
                    print(f"   Rate limit hit, retrying in {delay}s...")
                    import time
                    time.sleep(delay)
                    delay *= 2
                else:
                    print(f"❌ Error fetching notes page {page}: {resp.status_code}")
                    return all_notes
            except Exception as e:
                print(f"❌ Error on attempt {attempt+1}: {e}")
                if attempt == max_retries - 1:
                    return all_notes
                import time
                time.sleep(delay)
                delay *= 2
        
        if not success:
            print(f"❌ Max retries exceeded for page {page}")
            return all_notes
        
        # Move to next page
        page += 1
        import time
        time.sleep(sleep_between_requests)
    
    return all_notes

def find_similar_tickets(
    query_text: str,
    all_notes: str,
    top_k: int = TOP_K,
) -> Dict[str, Any]:
    """
    Find similar tickets via embeddings and BigQuery vector search.
    """
    configure_genai()

    new_text = row_to_text_from_fields(query_text, all_notes)

    # Generate embedding for the query
    new_embedding = embed_text(new_text)

    # Find similar tickets using BigQuery
    results = find_similar_tickets_from_bigquery(new_embedding, top_k)

    if not results:
        print("No similar tickets found above threshold.")
    else:
        print(f"Found {len(results)} similar tickets:")
        for r in results:
            print(f"{r['subject']} | {r['url']}")

    print()  # empty line
    return {"new_text": new_text, "results": results}

def format_similar_tickets_note(similar_tickets: List[Dict[str, Any]]) -> str:
    """
    Format similar tickets as a note to be posted in Freshservice.
    
    Args:
        similar_tickets: List of similar ticket dictionaries
        
    Returns:
        Formatted HTML string for the note
    """
    if not similar_tickets:
        return "No similar tickets found."
    
    lines = ["<b>Similar Tickets Found:</b><br><br>"]
    
    for i, ticket in enumerate(similar_tickets, 1):
        similarity_pct = ticket.get('similarity', 0) * 100
        ticket_id = ticket.get('ticket_id', 'N/A')
        subject = ticket.get('subject', 'No subject')
        url = ticket.get('url', '')
        status = ticket.get('status', 'Unknown')
        priority = ticket.get('priority', 'Unknown')
        
        lines.append(
            f"{i}. <b>Ticket #{ticket_id}</b> (Similarity: {similarity_pct:.1f}%)<br>"
            f"   Subject: {subject}<br>"
            f"   Status: {status} | Priority: {priority}<br>"
            f"   Link: <a href='{url}'>{url}</a><br><br>"
        )
    
    return "".join(lines)

def post_similar_tickets_note(ticket_id: int, similar_tickets: List[Dict[str, Any]]):
    """
    Post a private note to Freshservice with similar tickets information.
    
    Args:
        ticket_id: Freshservice ticket ID
        similar_tickets: List of similar ticket dictionaries
        
    Returns:
        Tuple of (success: bool, response_text: str)
    """
    url = f"https://{FRESHSERVICE_DOMAIN}/api/v2/tickets/{ticket_id}/notes"

    note_body = format_similar_tickets_note(similar_tickets)
    body = f"🔍 <b>Similar Tickets Analysis</b><br><br>{note_body}"

    try:
        resp = requests.post(
            url,
            json={"body": body, "private": True},
            auth=HTTPBasicAuth(get_freshservice_api_key(), "X"),
            timeout=15,
            verify=VERIFY_SSL,
        )

        print(f"📡 Freshservice status={resp.status_code}")
        print(f"📨 Freshservice response body={resp.text}")

        return resp.status_code == 201, resp.text

    except Exception as e:
        print(f"❌ Freshservice request failed: {e}")
        return False, f"Freshservice error: {e}"

_BQ_CLIENT = None

def get_bq_client():
    """Get or create a BigQuery client instance."""
    global _BQ_CLIENT
    if _BQ_CLIENT is None:
        _BQ_CLIENT = bigquery.Client(project=GCP_PROJECT_ID)
    return _BQ_CLIENT

def _log_similar_tickets_to_bq(query_ticket_id: int, similar_tickets: List[Dict[str, Any]]):
    """Log similar tickets to the similar_tickets_log table."""
    try:
        client = get_bq_client()
        table_ref = f"{GCP_PROJECT_ID}.{BQ_DATASET_ID}.{BQ_TABLE_SIMILAR_TICKETS}"
        
        rows = []
        timestamp = datetime.utcnow().isoformat()
        
        for st in similar_tickets:
            rows.append({
                "query_ticket_id": query_ticket_id,
                "similar_ticket_id": str(st.get("ticket_id")),
                "similarity_score": st.get("similarity"),
                "created_at": timestamp,
                "subject": st.get("subject", "")[:1000]  # Truncate if needed
            })
        
        if rows:
            errors = client.insert_rows_json(table_ref, rows)
            if errors:
                print(f"❌ BigQuery similar tickets insert errors: {errors}")
            else:
                print(f"✅ Logged {len(rows)} similar tickets to BigQuery")
                
    except Exception as e:
        print(f"❌ Similar tickets BigQuery logging failed: {e}")


@functions_framework.http
def main(request):
    """
    Expected JSON payload:
    {
      "ticket_id": 12345,
      "description": "ticket description / issue",
      "all_notes": "optional extra notes"
    }
    """
    print("➡️ main() called")
    data = request.get_json(silent=True) or {}
    ticket_id   = normalize_ticket_id(data.get("ticket_id"))
    description = data.get("description")
    all_notes   = data.get("all_notes", "")

    print(f"📥 Input: ticket_id={ticket_id}")

    if not (ticket_id and description):
        print("❌ Missing required fields")
        return {"error": "Missing ticket_id or description"}, 400

    # 0) Fetch notes from Freshservice
    try:
        fetched_notes = get_notes_from_freshservice(ticket_id)
        # Combine fetched notes with any provided notes
        if fetched_notes:
            notes_text = " | ".join(fetched_notes)
            all_notes = f"{all_notes} | {notes_text}" if all_notes else notes_text
            print(f"✅ Added {len(fetched_notes)} notes from Freshservice")
    except Exception as e:
        print(f"⚠️ Failed to fetch notes from Freshservice: {e}")
        # Continue without notes

    # 1) Find similar tickets
    try:
        print("📚 Retrieving similar tickets...")
        retrieval = find_similar_tickets(
            query_text=description,
            all_notes=all_notes,
            top_k=TOP_K,
        )
        print("✅ Similar tickets retrieved")
    except Exception as e:
        print(f"❌ Similar tickets retrieval failed: {e}")
        retrieval = {"results": []}

    # 2) Log to BigQuery (best-effort)
    print("💾 Logging to BigQuery...")
    if retrieval.get("results"):
        _log_similar_tickets_to_bq(ticket_id, retrieval["results"])

    # 3) Post similar tickets as note to Freshservice
    print("📤 Posting similar tickets note to Freshservice...")
    ok, fs_resp = post_similar_tickets_note(ticket_id, retrieval.get("results", []))
    print(f"📨 Freshservice response ok={ok}")

    status = 200

    return {
        "ticket_id": ticket_id,
        "similar_tickets_count": len(retrieval.get("results", [])),
        "similar_tickets": retrieval.get("results", []),
        "freshservice_response": fs_resp,
    }, status