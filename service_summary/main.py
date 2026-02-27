"""
Summary Service
Generates ticket summaries using Gemini and posts to Freshservice
"""
import os
import logging
import functions_framework
from flask import jsonify
import google.generativeai as genai
from google.cloud import secretmanager
import requests
from requests.auth import HTTPBasicAuth

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Configuration
GCP_PROJECT_ID = os.environ.get("GCP_PROJECT_ID")
FRESHSERVICE_DOMAIN = os.environ.get("FRESHSERVICE_DOMAIN", "krampgroup.freshservice.com")
VERIFY_SSL = True
GEN_MODEL = "gemini-2.5-flash"

secret_client = None

# Initialize Secret Manager client
try:
    secret_client = secretmanager.SecretManagerServiceClient()
except Exception as e:
    logger.error(f"Failed to initialize Secret Manager client: {e}")

def get_secret(secret_id: str) -> str:
    """Retrieve a secret from GCP Secret Manager"""
    if not GCP_PROJECT_ID:
        raise Exception("GCP_PROJECT_ID environment variable not set")
    
    name = f"projects/{GCP_PROJECT_ID}/secrets/{secret_id}/versions/latest"
    try:
        response = secret_client.access_secret_version(request={"name": name})
        return response.payload.data.decode("UTF-8")
    except Exception as e:
        logger.error(f"Failed to retrieve secret {secret_id}: {e}")
        raise

def get_freshservice_api_key():
    """Retrieve Freshservice API key from Secret Manager"""
    # 🚨 TEMPORARY: Hardcoded API key for testing - REMOVE BEFORE COMMIT!
    TEMP_API_KEY = None  # Set to your API key string for testing
    
    if TEMP_API_KEY:
        logger.warning("⚠️ Using hardcoded API key - FOR TESTING ONLY!")
        return TEMP_API_KEY
    
    return get_secret("freshservice-api-key")

def get_gemini_api_key():
    """Retrieve Gemini API key from Secret Manager"""
    return get_secret("GEMINI_API_KEY")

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

def get_notes_from_freshservice(ticket_id: int, max_retries: int = 5) -> list:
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
    
    logger.info(f"Fetching notes for ticket {ticket_id}...")
    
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
                        logger.info(f"Fetched {len(all_notes)} total notes from {page-1} page(s)")
                        return all_notes
                    
                    # Add all conversations from this page
                    notes_from_page = [n["body_text"].replace("\n", " ").strip() for n in conversations if n.get("body_text")]
                    all_notes.extend(notes_from_page)
                    logger.info(f"Page {page}: {len(notes_from_page)} notes (total: {len(all_notes)})")
                    success = True
                    break
                elif resp.status_code == 429:
                    logger.warning(f"Rate limit hit, retrying in {delay}s...")
                    import time
                    time.sleep(delay)
                    delay *= 2
                else:
                    logger.error(f"Freshservice returned {resp.status_code}: {resp.text}")
                    return all_notes
            except Exception as e:
                logger.error(f"Error fetching notes (attempt {attempt+1}): {e}")
                if attempt == max_retries - 1:
                    return all_notes
        
        if not success:
            return all_notes
        
        page += 1
        import time
        time.sleep(0.3)  # Rate limiting

def generate_summary(ticket_title: str, ticket_description: str, ticket_notes: str = "") -> str:
    """
    Generate an extensive summary of the ticket using Gemini.
    
    Args:
        ticket_title: The ticket title/subject
        ticket_description: The full ticket description
        ticket_notes: All ticket notes/conversations
    
    Returns:
        A detailed summary
    """
    # Configure Gemini
    genai.configure(api_key=get_gemini_api_key())
    model = genai.GenerativeModel(GEN_MODEL)
    
    # Combine title, description, and notes for context
    full_context = f"Title: {ticket_title}\n\nDescription: {ticket_description}"
    if ticket_notes:
        full_context += f"\n\nNotes/Updates:\n{ticket_notes}"
    
    prompt = f"""Generate a comprehensive summary of this IT support ticket. Include:

1. **Issue Overview**: What is the main problem or request?
2. **Key Details**: Important specifics mentioned (systems, users, errors, locations)
3. **Impact**: Who/what is affected?
4. **Context**: Any relevant background information or updates from notes

Keep it structured and informative (aim for 4-6 sentences or bullet points).

Ticket:
{full_context}

Summary:"""
    
    response = model.generate_content(prompt)
    return response.text.strip()

