#!/usr/bin/env python3
"""
Fetch emails from Runbox based on DATE, not UID or arbitrary counts.
"""

import imaplib
import email
import sys
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

IMAP_SERVER = "mail.runbox.com"
IMAP_PORT = 993
USERNAME = "rreck"
PASSWORD = "runb0xsecret1!"

def connect_imap():
    """Connect to Runbox."""
    print(f"Connecting to {IMAP_SERVER}...")
    conn = imaplib.IMAP4_SSL(IMAP_SERVER, IMAP_PORT)
    conn.login(USERNAME, PASSWORD)
    print("✓ IMAP connected")
    return conn

def get_last_email_date():
    """Get the last email date from database."""
    import subprocess
    result = subprocess.run([
        'ssh', 'rreck@192.168.206.8',
        'docker exec postgres-pgvector psql -U postgres -d crewai_imap -t -c "SELECT MAX(date_sent) FROM emails WHERE date_sent IS NOT NULL;"'
    ], capture_output=True, text=True)

    date_str = result.stdout.strip()
    if date_str:
        # Parse the date
        last_date = datetime.fromisoformat(date_str.replace('+00', '+00:00'))
        return last_date
    return None

def extract_data(msg, raw, seq):
    """Extract email data."""
    body_text = ""
    body_html = ""

    if msg.is_multipart():
        for part in msg.walk():
            try:
                ct = part.get_content_type()
                if ct == "text/plain":
                    body_text = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                elif ct == "text/html":
                    body_html = part.get_payload(decode=True).decode('utf-8', errors='ignore')
            except:
                pass
    else:
        try:
            ct = msg.get_content_type()
            if ct == "text/plain":
                body_text = msg.get_payload(decode=True).decode('utf-8', errors='ignore')
            elif ct == "text/html":
                body_html = msg.get_payload(decode=True).decode('utf-8', errors='ignore')
        except:
            pass

    # Truncate if too long
    if len(body_text) > 50000:
        body_text = body_text[:50000]
    if len(body_html) > 100000:
        body_html = body_html[:100000]

    date_sent = None
    if msg.get("Date"):
        try:
            date_sent = parsedate_to_datetime(msg.get("Date"))
            if date_sent and not date_sent.tzinfo:
                date_sent = date_sent.replace(tzinfo=timezone.utc)
        except:
            pass

    has_att = False
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_disposition() == 'attachment':
                has_att = True
                break

    return {
        'seq': seq,
        'folder': 'INBOX',
        'msg_id': str(msg.get("Message-ID", ""))[:500],
        'subject': str(msg.get("Subject", ""))[:500],
        'sender': str(msg.get("From", ""))[:500],
        'to': str(msg.get("To", ""))[:500],
        'date_sent': date_sent,
        'date_rcv': datetime.now(timezone.utc),
        'size': len(raw),
        'body_text': body_text,
        'body_html': body_html,
        'has_att': has_att
    }

def write_sql_file(data_list, filename="emails_to_insert.sql"):
    """Write SQL file for insertion with duplicate checking."""
    with open(filename, 'w') as f:
        for data in data_list:
            # Escape single quotes in data
            sender_esc = data['sender'].replace("'", "''")
            msg_id_esc = data['msg_id'].replace("'", "''")
            subject_esc = data['subject'].replace("'", "''")
            to_esc = data['to'].replace("'", "''")
            body_text_esc = data['body_text'].replace("'", "''")
            body_html_esc = data['body_html'].replace("'", "''")

            # Check for duplicate based on sender + date_sent
            f.write(f"""
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM emails
        WHERE sender = '{sender_esc}'
        AND date_sent = {f"'{data['date_sent']}'" if data['date_sent'] else 'NULL'}
    ) THEN
        INSERT INTO emails (uid, folder_name, message_id, subject, sender, recipients,
                           date_sent, date_received, body_text, body_html, has_attachments, size_bytes)
        VALUES (
            {data['seq']},
            'INBOX',
            '{msg_id_esc}',
            '{subject_esc}',
            '{sender_esc}',
            '{to_esc}',
            {f"'{data['date_sent']}'" if data['date_sent'] else 'NULL'},
            '{data['date_rcv']}',
            '{body_text_esc}',
            '{body_html_esc}',
            {data['has_att']},
            {data['size']}
        );
    END IF;
END $$;

""")

    print(f"✓ Wrote {len(data_list)} INSERTs to {filename}")

def main():
    print("Fetching emails by DATE...\n")

    # Get last email date from database
    last_date = get_last_email_date()
    if last_date:
        print(f"Last email in DB: {last_date}")
        # Search for emails SINCE that date
        since_date = last_date.strftime("%d-%b-%Y")
        print(f"Searching for emails SINCE {since_date}\n")
    else:
        print("No emails in database, fetching last 7 days")
        since_date = (datetime.now() - timedelta(days=7)).strftime("%d-%b-%Y")

    imap = connect_imap()
    imap.select('INBOX')

    # Search by DATE (not UID)
    typ, data = imap.search(None, f'SINCE {since_date}')
    if typ != 'OK':
        print("✗ Search failed")
        return

    msgs = data[0].split()
    print(f"✓ Found {len(msgs)} messages since {since_date}")

    if len(msgs) == 0:
        print("No new emails to fetch")
        imap.logout()
        return

    print(f"Fetching {len(msgs)} emails...\n")

    email_data = []
    errors = 0

    for i, seq in enumerate(msgs, 1):
        try:
            typ, md = imap.fetch(seq, '(BODY.PEEK[])')
            if typ != 'OK' or not md[0]:
                continue

            raw = md[0][1]
            msg = email.message_from_bytes(raw)
            edata = extract_data(msg, raw, int(seq))
            email_data.append(edata)

            if i % 10 == 0:
                print(f"✓ {i}/{len(msgs)} fetched...")

        except Exception as e:
            errors += 1
            print(f"✗ Error {i}: {e}")

    imap.logout()

    if email_data:
        write_sql_file(email_data)
        print(f"\n=== Summary ===")
        print(f"Fetched: {len(email_data)} emails")
        print(f"Errors: {errors}")
        print(f"\nUploading to database...")

        import subprocess
        subprocess.run(['scp', 'emails_to_insert.sql', 'rreck@192.168.206.8:/tmp/'])
        result = subprocess.run([
            'ssh', 'rreck@192.168.206.8',
            'docker exec -i postgres-pgvector psql -U postgres -d crewai_imap < /tmp/emails_to_insert.sql 2>&1 | tail -10'
        ], capture_output=True, text=True)
        print(result.stdout)
        print("\n✓ Done!")

if __name__ == "__main__":
    main()
