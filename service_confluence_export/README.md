# Confluence Export Service

Automated quarterly Confluence export to Google Cloud Storage and BigQuery.

## Quick Start

### Prerequisites
- GCP project: `kg-it-support-fresh-auto-stg`
- Confluence API token
- Terraform installed

### Deploy in 3 Steps

1. **Store credentials**:
```bash
echo -n "https://kramphub.atlassian.net" | gcloud secrets versions add confluence-url --data-file=-
echo -n "your-email@kramp.com" | gcloud secrets versions add confluence-username --data-file=-
echo -n "YOUR_API_TOKEN" | gcloud secrets versions add confluence-api-token --data-file=-
```

Note: `confluence-url` should be the base Confluence site URL (not a specific page like `/wiki/spaces/KIS/overview`).

For Atlassian Cloud Confluence, the recommended base URL is `https://<tenant>.atlassian.net/wiki` (the service will also auto-normalize `https://<tenant>.atlassian.net/` to include `/wiki`).

2. **Deploy infrastructure**:
```bash
cd kg-it-support-fresh-auto-stg
terraform init
terraform apply
```

3. **Test**:
```bash
gcloud scheduler jobs run confluence-export-q1 --location=europe-west1
```

## What Gets Created

- ✅ Cloud Run service for exports
- ✅ BigQuery dataset and table for metadata
- ✅ GCS bucket for Markdown files
- ✅ Cloud Scheduler jobs (daily + quarterly)
- ✅ Secret Manager secrets
- ✅ IAM permissions

## Features

- 📅 **Scheduled Exports**: Daily export + quarterly exports (Q1, Q2, Q3, Q4)
- 📝 **Markdown Format**: Clean, readable exports
- 🗄️ **BigQuery Storage**: Searchable metadata
- 📦 **GCS Versioning**: 90-day file retention
- 🔒 **Secure**: Credentials in Secret Manager
- 📊 **Monitoring**: Cloud Logging integration

## Usage

### Manual Export (All Spaces)
```bash
curl -X POST "$(gcloud run services describe confluence-export-service --region=europe-west1 --format='value(status.url)')" \
  -H "Authorization: Bearer $(gcloud auth print-identity-token)"
```

### Export Specific Space
```bash
curl -X POST "$(gcloud run services describe confluence-export-service --region=europe-west1 --format='value(status.url)')" \
  -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  -H "Content-Type: application/json" \
  -d '{"space_key": "KIS"}'
```

### Local Test (Windows / PowerShell)

This service uses `functions-framework`. For local testing you can either use Secret Manager (needs GCP creds) or provide Confluence creds via env vars.

```powershell
cd service_confluence_export

# Install deps (use your venv)
pip install -r requirements.txt

# GCP auth for BigQuery/GCS (one-time)
gcloud auth application-default login

# Runtime config
$env:GCP_PROJECT_ID = "kg-it-support-fresh-auto-stg"
$env:CONFLUENCE_BUCKET = "confluence-exports-stg"
$env:BQ_DATASET = "confluence_data"
$env:BQ_TABLE = "page_exports"

# Confluence creds override (optional, avoids Secret Manager locally)
$env:CONFLUENCE_URL = "https://kramphub.atlassian.net"
$env:CONFLUENCE_USERNAME = "your-email@kramp.com"
$env:CONFLUENCE_API_TOKEN = "<token>"

# Start the local HTTP server
functions-framework --target main --port 8080
```

Trigger an export:

```powershell
# Export one space
Invoke-RestMethod -Method POST -Uri "http://localhost:8080" -ContentType "application/json" -Body '{"space_key":"KIS"}'

# Export all spaces (no body)
Invoke-RestMethod -Method POST -Uri "http://localhost:8080"
```

## Query Exports

```sql
-- View all exports
SELECT * FROM `kg-it-support-fresh-auto-stg.confluence_data.page_exports`
ORDER BY export_timestamp DESC
LIMIT 100;
```

## Schedule

Automatic exports run in `Europe/Amsterdam` timezone:

- **Daily**: 00:00
- **Q1**: January 1
- **Q2**: April 1
- **Q3**: July 1
- **Q4**: October 1

The daily scheduler is configured to export the `KIS` space by sending `{"space_key":"KIS"}` in the request body.

## Documentation

- [Deployment Guide](DEPLOYMENT_GUIDE.md) - Complete setup instructions
- [Terraform Config](../kg-it-support-fresh-auto-stg/confluence_export.tf) - Infrastructure as code

## Architecture

```
┌─────────────────┐
│ Cloud Scheduler │ (Quarterly trigger)
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│   Cloud Run     │ (Python Flask)
│  Export Service │
└────────┬────────┘
         │
    ┌────┴────┐
    ▼         ▼
┌────────┐ ┌─────────┐
│   GCS  │ │BigQuery │
│Markdown│ │Metadata │
└────────┘ └─────────┘
```

## Support

**Team**: team-it-support@kramphub.com