def post_freshservice_note(ticket_id: int, summary: str) -> tuple[bool, str]:
    """
    Post a private note to Freshservice with the summary.
    
    Args:
        ticket_id: Freshservice ticket ID
        summary: Generated summary text
    
    Returns:
        (success: bool, message: str)
    """
    url = f"https://{FRESHSERVICE_DOMAIN}/api/v2/tickets/{ticket_id}/notes"
    
    body = (
        "📝 <b>AI-Generated Summary</b><br><br>"
        f"{summary.replace(chr(10), '<br>')}"
    )
    
    try:
        resp = requests.post(
            url,
            json={"body": body, "private": True},
            auth=HTTPBasicAuth(get_freshservice_api_key(), "X"),
            timeout=15,
            verify=VERIFY_SSL,
        )
        
        logger.info(f"📡 Freshservice status={resp.status_code}")
        logger.info(f"📨 Freshservice response body={resp.text}")
        
        return resp.status_code == 201, resp.text
        
    except Exception as e:
        logger.error(f"❌ Freshservice request failed: {e}")
        return False, f"Freshservice error: {e}"

@functions_framework.http
def summary_service(request):
    """
    HTTP Cloud Function for ticket summarization.
    
    Expected JSON:
    {
        "ticket_id": 12345,
        "ticket_title": "Cannot login to DC3",
        "ticket_description": "Full ticket description text..."
    }
    
    Returns:
    {
        "summary": "Generated summary text",
        "freshservice_posted": true,
        "freshservice_message": "..."
    }
    """
    # Set CORS headers
    headers = {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
        'Access-Control-Allow-Headers': 'Content-Type',
    }
    
    # Handle preflight
    if request.method == 'OPTIONS':
        return ('', 204, headers)
    
    # Handle GET
    if request.method == 'GET':
        return (jsonify({
            "service": "Summary Service",
            "status": "running",
            "endpoints": {
                "summarize": "POST / with JSON body"
            },
            "version": "1.0.0"
        }), 200, headers)
    
    # Handle POST
    try:
        data = request.get_json(silent=True) or {}
        ticket_id = normalize_ticket_id(data.get("ticket_id"))
        ticket_title = data.get("ticket_title", "")
        ticket_description = data.get("ticket_description", "")
        
        if not ticket_id:
            return (jsonify({"error": "Missing ticket_id field in request"}), 400, headers)
        
        if not ticket_description:
            return (jsonify({"error": "Missing ticket_description field in request"}), 400, headers)
        
        # Fetch notes from Freshservice
        ticket_notes = ""
        try:
            fetched_notes = get_notes_from_freshservice(ticket_id)
            if fetched_notes:
                ticket_notes = " | ".join(fetched_notes)
                logger.info(f"Added {len(fetched_notes)} notes from Freshservice")
        except Exception as e:
            logger.warning(f"Failed to fetch notes from Freshservice: {e}")
            # Continue without notes
        
        # Generate summary
        logger.info(f"Generating summary for ticket {ticket_id}")
        summary = generate_summary(ticket_title, ticket_description, ticket_notes)
        logger.info(f"Summary generated: {summary[:100]}...")
        
        # Post to Freshservice
        success, message = post_freshservice_note(ticket_id, summary)
        
        response = {
            "summary": summary,
            "freshservice_posted": success,
            "freshservice_message": message
        }
        
        if not success:
            logger.warning(f"Failed to post to Freshservice for ticket {ticket_id}: {message}")
        
        return (jsonify(response), 200, headers)
        
    except Exception as e:
        logger.error(f"Summary generation error: {e}", exc_info=True)
        return (jsonify({"error": str(e)}), 500, headers)
