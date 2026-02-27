# Vector Search Setup Guide

## Overview

This setup provides an AI-powered similar ticket search and solution recommendation system using:
- **BigQuery Vector Search** - Scalable vector similarity search
- **Gemini Embeddings** - text-embedding-004 for semantic understanding
- **Gemini 2.5 Flash** - AI-powered solution generation
- **RAG Architecture** - Retrieval Augmented Generation

## Architecture

```
Tickets + Notes → Embedding Job → BigQuery (with vectors)
                                        ↓
New Query → Embed → Vector Search → Similar Tickets → Gemini → Solution
```

## Setup Steps

### 1. Apply Terraform Configuration

The following resources will be created:
- BigQuery table: `freshservice_analytics.ticket_embeddings`
- Cloud Run Job: `fresh-service-embeddings-job`
- Cloud Scheduler: Daily at 4 AM to update embeddings

```bash
cd kg-it-support-fresh-auto-stg
terraform init
terraform plan
terraform apply
```

### 2. Deploy the Embedding Generation Service

```bash
python deploy_embeddings_job.py
```

This builds and deploys the Docker image to GCR.

### 3. Initial Embedding Generation (Full Sync)

Generate embeddings for all existing closed/resolved tickets:

```bash
# Update the job to run in FULL_SYNC mode
gcloud run jobs update fresh-service-embeddings-job \
  --region europe-west1 \
  --update-env-vars FULL_SYNC=true \
  --project kg-it-support-fresh-auto-stg

# Execute the job
gcloud run jobs execute fresh-service-embeddings-job \
  --region europe-west1 \
  --project kg-it-support-fresh-auto-stg

# Monitor the job
gcloud run jobs executions describe <execution-id> \
  --region europe-west1 \
  --project kg-it-support-fresh-auto-stg

# Set back to incremental mode
gcloud run jobs update fresh-service-embeddings-job \
  --region europe-west1 \
  --update-env-vars FULL_SYNC=false \
  --project kg-it-support-fresh-auto-stg
```

### 4. Deploy Updated Similar Tickets Service

The `service_similar_tickets` now uses BigQuery vector search instead of local .npy files:

```bash
cd service_similar_tickets
gcloud builds submit --tag gcr.io/kg-it-support-fresh-auto-stg/service-similar-tickets:latest
```

Update your Cloud Run service to use the new image.

## Usage

### API Endpoint

POST to the similar tickets service with:

```json
{
  "query_text": "User cannot access email",
  "all_notes": "Tried multiple browsers, cleared cache"
}
```

Response includes:
- Similar historical tickets with similarity scores
- AI-generated solution based on similar tickets
- Links to similar tickets in Freshservice

### Manual Query

```python
from service_similar_tickets.main import find_similar_tickets, generate_ai_answer

result = find_similar_tickets(
    query_text="User cannot access email",
    all_notes="Tried multiple browsers",
    top_k=5
)

answer = generate_ai_answer(result["new_text"], result["results"])
print(answer)
```

## How It Works

### 1. Embedding Generation
- Reads tickets from `freshservice_tickets` + `freshservice_ticket_notes`
- Combines subject, description, and notes
- Generates 768-dim embeddings via Gemini `text-embedding-004`
- Stores in BigQuery with ARRAY<FLOAT64> column

### 2. Vector Search
- Query text is embedded using same model
- BigQuery VECTOR_SEARCH finds similar vectors using cosine distance
- Returns top K most similar tickets (default: 3)
- Filters by similarity threshold (default: 0.7)

### 3. Solution Generation
- Retrieved similar tickets passed to Gemini 2.5 Flash
- AI analyzes patterns and generates:
  - Issue summary
  - Likely root causes
  - Step-by-step solution

## Maintenance

### Daily Updates
- Scheduler runs at 4 AM daily (incremental mode)
- Only processes new/updated tickets
- Automatically keeps embeddings up-to-date

### Full Regeneration
Run when you want to regenerate all embeddings (e.g., after model upgrade):
```bash
gcloud run jobs update fresh-service-embeddings-job \
  --update-env-vars FULL_SYNC=true \
  --region europe-west1

gcloud run jobs execute fresh-service-embeddings-job \
  --region europe-west1
```

### Monitoring
View logs:
```bash
gcloud logging read "resource.type=cloud_run_job AND resource.labels.job_name=fresh-service-embeddings-job" \
  --limit 50 \
  --project kg-it-support-fresh-auto-stg
```

## Configuration

### Environment Variables

**Embedding Job:**
- `GCP_PROJECT_ID` - GCP project ID
- `FULL_SYNC` - "true" for full regeneration, "false" for incremental
- `LOG_LEVEL` - Logging level (default: "info")

**Similar Tickets Service:**
- `GCP_PROJECT_ID` - GCP project ID
- `TOP_K` - Number of similar tickets to return (default: 3)
- `SIM_THRESHOLD` - Minimum similarity score (default: 0.7)

### Tuning

**Similarity Threshold:**
- Higher (0.8-0.9): Only very similar tickets
- Lower (0.5-0.7): More diverse results

**Top K:**
- More results = better context for AI
- But slower and more expensive

## Cost Optimization

1. **Incremental updates** - Only process new tickets
2. **Batch processing** - Process in chunks of 100
3. **Rate limiting** - 0.5s delay between API calls
4. **Scheduler** - Daily off-peak (4 AM)

## Troubleshooting

### No similar tickets found
- Check if embeddings exist: `SELECT COUNT(*) FROM freshservice_analytics.ticket_embeddings`
- Verify ticket has closed/resolved status
- Lower similarity threshold

### Slow searches
- Check BigQuery slot usage
- Consider upgrading to dedicated slots
- Reduce top_k value

### Embedding job fails
- Check Gemini API quota
- Verify Secret Manager permissions
- Check BigQuery write permissions

## Next Steps

1. Monitor performance and adjust thresholds
2. Add more ticket fields to embeddings (category, tags, etc.)
3. Consider Vertex AI Matching Engine for >100K tickets
4. Add feedback loop to improve recommendations
