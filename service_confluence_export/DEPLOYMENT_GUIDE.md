# Confluence Export Service - Deployment Guide

## Overview
The Confluence Export Service automatically exports Confluence pages to Google Cloud Storage and stores metadata in BigQuery on a quarterly basis.

## Architecture

### Components
1. **Cloud Run Service** - Python Flask application that handles exports
2. **Cloud Storage Bucket** - Stores exported Markdown files
3. **BigQuery Dataset/Table** - Stores export metadata
4. **Cloud Scheduler Jobs** - Triggers quarterly exports (Q1-Q4)
5. **Secret Manager** - Stores Confluence API credentials

### Infrastructure Flow
```
Cloud Scheduler → Cloud Run Service → Confluence API
                       ↓
                  Cloud Storage (Markdown files)
                       ↓
                  BigQuery (Metadata)
```

## Prerequisites

1. **GCP Project Access**: `kg-it-support-fresh-auto-stg`
2. **Terraform**: Version 1.0+
3. **Confluence API Token**: Generate from Atlassian account
4. **Required Permissions**:
   - Secret Manager Admin
   - Cloud Run Admin
   - BigQuery Admin
   - Storage Admin
   - Cloud Scheduler Admin

## Deployment Steps

### 1. Store Confluence API Credentials

Store your Confluence credentials in Secret Manager:

```bash
# Set project
gcloud config set project kg-it-support-fresh-auto-stg

# Store Confluence URL
echo -n "https://kramphub.atlassian.net/wiki" | gcloud secrets versions add confluence-url --data-file=-

# Store Confluence username
echo -n "your-email@kramp.com" | gcloud secrets versions add confluence-username --data-file=-

# Store Confluence API token
echo -n "YOUR_API_TOKEN_HERE" | gcloud secrets versions add confluence-api-token --data-file=-
```

**How to get Confluence API Token:**
1. Go to https://id.atlassian.com/manage-profile/security/api-tokens
2. Create API Token
3. Copy and save the token securely

### 2. Deploy Infrastructure with Terraform

Navigate to the staging environment and apply Terraform:

```bash
cd kg-it-support-fresh-auto-stg

# Initialize Terraform
terraform init

# Plan the deployment
terraform plan

# Apply the changes
terraform apply
```

This will create:
- **BigQuery Dataset**: `confluence_data`
- **BigQuery Table**: `page_exports`
- **GCS Bucket**: `confluence-exports-stg`
- **Cloud Run Service**: `confluence-export-service`
- **Cloud Scheduler Jobs**: Daily + Q1, Q2, Q3, Q4 exports

### 3. Verify Deployment

Check that all resources were created:

```bash
# Check Cloud Run service
gcloud run services list --region=europe-west1

# Check Cloud Scheduler jobs
gcloud scheduler jobs list --location=europe-west1

# Check BigQuery dataset
bq ls


# Check GCS bucket
gsutil ls
```

## Usage

### Manual Trigger

Trigger an export manually via Cloud Run:

```bash
# Get the service URL
SERVICE_URL=$(gcloud run services describe confluence-export-service \
  --region=europe-west1 \
  --format='value(status.url)')

# Trigger export (all spaces)
curl -X POST "$SERVICE_URL" \
  -H "Authorization: Bearer $(gcloud auth print-identity-token)"

# Trigger export (specific space)
curl -X POST "$SERVICE_URL" \
  -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  -H "Content-Type: application/json" \
  -d '{"space_key": "KIS"}'
```

### Scheduled Execution

The service automatically runs in `Europe/Amsterdam` timezone:

- **Daily**: 00:00
- **Q1**: January 1 at 02:00 AM (Europe/Amsterdam)
- **Q2**: April 1 at 02:00 AM (Europe/Amsterdam)
- **Q3**: July 1 at 02:00 AM (Europe/Amsterdam)
- **Q4**: October 1 at 02:00 AM (Europe/Amsterdam)

Note: `confluence-url` should be the base Confluence site URL (not a specific page URL). For Atlassian Cloud Confluence, the REST API is under `/wiki`, so prefer `https://<tenant>.atlassian.net/wiki`. The daily scheduler triggers an export for space `KIS`.

### Manual Scheduler Trigger

Test a scheduler job without waiting:

