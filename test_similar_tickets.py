"""
Test script for the similar tickets service.
Tests the API endpoint that finds similar tickets using vector search.
"""

import requests
import json

# Configuration
SERVICE_URL = "https://similar-ticket-service-1062838716971.europe-west1.run.app"  # Update with your actual URL

def test_similar_tickets(ticket_id: str, description: str, all_notes: str = ""):
    """
    Test the similar tickets service with a sample ticket.
    
    Args:
        ticket_id: Ticket ID (e.g., "INC-15268" or 15268)
        description: Ticket description/issue
        all_notes: Optional additional notes
    """
    print("=" * 60)
    print("TESTING SIMILAR TICKETS SERVICE")
    print("=" * 60)
    
    payload = {
        "ticket_id": ticket_id,
        "description": description,
        "all_notes": all_notes
    }
    
    print(f"\n📤 Sending request:")
    print(f"   Ticket ID: {ticket_id}")
    print(f"   Description: {description[:100]}...")
    if all_notes:
        print(f"   Notes: {all_notes[:100]}...")
    
    try:
        response = requests.post(
            SERVICE_URL,
            json=payload,
            timeout=60
        )
        
        print(f"\n📥 Response Status: {response.status_code}")
        
        if response.status_code == 200:
            result = response.json()
            
            print("\n✅ SUCCESS!")
            print("\n" + "=" * 60)
            print("AI RESPONSE")
            print("=" * 60)
            print(result.get("gpt_response", "No response"))
            
            print("\n" + "=" * 60)
            print("FRESHSERVICE STATUS")
            print("=" * 60)
            print(result.get("freshservice_response", "No status"))
            
        else:
            print(f"\n❌ ERROR: {response.status_code}")
            print(f"Response: {response.text}")
            
    except Exception as e:
        print(f"\n❌ Exception: {e}")


def test_with_sample_tickets():
    """Run tests with sample ticket data."""
    
    print("\n🔬 Running test cases...\n")
    
    # Test 1: Login issue
    print("\n" + "=" * 60)
    print("TEST 1: Login Issue")
    print("=" * 60)
    test_similar_tickets(
        ticket_id="99999",
        description="Cannot login to DC3 webshop account. Password reset doesn't work.",
        all_notes="User says they've been locked out for 2 days"
    )
    
    input("\n\nPress Enter to continue to next test...")
    
    # Test 2: Email problem
    print("\n" + "=" * 60)
    print("TEST 2: Email Problem")
    print("=" * 60)
    test_similar_tickets(
        ticket_id="99998",
        description="Not receiving emails in Outlook. Can send but not receive.",
        all_notes=""
    )
    
    input("\n\nPress Enter to continue to next test...")
    
    # Test 3: VPN issue
    print("\n" + "=" * 60)
    print("TEST 3: VPN Issue")
    print("=" * 60)
    test_similar_tickets(
        ticket_id="99997",
        description="VPN connection keeps disconnecting every 5 minutes",
        all_notes="User is working from home"
    )


if __name__ == "__main__":
    print("\n🧪 Similar Tickets Service Test\n")
    
    choice = input("Choose test mode:\n1. Sample tests\n2. Custom ticket\n\nEnter choice (1 or 2): ").strip()
    
    if choice == "1":
        test_with_sample_tickets()
    elif choice == "2":
        ticket_id = input("\nEnter ticket ID: ").strip()
        description = input("Enter ticket description: ").strip()
        all_notes = input("Enter notes (optional, press Enter to skip): ").strip()
        
        test_similar_tickets(ticket_id, description, all_notes)
    else:
        print("Invalid choice!")
    
    print("\n\n✅ Testing complete!")
