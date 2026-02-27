# Loading Large Data into BigQuery (>100MB)

## Method 1: Using Python Script (Recommended)

### Install dependencies
```bash
pip install google-cloud-bigquery google-cloud-storage
```

### Load CSV data
```bash
python load_data_to_bigquery.py \
  --file your_data.csv \
  --table ticket_predictions \
  --format CSV \
  --mode WRITE_APPEND
```

### Load JSON data (newline-delimited)
```bash
python load_data_to_bigquery.py \
  --file your_data.jsonl \
  --table similar_tickets_log \
  --format NEWLINE_DELIMITED_JSON \
  --mode WRITE_APPEND
```

### Load Parquet (most efficient)
```bash
python load_data_to_bigquery.py \
  --file your_data.parquet \
  --table ticket_predictions \
  --format PARQUET
```

## Method 2: Using gcloud CLI

### 1. Upload to GCS
```bash
gsutil cp your_data.csv gs://kg-it-support-bq-staging-stg/
```

### 2. Load from GCS to BigQuery
```bash
bq load \
  --source_format=CSV \
  --skip_leading_rows=1 \
  it_support_analytics.ticket_predictions \
  gs://kg-it-support-bq-staging-stg/your_data.csv
```

## Method 3: From Python Code (Programmatic)

```python
from google.cloud import bigquery, storage
import pandas as pd

# Upload large DataFrame to GCS first
df = pd.read_csv("large_file.csv")

# Option A: Via GCS (recommended for >100MB)
gcs_uri = "gs://kg-it-support-bq-staging-stg/temp_data.csv"
df.to_csv(gcs_uri, index=False)  # Requires gcsfs: pip install gcsfs

client = bigquery.Client(project="kg-it-support-fresh-auto-stg")
job_config = bigquery.LoadJobConfig(
    source_format=bigquery.SourceFormat.CSV,
    skip_leading_rows=1,
    autodetect=True,
)
load_job = client.load_table_from_uri(
    gcs_uri,
    "it_support_analytics.ticket_predictions",
    job_config=job_config
)
load_job.result()

# Option B: Direct load (use only for <100MB)
table_id = "kg-it-support-fresh-auto-stg.it_support_analytics.ticket_predictions"
job = client.load_table_from_dataframe(df, table_id)
job.result()
```

## Data Format Requirements

### ticket_predictions table (CSV example)
```csv
ticket_id,created_at,description,predicted_team,predicted_team_probability,all_predictions,ai_response,similar_tickets
12345,2026-01-20 10:30:00,Login issue,Team A,0.85,"[{""team"":""Team A"",""probability"":0.85}]",Check credentials,"[{""ticket_id"":""54321""}]"
```

### similar_tickets_log table (JSONL example)
```json
{"query_ticket_id": 12345, "similar_ticket_id": "54321", "similarity_score": 0.92, "created_at": "2026-01-20T10:30:00", "subject": "Login problem"}
{"query_ticket_id": 12346, "similar_ticket_id": "54322", "similarity_score": 0.88, "created_at": "2026-01-20T11:00:00", "subject": "Access denied"}
```

## Best Practices

1. **Use Parquet for best performance** - 10x faster load times, smaller storage
2. **Partition data by date** - Already configured on `created_at` field
3. **Use WRITE_APPEND** - Unless you want to replace all data (WRITE_TRUNCATE)
4. **Clean up GCS staging bucket** - Files auto-delete after 7 days
5. **For 1GB+ files** - Split into multiple files and load in parallel

## Troubleshooting

**Error: "Dataset not found"**
```bash
# Run terraform apply first to create BigQuery resources
cd kg-it-support-fresh-auto-stg
terraform apply
```

**Error: "Permission denied"**
```bash
# Authenticate with correct project
gcloud auth application-default login
gcloud config set project kg-it-support-fresh-auto-stg
```

**Error: "Schema mismatch"**
- Use `--autodetect` flag for first load
- Or match the schema in bigquery.tf exactly
