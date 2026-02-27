"""
Test script to verify embeddings generation and vector search functionality.
"""

from google.cloud import bigquery
import os

# Configuration
PROJECT_ID = "kg-it-support-fresh-auto-stg"
DATASET_ID = "freshservice_analytics"

def check_embeddings_count():
    """Check how many embeddings have been generated."""
    client = bigquery.Client(project=PROJECT_ID)
    
    query = f"""
    SELECT 
        COUNT(*) as total_embeddings,
        COUNT(DISTINCT ticket_id) as unique_tickets,
        MIN(embedding_generated_at) as first_generated,
        MAX(embedding_generated_at) as last_generated
    FROM `{PROJECT_ID}.{DATASET_ID}.ticket_embeddings`
    """
    
    print("=" * 60)
    print("EMBEDDINGS SUMMARY")
    print("=" * 60)
    
    results = client.query(query).result()
    
    for row in results:
        print(f"\nTotal embeddings: {row.total_embeddings:,}")
        print(f"Unique tickets: {row.unique_tickets:,}")
        print(f"First generated: {row.first_generated}")
        print(f"Last generated: {row.last_generated}")
    
    return row.total_embeddings if row.total_embeddings else 0


def show_sample_embeddings():
    """Show a few sample embeddings."""
    client = bigquery.Client(project=PROJECT_ID)
    
    query = f"""
    SELECT 
        ticket_id,
        subject,
        LEFT(description, 100) as description_preview,
        ARRAY_LENGTH(embedding) as embedding_length,
        status,
        priority
    FROM `{PROJECT_ID}.{DATASET_ID}.ticket_embeddings`
    LIMIT 5
    """
    
    print("\n" + "=" * 60)
    print("SAMPLE EMBEDDINGS")
    print("=" * 60)
    
    results = client.query(query).result()
    
    for row in results:
        print(f"\nTicket ID: {row.ticket_id}")
        print(f"Subject: {row.subject}")
        print(f"Description: {row.description_preview}...")
        print(f"Embedding length: {row.embedding_length}")
        print(f"Status: {row.status}, Priority: {row.priority}")


def test_vector_search(ticket_id: int = None):
    """Test vector search to find similar tickets."""
    client = bigquery.Client(project=PROJECT_ID)
    
    # Get a sample ticket to search with
    if not ticket_id:
        sample_query = f"""
        SELECT ticket_id, subject, description
        FROM `{PROJECT_ID}.{DATASET_ID}.ticket_embeddings`
        LIMIT 1
        """
        result = list(client.query(sample_query).result())
        if not result:
            print("\nNo embeddings found to test with!")
            return
        
        ticket_id = result[0].ticket_id
        subject = result[0].subject
        description = result[0].description
    else:
        # Get the ticket details
        detail_query = f"""
        SELECT ticket_id, subject, description
        FROM `{PROJECT_ID}.{DATASET_ID}.ticket_embeddings`
        WHERE ticket_id = {ticket_id}
        """
        result = list(client.query(detail_query).result())
        if not result:
            print(f"\nTicket {ticket_id} not found!")
            return
        subject = result[0].subject
        description = result[0].description
    
    print("\n" + "=" * 60)
    print("VECTOR SEARCH TEST")
    print("=" * 60)
    print(f"\nSearching for tickets similar to:")
    print(f"Ticket ID: {ticket_id}")
    print(f"Subject: {subject}")
    print(f"Description: {description[:100]}...")
    
    # Vector search query
    search_query = f"""
    SELECT 
        base.ticket_id,
        query.ticket_id as query_ticket_id,
        distance
    FROM VECTOR_SEARCH(
        TABLE `{PROJECT_ID}.{DATASET_ID}.ticket_embeddings`,
        'embedding',
        (SELECT embedding FROM `{PROJECT_ID}.{DATASET_ID}.ticket_embeddings` WHERE ticket_id = {ticket_id}),
        top_k => 5,
        distance_type => 'COSINE'
    )
    """
    
    print("\n\nTop 5 similar tickets:")
    print("-" * 60)
    
    results = client.query(search_query).result()
    
    for i, row in enumerate(results, 1):
        # Get ticket details
        detail_query = f"""
        SELECT subject, description, status, priority
        FROM `{PROJECT_ID}.{DATASET_ID}.ticket_embeddings`
        WHERE ticket_id = {row.ticket_id}
        """
        details = list(client.query(detail_query).result())[0]
        
        print(f"\n{i}. Ticket ID: {row.ticket_id}")
        print(f"   Distance: {row.distance:.4f}")
        print(f"   Subject: {details.subject}")
        print(f"   Status: {details.status}, Priority: {details.priority}")
        print(f"   Description: {details.description[:80]}...")


def main():
    print("\n🔍 Testing Vector Search System\n")
    
    # Check embeddings count
    count = check_embeddings_count()
    
    if count == 0:
        print("\n❌ No embeddings found! Run the embedding generation job first.")
        return
    
    # Show samples
    show_sample_embeddings()
    
    # Test vector search
    test_vector_search()
    
    print("\n\n✅ Testing complete!")


if __name__ == "__main__":
    main()
