# IT Support Microservices Architecture

This folder contains 5 independent microservices that work together to provide AI-powered IT support functionality and knowledge management.

## Services Overview

### 1. Team Prediction Service (`service_team_prediction/`)
**Purpose:** Predicts the best handling team(s) for a support ticket using ML model

**Endpoint:** `/predict`

**Request:**
```json
{
  "description": "I cannot login to my account",
  "n": 3
}
```

**Response:**
```json
{
  "teams": ["team-identity", "team-access", "team-security"]
}
```

---

### 2. Similar Tickets Service (`service_similar_tickets/`)
**Purpose:** Finds similar past tickets using embedding-based semantic search

**Endpoint:** `/search`

**Request:**
```json
{
  "query_text": "Cannot access DC3 webshop",
  "all_notes": "User tried multiple browsers",
  "top_k": 3
}
```

**Response:**
```json
{
  "new_text": "Query: Cannot access DC3 webshop | Notes: User tried multiple browsers",
  "results": [
    {
      "ticket_id": "12345",
      "similarity": 0.89,
      "text": "Subject: DC3 login issue...",
      "row_id": 567
    }
  ]
}
```

---

### 3. AI Solution Service (`service_ai_solution/`)
**Purpose:** Generates helpful AI solutions using Gemini based on ticket context and similar tickets

**Endpoint:** `/generate`

**Request:**
```json
{
  "ticket_text": "Cannot login to DC3 webshop",
  "similar_tickets": [
    {
      "text": "Subject: DC3 access issue...",
      "similarity": 0.85,
      "ticket_id": "123"
    }
  ]
}
```

**Response:**
```json
{
  "response": "Based on similar tickets, this appears to be a DC3 authentication issue. Please try: 1. Clear browser cache 2. Check VPN connection 3. Reset password via portal..."
}
```

---

### 4. Summary Service (`service_summary/`)
**Purpose:** Provides text translation and summarization using Gemini

**Endpoints:** 
- `/translate` - Translate text to target language
- `/summarize` - Summarize text to specified word count

**Translation Request:**
```json
{
  "text": "Ik kan niet inloggen op mijn account",
  "target_language": "English"
}
```

**Translation Response:**
```json
{
  "translated_text": "I cannot log in to my account"
}
```

**Summary Request:**
```json
{
  "text": "Long ticket description with multiple paragraphs...",
  "max_words": 50
}
```

**Summary Response:**
```json
{
  "summary": "User experiencing login issues with DC3 webshop after browser update. Tried clearing cache without success."
}
```

---

### 5. Confluence Export Service (`service_confluence_export/`)
**Purpose:** Exports Confluence pages to Cloud Storage and BigQuery on a quarterly basis

**Endpoint:** `/` (POST)

**Request (All Spaces):**
```json
{}
```

**Request (Specific Space):**
```json
{
  "space_key": "KIS"
}
```

**Response:**
```json
{
  "status": "success",
  "timestamp": "2026-01-01T02:00:00",
  "results": {
    "total_spaces": 3,
    "spaces": [
      {
        "space_key": "KIS",
        "space_name": "Knowledge Information System",
        "total_pages": 45,
        "successful": 45,
        "failed": 0
      }
    ]
  }
}
```

**Features:**
- Automatic quarterly exports (Q1, Q2, Q3, Q4)
- Cloud Scheduler integration
- BigQuery metadata storage
- GCS Markdown file storage
- 90-day file versioning

**See:** [Confluence Export Deployment Guide](service_confluence_export/DEPLOYMENT_GUIDE.md)

---

## Deployment

All 5 services are deployed as Cloud Run services via Terraform:

```bash
cd kg-it-support-fresh-auto-stg
terraform init
terraform plan
terraform apply
```

This will deploy:
- `team-prediction-service`
- `similar-tickets-service`
- `ai-solution-service`
- `summary-service`
- `confluence-export-service` (with Cloud Scheduler jobs)

## Architecture Benefits

1. **Independent Scaling** - Each service can scale independently based on load
2. **Fault Isolation** - Failure in one service doesn't affect others
3. **Easy Updates** - Update one service without redeploying everything
4. **Clear Separation** - Each service has a single, well-defined responsibility
5. **Reusable** - Services can be called independently or combined as needed

## Health Checks

All services provide a `/health` endpoint:

```bash
curl https://[service-url]/health
# Returns: {"status": "healthy"}
```

## Environment Variables

Required for all services:
- `GCP_PROJECT_ID` - GCP project ID
- `SERVICE_VERSION` - Service version number

Services automatically retrieve secrets from GCP Secret Manager:
- `GEMINI_API_KEY` - For AI and translation services
- Model files should be deployed with the team prediction service

## Local Testing

Each service can be run locally:

```bash
cd service_[name]
python main.py
# Service runs on http://localhost:8080
```

## Monitoring

View logs in Cloud Console:
```
Logging > Logs Explorer > Filter by service name
```

View metrics:
```
Cloud Run > Select service > Metrics tab
```
