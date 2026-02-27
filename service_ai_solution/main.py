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
BQ_TABLE_EMBEDDINGS = "ticket_embeddings"

# Confluence knowledge base (vector search)
BQ_CONFLUENCE_DATASET_ID = "confluence_data"
BQ_CONFLUENCE_TABLE_EMBEDDINGS = "page_embeddings"

EMBED_MODEL = "models/gemini-embedding-001"
GEN_MODEL   = "gemini-2.5-flash"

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

TOP_K = 3
SIM_THRESHOLD = 0.5  # Lowered from 0.7 to find more matches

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


# =========================
# ===== GEMINI SETUP ======
# =========================

def configure_genai() -> None:
    """Configure the Gemini client with the API key."""
    api_key = get_gemini_api_key()
    if not api_key:
        raise ValueError("No API key found. Please set GEMINI_API_KEY.")
    genai.configure(api_key=api_key)

def embed_text(text: str) -> List[float]:
    """
    Get an embedding for a single text using the embedding model.
    """
    configure_genai()
    resp = genai.embed_content(
        model=EMBED_MODEL,
        content=text,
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

def find_similar_tickets_from_bigquery(
    query_text: str,
    all_notes: str = "",
    top_k: int = TOP_K,
) -> Dict[str, Any]:
    """
    Find similar tickets using BigQuery vector search.
    
    Args:
        query_text: The ticket description/query
        all_notes: Optional additional notes
        top_k: Number of similar tickets to return
        
    Returns:
        Dictionary with new_text and results
    """
    # Combine the query text
    parts = []
    if query_text and query_text.strip():
        parts.append(f"Subject: {query_text.strip()}")
    if all_notes and all_notes.strip():
        parts.append(f"Notes: {all_notes.strip()}")
    
    new_text = " | ".join(parts) if parts else "Empty ticket"
    
    # Generate embedding for the query
    print(f"🔍 Generating embedding for query...")
    query_embedding = embed_text(new_text)
    
    # Query BigQuery for similar tickets
    client = get_bq_client()
    
    # Convert Python list to BigQuery ARRAY format
    embedding_str = "[" + ",".join(str(x) for x in query_embedding) + "]"
    
    # First check: How many embeddings exist?
    count_query = f"""
    SELECT 
        COUNT(*) as total,
        COUNTIF(LOWER(status) IN ('closed', 'resolved')) as closed_resolved,
        COUNTIF(all_notes IS NOT NULL AND LENGTH(all_notes) > 50) as with_notes
    FROM `{GCP_PROJECT_ID}.{BQ_DATASET_ID}.{BQ_TABLE_EMBEDDINGS}`
    """
    count_result = list(client.query(count_query).result())[0]
    print(f"📊 Embeddings: {count_result.total} total, {count_result.closed_resolved} closed/resolved, {count_result.with_notes} with notes")
    
    query = f"""
    WITH query_embedding AS (
        SELECT {embedding_str} as embedding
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
        TABLE `{GCP_PROJECT_ID}.{BQ_DATASET_ID}.{BQ_TABLE_EMBEDDINGS}`,
        'embedding',
        (SELECT embedding FROM query_embedding),
        top_k => 10,
        distance_type => 'COSINE'
    )
    WHERE 
        (1.0 - distance) >= {SIM_THRESHOLD}
    ORDER BY boosted_similarity DESC
    LIMIT {top_k}
    """
    
    print(f"🔍 Searching for top {top_k} similar tickets (threshold: {SIM_THRESHOLD})...")
    query_job = client.query(query)
    results_data = list(query_job.result())
    
    print(f"📊 Found {len(results_data)} results from VECTOR_SEARCH")

    print(f"📊 Found {len(results_data)} results from VECTOR_SEARCH")
    
    results = []
    for row in results_data:
        ticket_id = row.ticket_id
        similarity = row.boosted_similarity  # Use recency-boosted score
        raw_similarity = row.similarity  # Original semantic similarity
        recency_factor = row.recency_factor
        
        print(f"  → Ticket {ticket_id}: similarity={raw_similarity:.3f}, recency={recency_factor:.2f}x, boosted={similarity:.3f}, status={row.status}")
        
        url = f"https://{FRESHSERVICE_DOMAIN}/a/tickets/{ticket_id}"
        
        # Combine text for display
        stored_text_parts = []
        if row.subject:
            stored_text_parts.append(f"Subject: {row.subject}")
        if row.description:
            stored_text_parts.append(f"Description: {row.description}")
        if row.all_notes:
            stored_text_parts.append(f"Notes: {row.all_notes}")
        
        stored_text = " | ".join(stored_text_parts) if stored_text_parts else "Empty"
        
        results.append({
            "ticket_id": str(ticket_id),
            "similarity": similarity,
            "subject": row.subject or "No subject",
            "url": url,
            "stored_text": stored_text,
            "status": row.status,
            "priority": row.priority
        })
    
    if not results:
        print("⚠️ No similar tickets found above threshold.")
    else:
        print(f"✅ Found {len(results)} similar tickets:")
        for r in results:
            print(f"  - {r['subject']} (similarity: {r['similarity']:.2f})")
    
    return {"new_text": new_text, "results": results}


def get_confluence_base_url() -> str:
    """Best-effort base URL for building Confluence page links."""
    try:
        base = get_secret("confluence-url").strip()
        return base.rstrip("/")
    except Exception:
        return ""


def find_relevant_confluence_pages(
    query_text: str,
    all_notes: str = "",
    top_k: int = 3,
) -> List[Dict[str, Any]]:
    """Retrieve top-K relevant Confluence pages using BigQuery vector search."""
    parts: List[str] = []
    if query_text and query_text.strip():
        parts.append(query_text.strip())
    if all_notes and all_notes.strip():
        parts.append(all_notes.strip())
    new_text = "\n".join(parts) if parts else "Empty query"

    query_embedding = embed_text(new_text)
    embedding_str = "[" + ",".join(str(x) for x in query_embedding) + "]"

    client = get_bq_client()
    base = get_confluence_base_url()

    query = f"""
    WITH query_embedding AS (
      SELECT {embedding_str} as embedding
    )
    SELECT
      base.page_id,
      base.space_key,
      base.title,
      base.version,
      base.gcs_uri,
      distance,
      (1.0 - distance) as similarity
    FROM VECTOR_SEARCH(
      TABLE `{GCP_PROJECT_ID}.{BQ_CONFLUENCE_DATASET_ID}.{BQ_CONFLUENCE_TABLE_EMBEDDINGS}`,
      'embedding',
      (SELECT embedding FROM query_embedding),
      top_k => 10,
      distance_type => 'COSINE'
    )
    ORDER BY distance ASC
    LIMIT {top_k}
    """

    rows = list(client.query(query).result())
    results: List[Dict[str, Any]] = []
    for row in rows:
        page_url = ""
        if base:
            page_url = f"{base}/wiki/spaces/{row.space_key}/pages/{row.page_id}"

        results.append({
            "page_id": row.page_id,
            "space_key": row.space_key,
            "title": row.title,
            "version": row.version,
            "gcs_uri": row.gcs_uri,
            "similarity": float(row.similarity) if row.similarity is not None else None,
            "url": page_url,
        })

    return results

def normalize_ticket_id(raw_id):
    """
    Freshservice API requires numeric ticket IDs.
    Remove prefixes like INC-, SR-, REQ-, SD-, etc.
    """
    if isinstance(raw_id, int):
        return raw_id

    if not raw_id:
        return None

    # Remove everything except digitss
    import re
    digits = re.sub(r"\D", "", str(raw_id))

    return int(digits) if digits else None

def generate_ai_answer(
    ticket_text: str,
    similar_tickets: List[Dict[str, Any]],
    confluence_pages: List[Dict[str, Any]] | None = None,
) -> str:
    """
    Use Gemini as an AI agent to propose a compact solution based on the new ticket and
    the retrieved similar tickets.
    """
    configure_genai()
    model = genai.GenerativeModel(GEN_MODEL)

    similar_block = []
    for r in similar_tickets:
        similar_block.append(
            f"- Ticket ID: {r['ticket_id']} (similarity {r['similarity']:.2f})\n"
            f"  Content: {r['stored_text']}"
        )

    similar_block_str = "\n\n".join(similar_block) if similar_block else "None"

    confluence_pages = confluence_pages or []
    confluence_block = []
    for p in confluence_pages:
        link = p.get("url") or p.get("gcs_uri")
        sim = p.get("similarity")
        sim_str = f"{sim:.2f}" if isinstance(sim, float) else str(sim)
        confluence_block.append(
            f"- {p.get('title','(no title)')} (space {p.get('space_key')}, similarity {sim_str})\n"
            f"  Link: {link}"
        )
    confluence_block_str = "\n\n".join(confluence_block) if confluence_block else "None"

    prompt = f"""
    You are a helpful IT support AI agent analyzing resolved tickets.

    A new support ticket has been created:

    NEW TICKET
    ---------
    {ticket_text}

    Similar resolved tickets with documented solutions:

    RESOLVED TICKETS
    ---------------
    {similar_block_str}

    Confluence knowledge base pages (additional context):

    CONFLUENCE PAGES
    ----------------
    {confluence_block_str}

    TASK
    ----
    Based on the similar resolved tickets, analyze the potential root causes.
    
    Provide ONLY a bullet list of likely root causes (maximum 5 bullets).
    Each bullet should be specific and actionable based on how similar issues were resolved.
    
    Format:
    • [Root cause description]
    • [Root cause description]
    
    Do NOT include:
    - Any introduction or summary
    - Any user communication
    - Any closing remarks
    - Just the bullet points
    """

    response = model.generate_content(prompt)
    
    # Handle response properly
    if not response or not response.candidates:
        return "Unable to generate response"
    
    try:
        # Try simple text accessor first
        return response.text.strip()
    except:
        # Fall back to parts accessor
        try:
            parts = response.candidates[0].content.parts
            text_parts = [part.text for part in parts if hasattr(part, 'text')]
            return ' '.join(text_parts).strip() if text_parts else "No text response"
        except Exception as e:
            return f"Error extracting response: {e}"

_BQ_CLIENT = None

def get_bq_client():
    """Get or create a BigQuery client instance."""
    global _BQ_CLIENT
    if _BQ_CLIENT is None:
        _BQ_CLIENT = bigquery.Client(project=GCP_PROJECT_ID)
    return _BQ_CLIENT


def log_to_bigquery(
    ticket_id: int,
    description: str,
    ai_response: str,
    similar_tickets: List[Dict[str, Any]]
) -> bool:
    """
    Log ticket prediction results to BigQuery.
    
    Args:
        ticket_id: Freshservice ticket ID
        description: Ticket description
        ai_response: Generated AI response text
        similar_tickets: List of similar ticket results
    
    Returns:
        True if successful, False otherwise
    """
    try:
        client = get_bq_client()
        table_ref = f"{GCP_PROJECT_ID}.{BQ_DATASET_ID}.{BQ_TABLE_PREDICTIONS}"
        
        # Prepare prediction row
        row = {
            "ticket_id": ticket_id,
            "created_at": datetime.utcnow().isoformat(),
            "description": description[:5000] if description else None,  # Truncate if needed
            "ai_response": ai_response[:10000] if ai_response else None,  # Truncate if needed
            "similar_tickets": [
                {
                    "ticket_id": st.get("ticket_id"),
                    "similarity": st.get("similarity"),
                    "subject": st.get("subject")
                }
                for st in similar_tickets
            ]
        }
        
        errors = client.insert_rows_json(table_ref, [row])
        
        if errors:
            print(f"❌ BigQuery insert errors: {errors}")
            return False
        
        print(f"✅ Logged prediction to BigQuery for ticket {ticket_id}")
        
        # Also log similar tickets to separate table
        if similar_tickets:
            _log_similar_tickets_to_bq(ticket_id, similar_tickets)
        
        return True
        
    except Exception as e:
        print(f"❌ BigQuery logging failed: {e}")
        return False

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

def format_similar_tickets_note(similar_tickets: List[Dict[str, Any]]) -> str:
    """
    Format similar tickets as compact HTML for the note.
    
    Args:
        similar_tickets: List of similar ticket dictionaries
        
    Returns:
        Formatted HTML string
    """
    if not similar_tickets:
        return ""
    
    lines = ["<br><br><b>📋 Related Tickets:</b><br>"]
    
    for i, ticket in enumerate(similar_tickets, 1):
        similarity_pct = ticket.get('similarity', 0) * 100
        ticket_id = ticket.get('ticket_id', 'N/A')
        subject = ticket.get('subject', 'No subject')
        description = ticket.get('description', '')
        url = ticket.get('url', '')
        
        # Truncate description if too long
        if description and len(description) > 100:
            description = description[:100] + "..."
        
        lines.append(
            f"{i}. <a href='{url}'><b>#{ticket_id}</b></a> ({similarity_pct:.0f}%) - {subject}<br>"
        )
        
        # Add description if available
        if description:
            lines.append(f"   <i>{description}</i><br>")
    
    return "".join(lines)

def post_freshservice_note(ticket_id: int, ai_text: str, similar_tickets: List[Dict[str, Any]] = None):
    """
    Post a private note to Freshservice with the AI answer and related tickets.
    Logs detailed output so we can debug why Freshservice rejects the request.
    """
    url = f"https://{FRESHSERVICE_DOMAIN}/api/v2/tickets/{ticket_id}/notes"

    ai_html = ai_text.replace("\n", "<br>") if ai_text else ""
    similar_tickets_html = format_similar_tickets_note(similar_tickets or [])
    
    body = (
        "🤖 <b>AI Suggested Resolution</b><br><br>"
        f"{ai_html}"
        f"{similar_tickets_html}"
    )

    try:
        resp = requests.post(
            url,
            json={"body": body, "private": True},
            auth=HTTPBasicAuth(get_freshservice_api_key(), "X"),
            timeout=15,  # Increased timeout for reliability
            verify=VERIFY_SSL,
        )

        # 🔍 FULL LOGGING — THIS IS WHAT WE NEED TO SEE
        print(f"📡 Freshservice status={resp.status_code}")
        print(f"📨 Freshservice response body={resp.text}")

        return resp.status_code == 201, resp.text

    except Exception as e:
        print(f"❌ Freshservice request failed: {e}")
        return False, f"Freshservice error: {e}"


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

    # 1) Retrieve similar tickets + generate AI answer
    try:
        print("📚 Retrieving similar tickets from BigQuery...")
        retrieval = find_similar_tickets_from_bigquery(
            query_text=description,
            all_notes=all_notes,
            top_k=TOP_K,
        )

        confluence_pages = []
        try:
            print("📚 Retrieving relevant Confluence pages from BigQuery...")
            confluence_pages = find_relevant_confluence_pages(
                query_text=description,
                all_notes=all_notes,
                top_k=3,
            )
            print(f"📄 Found {len(confluence_pages)} relevant Confluence pages")
        except Exception as e:
            print(f"⚠️ Confluence retrieval failed (continuing without it): {e}")

        ai_output = generate_ai_answer(
            ticket_text=retrieval["new_text"],
            similar_tickets=retrieval["results"],
            confluence_pages=confluence_pages,
        )
        print("✅ AI answer generated")
    except Exception as e:
        print(f"❌ AI generation failed: {e}")
        ai_output = f"AI generation failed: {e}"
        retrieval = {"results": []}

    # 2) Log to BigQuery (best-effort)
    print("💾 Logging to BigQuery...")
    log_to_bigquery(
        ticket_id=ticket_id,
        description=description,
        ai_response=ai_output,
        similar_tickets=retrieval.get("results", [])
    )

    # 3) Post note to Freshservice (best-effort)
    print("📤 Posting note to Freshservice...")
    ok, fs_resp = post_freshservice_note(ticket_id, ai_output, retrieval.get("results", []))
    print(f"📨 Freshservice response ok={ok}")

    status = 200  # Webhook caller always gets 200 (can adjust if desired)

    return {
        "ticket_id": ticket_id,
        "gpt_response": ai_output,
        "freshservice_response": fs_resp,
    }, status


# # Optional local test
# if __name__ == "__main__":
#     # Simple manual test (no HTTP server needed)
#     class DummyReq:
#         def __init__(self, payload):
#             self._payload = payload
#         def get_json(self, silent=True):
#             return self._payload

#     dummy_request = DummyReq(
#         {
#             "ticket_id": 12345,
#             "description": "I cannot login to my DC3 account. It looks like the webshop.",
#             "all_notes": "empty.",
#         }
#     )
#     print(main(dummy_request))
