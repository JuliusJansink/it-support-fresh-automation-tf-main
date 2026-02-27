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

# =========================
# ====== CONFIG PART ======
# =========================

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ----- GCP Configuration -----
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "kg-it-support-fresh-auto-stg")
BQ_DATASET_ID = "it_support_analytics"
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

# ----- Freshservice / model configuration -----
VERIFY_SSL                  = os.getenv("VERIFY_SSL", "false").lower() == "true"
FRESHSERVICE_DOMAIN         = "kramp.freshservice.com"
MODEL_PREDICT_TEAM_PATH     = "predict_team_model.pkl"

# ----- Embedding index files in SAME FOLDER as this script -----
EMBEDDINGS_PATH = "embeddings_train.npy"
TEXTS_PATH      = "texts_train.pkl"
ROW_IDS_PATH    = "row_ids_train.pkl"
TICKET_IDS_PATH = "ticket_ids_train.pkl"

EMBED_MODEL = "text-embedding-004"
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

def _check_index_files() -> None:
    """Sanity check that all index files exist."""
    for path in [EMBEDDINGS_PATH, TEXTS_PATH, ROW_IDS_PATH, TICKET_IDS_PATH]:
        if not os.path.exists(path):
            raise FileNotFoundError(f"Required index file not found: {path}")

def load_index() -> Tuple[np.ndarray, List[str], List[int], List[str]]:
    """
    Load embeddings, texts, row_ids, and ticket_ids from disk.

    Returns:
        embeddings: shape (N, D) float32
        texts:      list[str] length N
        row_ids:    list[int] length N (original CSV row indices)
        ticket_ids: list[str] length N (ID column from CSV)
    """
    _check_index_files()

    embeddings = np.load(EMBEDDINGS_PATH)

    with open(TEXTS_PATH, "rb") as f:
        texts = pickle.load(f)

    with open(ROW_IDS_PATH, "rb") as f:
        row_ids = pickle.load(f)

    with open(TICKET_IDS_PATH, "rb") as f:
        ticket_ids = pickle.load(f)

    n = embeddings.shape[0]
    if not (len(texts) == len(row_ids) == len(ticket_ids) == n):
        raise ValueError(
            f"Index length mismatch: embeddings={n}, texts={len(texts)}, "
            f"row_ids={len(row_ids)}, ticket_ids={len(ticket_ids)}"
        )

    return embeddings, texts, row_ids, ticket_ids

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
    )
    return resp["embedding"]

def cosine_similarity_matrix(
    query_vec: np.ndarray, doc_matrix: np.ndarray
) -> np.ndarray:
    """
    Compute cosine similarity between a single query vector and all document vectors.
    query_vec:  shape (D,)
    doc_matrix: shape (N, D)
    returns:    shape (N,) similarities
    """
    q_norm = query_vec / (np.linalg.norm(query_vec) + 1e-10)
    d_norm = doc_matrix / (np.linalg.norm(doc_matrix, axis=1, keepdims=True) + 1e-10)
    sims = d_norm @ q_norm
    return sims

def extract_subject(stored_text: str) -> str:
    """
    Extract subject from the combined stored text.
    Assumes format like: 'Subject: .... | Description: ...'
    """
    if not stored_text:
        return ""
    first_part = stored_text.split(" | ", 1)[0]
    if first_part.lower().startswith("subject:"):
        return first_part.split(":", 1)[1].strip()
    return ""

def find_similar_tickets(
    query_text: str,
    all_notes: str,
    top_k: int = TOP_K,
) -> Dict[str, Any]:
    """
    Find similar tickets via embeddings and cosine similarity.
    """
    configure_genai()
    embeddings, texts, row_ids, ticket_ids = load_index()

    new_text = row_to_text_from_fields(query_text, all_notes)

    new_embedding = np.array(embed_text(new_text), dtype="float32")
    sims = cosine_similarity_matrix(new_embedding, embeddings)

    sorted_indices = np.argsort(-sims)

    results: List[Dict[str, Any]] = []
    seen_ticket_ids = set()

    for idx in sorted_indices:
        similarity = float(sims[idx])
        if similarity < SIM_THRESHOLD:
            break

        ticket_id = ticket_ids[idx]
        if ticket_id in seen_ticket_ids:
            continue

        stored_text = texts[idx]
        subject_candidate = extract_subject(stored_text)
        url = f"https://{FRESHSERVICE_DOMAIN}/a/tickets/{ticket_id}"

        results.append(
            {
                "ticket_id": ticket_id,
                "similarity": similarity,
                "subject": subject_candidate,
                "url": url,
                "row_id": row_ids[idx],
                "stored_text": stored_text,
            }
        )
        seen_ticket_ids.add(ticket_id)

        if len(results) >= top_k:
            break

    if not results:
        print("No similar tickets found above threshold.")
    else:
        print(f"Found {len(results)} similar tickets:")
        for r in results:
            print(f"{r['subject']} | {r['url']}")

    print()  # empty line
    return {"new_text": new_text, "results": results}