```bash
# Trigger Q1 job manually
gcloud scheduler jobs run confluence-export-q1 --location=europe-west1
```

## Data Access

### View Exported Files in Cloud Storage

```bash
# List all exports
gsutil ls -r gs://confluence-exports-stg/

# Download a specific export
gsutil cp gs://confluence-exports-stg/KIS/page_name.md ./
```

### Query Metadata in BigQuery

```sql
-- View all exported pages
SELECT * FROM `kg-it-support-fresh-auto-stg.confluence_data.page_exports`
ORDER BY export_timestamp DESC;

-- Count pages per space
SELECT 
  space_key,
  COUNT(*) as page_count,
  MAX(export_timestamp) as last_export
FROM `kg-it-support-fresh-auto-stg.confluence_data.page_exports`
GROUP BY space_key;

-- Find recently updated pages
SELECT 
  space_key,
  title,
  version,
  export_timestamp,
  gcs_uri
FROM `kg-it-support-fresh-auto-stg.confluence_data.page_exports`
WHERE export_timestamp > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY)
ORDER BY export_timestamp DESC;
```

## Monitoring

### Check Logs

View Cloud Run logs:

```bash
# View recent logs
gcloud logging read "resource.type=cloud_run_revision 
  AND resource.labels.service_name=confluence-export-service" \
  --limit 50 \
  --format json

# Stream logs in real-time
gcloud alpha logging tail "resource.type=cloud_run_revision 
  AND resource.labels.service_name=confluence-export-service"
```

### Cloud Console

- **Cloud Run**: https://console.cloud.google.com/run?project=kg-it-support-fresh-auto-stg
- **Cloud Scheduler**: https://console.cloud.google.com/cloudscheduler?project=kg-it-support-fresh-auto-stg
- **BigQuery**: https://console.cloud.google.com/bigquery?project=kg-it-support-fresh-auto-stg
- **Cloud Storage**: https://console.cloud.google.com/storage/browser?project=kg-it-support-fresh-auto-stg

## Troubleshooting

### Common Issues

#### 1. Authentication Errors
```bash
# Verify secrets are accessible
gcloud secrets versions access latest --secret="confluence-api-token"
```

#### 2. Cloud Run Timeout
- Default timeout is 540 seconds (9 minutes)
- If exporting many spaces, consider filtering or increasing timeout

#### 3. BigQuery Insert Errors
Check the logs for specific error messages:
```bash
gcloud logging read "resource.type=cloud_run_revision 
  AND resource.labels.service_name=confluence-export-service 
  AND severity>=ERROR" \
  --limit 10
```

#### 4. Scheduler Not Triggering
```bash
# Check scheduler job status
gcloud scheduler jobs describe confluence-export-q1 --location=europe-west1

# Manually trigger to test
gcloud scheduler jobs run confluence-export-q1 --location=europe-west1
```

## Cost Estimation

**Monthly Costs (approximate):**
- Cloud Run: ~$1-5 (4 executions/quarter)
- Cloud Storage: ~$1-10 (depending on data size)
- BigQuery: ~$0-5 (small dataset)
- Cloud Scheduler: ~$0.10 (4 jobs)
- **Total**: ~$2-20/month

## Maintenance

### Update Service Code

After making changes to the Python code:

```bash
cd kg-it-support-fresh-auto-stg
terraform plan
terraform apply
```

Terraform will rebuild and redeploy the Cloud Run service.

### Update Secrets

```bash
# Update API token
echo -n "NEW_API_TOKEN" | gcloud secrets versions add confluence-api-token --data-file=-

# Service will automatically use the new version
```

### Scale Resources

Modify in [confluence_export.tf](confluence_export.tf):
- `available_memory_mb`: Increase if needed
- `timeout`: Increase for large exports

## Production Deployment

To deploy to production (`kg-it-support-fresh-auto-prd`):

1. Copy `confluence_export.tf` to `kg-it-support-fresh-auto-prd/`
2. Update bucket name to `confluence-exports-prd`
3. Add secrets to production Secret Manager
4. Apply Terraform in production environment

## Support

For issues or questions, contact:
- **Team**: team-it-support@kramphub.com
- **Repository**: [it-support-fresh-automation-tf](https://github.com/kramphub/it-support-fresh-automation-tf)
