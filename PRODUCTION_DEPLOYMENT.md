# Production Deployment Instructions

## Prerequisites
- Access to Google Cloud Console
- `gcloud` CLI configured
- Terraform installed

## Step 1: Configure Secrets (CRITICAL - Do This First!)

**The secrets MUST have values before running Terraform apply, or the jobs will fail.**

Add secret values to Secret Manager:

```bash
# Add GEMINI_API_KEY
echo -n "YOUR_GEMINI_API_KEY" | gcloud secrets versions add GEMINI_API_KEY \
  --data-file=- \
  --project=kg-it-support-fresh-auto-prd

# Add freshservice-api-key
echo -n "YOUR_FRESHSERVICE_API_KEY" | gcloud secrets versions add freshservice-api-key \
  --data-file=- \
  --project=kg-it-support-fresh-auto-prd

# Add freshservice_api_endpoint
echo -n "https://kramp.freshservice.com" | gcloud secrets versions add freshservice_api_endpoint \
  --data-file=- \
  --project=kg-it-support-fresh-auto-prd

```

Or via Cloud Console:
1. Go to: https://console.cloud.google.com/security/secret-manager?project=kg-it-support-fresh-auto-prd
2. Click each secret → "New Version" → Paste value → "Add new version"

## Step 2: Build Docker Images

The scheduled jobs require Docker images to be built first. Run this **in Cloud Shell**:

```bash
# Clone and navigate to the repository
cd /path/to/Clone repo Github fresh

# Make script executable (bash only)
chmod +x build-docker-images-prd.sh

# Run the build script
./build-docker-images-prd.sh
```

Or manually build:
```bash
cd freshservice_export
gcloud builds submit --tag gcr.io/kg-it-support-fresh-auto-prd/fresh-service-export:latest --project=kg-it-support-fresh-auto-prd

cd ../freshservice_notes_script
gcloud builds submit --tag gcr.io/kg-it-support-fresh-auto-prd/fresh-service-tickets:latest --project=kg-it-support-fresh-auto-prd
```

## Step 3: Deploy with Terraform

```bash
cd kg-it-support-fresh-auto-prd
terraform init
terraform apply
```

Review the plan and type `yes` to deploy.

## What Gets Deployed

### Microservices (Always Active)
- **ai-solution-service** - AI-powered solution suggestions
- **team-prediction-service** - ML-based team assignment
- **similar-tickets-service** - Vector similarity search
- **summary-service** - AI ticket summarization

URLs:
- `https://europe-west1-kg-it-support-fresh-auto-prd.cloudfunctions.net/ai-solution-service`
- `https://europe-west1-kg-it-support-fresh-auto-prd.cloudfunctions.net/team-prediction-service`
- `https://europe-west1-kg-it-support-fresh-auto-prd.cloudfunctions.net/similar-tickets-service`
- `https://europe-west1-kg-it-support-fresh-auto-prd.cloudfunctions.net/summary-service`

### Scheduled Jobs (module.fresh_service)
- **fresh-service-export-job** - Daily export of ticket data to BigQuery
- **tickets-job** - Incremental ticket notes sync
- **tickets-full-sync-job** - Weekly full ticket sync
- **embeddings-job** - Generate embeddings for vector search

### BigQuery Resources
- `freshservice_analytics` dataset
- `ticket_embeddings` table (for vector search)
- `ticket_predictions` table (AI solution logging)
- `similar_tickets_log` table

## Troubleshooting

### Error: Secret not found or has no value
Add secret values to Secret Manager first (Step 1) before running terraform apply

### Error: Image not found
Run the Docker build script (Step 2) before running terraform apply

### Services return empty results
Embeddings table needs to be populated. The scheduled jobs will do this automatically, or trigger manually:
```bash
gcloud run jobs execute embeddings-job \
  --region=europe-west1 \
  --project=kg-it-support-fresh-auto-prd
```
