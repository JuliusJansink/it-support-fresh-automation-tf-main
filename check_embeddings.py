"""
Quick check for embeddings in BigQuery
"""
from google.cloud import bigquery

PROJECT_ID = "kg-it-support-fresh-auto-stg"
DATASET_ID = "freshservice_analytics"

client = bigquery.Client(project=PROJECT_ID)

# Check total embeddings
query = f"""
SELECT 
    COUNT(*) as total_embeddings,
    COUNT(DISTINCT ticket_id) as unique_tickets,
    COUNTIF(LOWER(status) IN ('closed', 'resolved')) as closed_resolved,
    COUNTIF(all_notes IS NOT NULL AND LENGTH(all_notes) > 50) as with_notes
FROM `{PROJECT_ID}.{DATASET_ID}.ticket_embeddings`
"""

print("Checking embeddings...\n")
result = list(client.query(query).result())[0]

print(f"Total embeddings: {result.total_embeddings:,}")
print(f"Unique tickets: {result.unique_tickets:,}")
print(f"Closed/Resolved: {result.closed_resolved:,}")
print(f"With notes (>50 chars): {result.with_notes:,}")

if result.total_embeddings == 0:
    print("\n❌ No embeddings found! Run the embeddings job first.")
elif result.with_notes == 0:
    print("\n⚠️ No tickets with notes found! AI solution won't have examples.")
else:
    print(f"\n✅ {result.with_notes:,} tickets available for similarity search")
