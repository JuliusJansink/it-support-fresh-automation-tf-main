"""
Team Prediction Service
Predicts handling teams for FreshService tickets using ML model
"""
import os
import joblib
import functions_framework
from flask import jsonify
import logging
import pandas as pd
import requests
from requests.auth import HTTPBasicAuth
from google.cloud import secretmanager

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Configuration
MODEL_PATH = "predict_team_model.pkl"
FRESHSERVICE_DOMAIN = os.environ.get("FRESHSERVICE_DOMAIN", "krampgroup.freshservice.com")
GCP_PROJECT_ID = os.environ.get("GCP_PROJECT_ID")
VERIFY_SSL = True
TOP_N_TEAMS = 3  # Number of top teams to predict

model = None
secret_client = None

# Pre-load model at startup
try:
    logger.info(f"Loading model from {MODEL_PATH}...")
    model = joblib.load(MODEL_PATH)
    logger.info("Model loaded successfully!")
except Exception as e:
    logger.error(f"Failed to load model: {e}")
    model = None

# Initialize Secret Manager client
try:
    secret_client = secretmanager.SecretManagerServiceClient()
except Exception as e:
    logger.error(f"Failed to initialize Secret Manager client: {e}")

def get_freshservice_api_key():
    """Retrieve Freshservice API key from Secret Manager"""
    # 🚨 TEMPORARY: Hardcoded API key for testing - REMOVE BEFORE COMMIT!
    TEMP_API_KEY = None  # Set to your API key string for testing: "your-api-key-here"
    
    if TEMP_API_KEY:
        logger.warning("⚠️ Using hardcoded API key - FOR TESTING ONLY!")
        return TEMP_API_KEY
    
    # Production: Use Secret Manager
    if not GCP_PROJECT_ID:
        raise Exception("GCP_PROJECT_ID environment variable not set")
    
    secret_name = f"projects/{GCP_PROJECT_ID}/secrets/freshservice-api-key/versions/latest"
    try:
        response = secret_client.access_secret_version(request={"name": secret_name})
        return response.payload.data.decode("UTF-8")
    except Exception as e:
        logger.error(f"Failed to retrieve Freshservice API key: {e}")
        raise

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

def predict_top_n_teams(description: str, n: int = 3):
    """
    Predict the top N teams for a given ticket description.
    
    Args:
        description: Ticket description text
        n: Number of top teams to return
    
    Returns:
        List of tuples (team_name, probability)
    """
    if model is None:
        raise Exception("Model not loaded")
    
    # Convert to DataFrame (model expects column named 'text')
    X = pd.DataFrame({'text': [description]})
    
    # Get prediction probabilities
    proba = model.predict_proba(X)[0]
    
    # Get top N indices
    top_n_idx = proba.argsort()[-n:][::-1]
    
    # Get team names and probabilities
    teams = [(model.classes_[i], proba[i]) for i in top_n_idx]
    
    return teams

def post_freshservice_note(ticket_id: int, teams=None):
    """
    Post a private note to Freshservice with predicted teams.
    Logs detailed output so we can debug why Freshservice rejects the request.
    """
    url = f"https://{FRESHSERVICE_DOMAIN}/api/v2/tickets/{ticket_id}/notes"

    teams = teams or []
    teams_lines = "<br>".join(
        f"{i+1}. {team} ({prob:.2%})" for i, (team, prob) in enumerate(teams)
    ) or "No prediction available."

    body = (
        "🤖 <b>AI Teams classification</b><br><br>"
        "<b>Predicted handling teams:</b><br>"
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
        logger.info(f"📡 Freshservice status={resp.status_code}")
        logger.info(f"📨 Freshservice response body={resp.text}")

        return resp.status_code == 201, resp.text

    except Exception as e:
        logger.error(f"❌ Freshservice request failed: {e}")
        return False, f"Freshservice error: {e}"

@functions_framework.http
def team_prediction(request):
    """
    HTTP Cloud Function for team prediction.
    
    Expected JSON:
    {
        "title": "ticket title",
        "description": "ticket description",
        "ticket_id": 12345  # optional, posts to Freshservice if provided
    }
    
    Returns:
    {
        "teams": [{"name": "team_name", "probability": 0.85}]
    }
    """
    # Set CORS headers for all responses
    headers = {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
        'Access-Control-Allow-Headers': 'Content-Type',
    }
    
    # Handle preflight request
    if request.method == 'OPTIONS':
        return ('', 204, headers)
    
    # Handle GET requests to root
    if request.method == 'GET':
        return (jsonify({
            "service": "Team Prediction Service",
            "status": "running",
            "model_loaded": model is not None,
            "endpoints": {
                "predict": "POST / with JSON body"
            },
            "version": "1.0.0"
        }), 200, headers)
    
    # Handle POST requests
    try:
        if model is None:
            return (jsonify({"error": "Model not loaded. Check logs for details."}), 500, headers)
        
        data = request.get_json(silent=True) or {}
        title = data.get("title", "")
        description = data.get("description", "")
        ticket_id = normalize_ticket_id(data.get("ticket_id"))  # Optional: if provided, post to Freshservice
        
        # Combine title and description for better prediction
        combined_text = f"{title} {description}".strip()
        
        if not combined_text:
            return (jsonify({"error": "Missing title or description field in request"}), 400, headers)
        
        teams = predict_top_n_teams(combined_text, n=TOP_N_TEAMS)
        
        # Format response with team names and probabilities
        response = {
            "teams": [{"name": team, "probability": float(prob)} for team, prob in teams]
        }
        
        # If ticket_id provided, post to Freshservice
        if ticket_id:
            try:
                success, message = post_freshservice_note(ticket_id, teams)
                response["freshservice_posted"] = success
                response["freshservice_message"] = message
                if not success:
                    logger.warning(f"Failed to post to Freshservice for ticket {ticket_id}: {message}")
            except Exception as e:
                logger.error(f"Error posting to Freshservice: {e}", exc_info=True)
                response["freshservice_posted"] = False
                response["freshservice_error"] = str(e)
        
        return (jsonify(response), 200, headers)
        
    except Exception as e:
        logger.error(f"Prediction error: {e}", exc_info=True)
        return (jsonify({"error": str(e)}), 500, headers)