def generate_ai_answer(ticket_text: str, similar_tickets: List[Dict[str, Any]]) -> str:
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

    prompt = f"""
    You are a helpful IT support AI agent.

    A new support ticket has been created:

    NEW TICKET
    ---------
    {ticket_text}

    We also retrieved similar historical tickets with their content:

    SIMILAR TICKETS
    ---------------
    {similar_block_str}

    TASK
    ----
    Write ONLY the following three sections, with NO introduction, NO preface, and NO sentence like "Here's the structured response":

    1. **Issue summary** – 2–3 sentences.
    2. **Likely root causes** – bullet list, max 3 bullets.
    3. **Communication to user** – one short, friendly paragraph with next steps.

    Do NOT add:
    - Any opening phrases (e.g., "Here's the structured response")
    - Any closing remarks
    - Any section outside the three above
    """

    response = model.generate_content(prompt)
    return response.text.strip() if response and getattr(response, "text", None) else ""

_MODEL = None
_BQ_CLIENT = None

def get_model():
    """Load the team prediction model once and cache it."""
    global _MODEL
    if _MODEL is None:
        print("🔁 Loading model from disk...")
        _MODEL = joblib.load(MODEL_PREDICT_TEAM_PATH)
        print("✅ Model loaded")
    return _MODEL

def get_bq_client():
    """Get or create a BigQuery client instance."""
    global _BQ_CLIENT
    if _BQ_CLIENT is None:
        _BQ_CLIENT = bigquery.Client(project=GCP_PROJECT_ID)
    return _BQ_CLIENT


def predict_top_n_teams(description: str, n: int = 3):
    """
    Use cached model to predict top-N teams with probabilities.
    Uses ONLY the description as input feature.
    """
    model = get_model()
    X = pd.DataFrame([{"text": description}])  # location removed
    probs = model.predict_proba(X)[0]
    classes = model.classes_
    top_idx = np.argsort(probs)[::-1][:n]
    return [(classes[i], float(probs[i])) for i in top_idx]


def log_to_bigquery(
    ticket_id: int,
    description: str,
    teams: List[Tuple[str, float]],
    ai_response: str,
    similar_tickets: List[Dict[str, Any]]
) -> bool:
    """
    Log ticket prediction results to BigQuery.
    
    Args:
        ticket_id: Freshservice ticket ID
        description: Ticket description
        teams: List of (team_name, probability) tuples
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
            "predicted_team": teams[0][0] if teams else None,
            "predicted_team_probability": teams[0][1] if teams else None,
            "all_predictions": [{"team": t, "probability": p} for t, p in teams],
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

def post_freshservice_note(ticket_id: int, ai_text: str, teams=None):
    """
    Post a private note to Freshservice with the AI answer and predicted teams.
    Logs detailed output so we can debug why Freshservice rejects the request.
    """
    url = f"https://{FRESHSERVICE_DOMAIN}/api/v2/tickets/{ticket_id}/notes"

    teams = teams or []
    teams_lines = "<br>".join(
        f"{i+1}. {team} ({prob:.2%})" for i, (team, prob) in enumerate(teams)
    ) or "No prediction available."

    ai_html = ai_text.replace("\n", "<br>") if ai_text else ""
    body = (
        "🤖 <b>AI Suggested Resolution</b><br><br>"
        f"{ai_html}<br><br>"
        "<b>Predicted handling teams (incl. Jira Teams):</b><br>"
        f"{teams_lines}"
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

    # 1) Predict teams
    try:
        print("🔮 Predicting teams...")
        teams = predict_top_n_teams(description, n=3)
        print(f"✅ Predicted teams: {teams}")
        team_error = ""
    except Exception as e:
        print(f"❌ Team prediction failed: {e}")
        teams = []
        team_error = f"Team prediction failed: {e}"

    # 2) Retrieve similar tickets + generate AI answer
    try:
        print("📚 Retrieving similar tickets...")
        retrieval = find_similar_tickets(
            query_text=description,
            all_notes=all_notes,
            top_k=TOP_K,
        )

        ai_output = generate_ai_answer(
            ticket_text=retrieval["new_text"],
            similar_tickets=retrieval["results"],
        )
        print("✅ AI answer generated")
    except Exception as e:
        print(f"❌ AI generation failed: {e}")
        ai_output = f"AI generation failed: {e}"
        retrieval = {"results": []}

    # Merge team error (if any) into AI output for transparency
    if team_error:
        ai_output = f"{ai_output}\n\n(Note: {team_error})" if ai_output else team_error

    # 3) Log to BigQuery (best-effort)
    print("💾 Logging to BigQuery...")
    log_to_bigquery(
        ticket_id=ticket_id,
        description=description,
        teams=teams,
        ai_response=ai_output,
        similar_tickets=retrieval.get("results", [])
    )

    # 4) Post note to Freshservice (best-effort)
    print("📤 Posting note to Freshservice...")
    ok, fs_resp = post_freshservice_note(ticket_id, ai_output, teams=teams)
    print(f"📨 Freshservice response ok={ok}")

    status = 200  # Webhook caller always gets 200 (can adjust if desired)

    return {
        "ticket_id": ticket_id,
        "gpt_response": ai_output,
        "predicted_teams": teams,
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
