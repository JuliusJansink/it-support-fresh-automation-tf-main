import requests
import time

API_KEY = "paBHuj89X7mb6uR80b3U"
DOMAIN = "kramp.freshservice.com"
VERIFY_SSL = False  # or path to corporate CA certificate
MAX_RETRIES = 5  # retries on 429 errors

import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def fetch_ticket_with_notes(ticket_id):
    """
    Fetch a single ticket with all its notes and print/export to CSV.
    
    Args:
        ticket_id: The Freshservice ticket ID (int)
    
    Returns:
        dict: Ticket data with notes
    """
    # Retry logic for fetching ticket
    delay = 1
    r = None
    
    for attempt in range(MAX_RETRIES):
        url = f"https://{DOMAIN}/api/v2/tickets/{ticket_id}"
        r = requests.get(url, auth=(API_KEY, "X"), verify=VERIFY_SSL)
        
        if r.status_code == 200:
            break
        elif r.status_code == 429:
            print(f"Rate limit hit for ticket {ticket_id}, retrying in {delay}s...")
            time.sleep(delay)
            delay *= 2
        else:
            print(f"Error fetching ticket {ticket_id}: {r.status_code}")
            return None
    
    if r.status_code != 200:
        print(f"Failed to fetch ticket {ticket_id} after {MAX_RETRIES} retries")
        return None
    
    ticket = r.json().get("ticket")
    
    # Get notes with retry logic
    notes = []
    delay = 1
    for attempt in range(MAX_RETRIES):
        notes_response = requests.get(f"https://{DOMAIN}/api/v2/tickets/{ticket_id}/conversations",
                                      auth=(API_KEY, "X"), verify=VERIFY_SSL)
        if notes_response.status_code == 200:
            notes = [n["body_text"].replace("\n", " ").strip() for n in notes_response.json().get("conversations", [])]
            break
        elif notes_response.status_code == 429:
            print(f"Rate limit hit for notes, retrying in {delay}s...")
            time.sleep(delay)
            delay *= 2
        else:
            print(f"Error fetching notes for ticket {ticket_id}: {notes_response.status_code}")
            break
    
    # 🔹 Print ticket information
    print(f"\n{'='*80}")
    print(f"TICKET ID: {ticket['id']}")
    print(f"SUBJECT: {ticket.get('subject', '')}")
    print(f"{'='*80}")
    print(f"\nDESCRIPTION:\n{ticket.get('description_text', '')}")
    print(f"\n{'='*80}")
    print(f"NOTES ({len(notes)} total):")
    print(f"{'='*80}\n")
    
    for i, note in enumerate(notes, 1):
        print(f"--- NOTE {i} ---")
        print(note)
        print()
    
    print(f"\n✅ Ticket {ticket_id} fetched with {len(notes)} notes!")
    
    return {
        "ticket_id": ticket['id'],
        "subject": ticket.get('subject', ''),
        "description": ticket.get('description_text', ''),
        "notes": notes
    }


if __name__ == "__main__":
    # Example usage
    result = fetch_ticket_with_notes(176660)
    
    if result:
        print(f"\nSuccessfully fetched ticket {result['ticket_id']}")
        print(f"Total notes: {len(result['notes'])}")
