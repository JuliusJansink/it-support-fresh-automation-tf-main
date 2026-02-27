"""
Script to load large datasets into BigQuery via Google Cloud Storage.

Usage:
    python load_data_to_bigquery.py --file data.csv --table ticket_predictions
    python load_data_to_bigquery.py --file data.json --table similar_tickets_log --format NEWLINE_DELIMITED_JSON
"""

import argparse
import os
from google.cloud import bigquery
from google.cloud import storage

# Configuration
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "kg-it-support-fresh-auto-stg")
BQ_DATASET_ID = "it_support_analytics"
GCS_BUCKET = "kg-it-support-bq-staging-stg"


def upload_to_gcs(local_file_path: str, bucket_name: str, blob_name: str = None) -> str:
    """
    Upload a file to Google Cloud Storage.
    
    Args:
        local_file_path: Path to local file
        bucket_name: GCS bucket name
        blob_name: Name for the blob in GCS (defaults to filename)
    
    Returns:
        GCS URI (gs://bucket/blob)
    """
    if blob_name is None:
        blob_name = os.path.basename(local_file_path)
    
    storage_client = storage.Client(project=GCP_PROJECT_ID)
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(blob_name)
    
    print(f"📤 Uploading {local_file_path} to gs://{bucket_name}/{blob_name}...")
    blob.upload_from_filename(local_file_path)
    print(f"✅ Upload complete")
    
    return f"gs://{bucket_name}/{blob_name}"


def load_from_gcs_to_bigquery(
    gcs_uri: str,
    table_id: str,
    source_format: str = "CSV",
    write_disposition: str = "WRITE_APPEND",
    autodetect: bool = False
) -> None:
    """
    Load data from GCS into BigQuery.
    
    Args:
        gcs_uri: GCS URI (gs://bucket/file)
        table_id: Target table name
        source_format: CSV, NEWLINE_DELIMITED_JSON, PARQUET, AVRO
        write_disposition: WRITE_APPEND, WRITE_TRUNCATE, WRITE_EMPTY
        autodetect: Auto-detect schema (use True if table doesn't exist yet)
    """
    bq_client = bigquery.Client(project=GCP_PROJECT_ID)
    table_ref = f"{GCP_PROJECT_ID}.{BQ_DATASET_ID}.{table_id}"
    
    job_config = bigquery.LoadJobConfig(
        source_format=getattr(bigquery.SourceFormat, source_format),
        write_disposition=getattr(bigquery.WriteDisposition, write_disposition),
        autodetect=autodetect,
    )
    
    # Special handling for CSV
    if source_format == "CSV":
        job_config.skip_leading_rows = 1  # Skip header row
    
    print(f"📊 Loading data from {gcs_uri} to {table_ref}...")
    load_job = bq_client.load_table_from_uri(
        gcs_uri,
        table_ref,
        job_config=job_config
    )
    
    # Wait for job to complete
    load_job.result()
    
    destination_table = bq_client.get_table(table_ref)
    print(f"✅ Loaded {destination_table.num_rows} rows into {table_ref}")


def main():
    parser = argparse.ArgumentParser(description="Load large datasets into BigQuery")
    parser.add_argument("--file", required=True, help="Path to local data file")
    parser.add_argument("--table", required=True, help="Target BigQuery table name")
    parser.add_argument(
        "--format",
        default="CSV",
        choices=["CSV", "NEWLINE_DELIMITED_JSON", "PARQUET", "AVRO"],
        help="Source data format"
    )
    parser.add_argument(
        "--mode",
        default="WRITE_APPEND",
        choices=["WRITE_APPEND", "WRITE_TRUNCATE", "WRITE_EMPTY"],
        help="Write mode: append, truncate, or empty-only"
    )
    parser.add_argument(
        "--autodetect",
        action="store_true",
        help="Auto-detect schema (use if table doesn't exist)"
    )
    
    args = parser.parse_args()
    
    if not os.path.exists(args.file):
        print(f"❌ File not found: {args.file}")
        return
    
    # Step 1: Upload to GCS
    gcs_uri = upload_to_gcs(args.file, GCS_BUCKET)
    
    # Step 2: Load from GCS to BigQuery
    load_from_gcs_to_bigquery(
        gcs_uri=gcs_uri,
        table_id=args.table,
        source_format=args.format,
        write_disposition=args.mode,
        autodetect=args.autodetect
    )
    
    print("🎉 Data loading complete!")


if __name__ == "__main__":
    main()
