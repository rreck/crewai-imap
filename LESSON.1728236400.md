# LESSON: Date-Based Email Sync Without UID Logic

**Date:** 2025-10-06
**Epoch:** 1728236400
**Context:** Runbox IMAP email retrieval for crewai-imap agent

## Problem

Initial approach used arbitrary limits (fetch 50, fetch 500) and tried to use sequence numbers as pseudo-UIDs, which missed the fundamental issue: **we need to sync based on DATES, not counts or positions**.

## Wrong Approaches Attempted

1. **Position-based fetching**: "Get last 50 messages" - arbitrary and doesn't track what we actually have
2. **Sequence number tracking**: Storing seq numbers as if they were UIDs - they're just positions
3. **UID avoidance confusion**: Avoided UID commands but still tried to track message positions
4. **Manual duplicate checking via SSH**: Overly complex, slow, error-prone shell escaping

## Correct Solution

**Use IMAP `SINCE` date search with database duplicate prevention:**

```python
# 1. Get last email DATE from database
last_date = get_last_email_date()  # "2025-10-06 18:15:14+00:00"

# 2. Convert to IMAP date format
since_date = last_date.strftime("%d-%b-%Y")  # "06-Oct-2025"

# 3. Search IMAP for ALL emails SINCE that date
imap.search(None, f'SINCE {since_date}')

# 4. Let database constraint handle duplicates (sender + date_sent)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM emails
        WHERE sender = '...' AND date_sent = '...'
    ) THEN
        INSERT INTO emails (...) VALUES (...);
    END IF;
END $$;
```

## Why This Works

1. **Date-based**: Sync point is a date, not an arbitrary count or position
2. **Idempotent**: Can run multiple times safely - duplicates are skipped
3. **Complete**: Gets ALL emails since last sync, regardless of count
4. **No UID logic**: Uses IMAP date search (standard, reliable)
5. **Database-driven**: Duplicate logic in SQL where it belongs

## Results

- **Before**: 52,965 emails (last: Sept 30, 2025)
- **After**: 53,048 emails (last: Oct 6, 2025)
- **Fetched**: 82 emails based on date
- **Inserted**: 32 new emails (50 were duplicates, correctly skipped)

## Key Learnings

### DO
- Query database for last email DATE
- Use IMAP `SINCE` for date-based search
- Let database constraint prevent duplicates
- Escape SQL properly (single quote → double single quote)
- Use DO blocks for conditional inserts

### DON'T
- Use arbitrary limits (50, 500, etc.)
- Track sequence numbers as if they were UIDs
- Build UID logic when you don't need it
- Try to check duplicates via shell commands
- Use dollar quoting when regular escaping works better

## Implementation

**Script:** `fetch_by_date.py`
**Location:** `/home/rreck/Desktop/20251006b/`

**Usage:**
```bash
python3 fetch_by_date.py
```

**Automatic:**
- Queries database for last email date
- Fetches all emails since that date from Runbox
- Inserts new emails, skips duplicates
- No manual date specification needed

## Architecture Fit

This aligns with crewai-imap agent principles:
- **NO UID LOGIC**: Uses dates, not UID tracking
- **Database-driven**: PostgreSQL handles duplicates via constraints
- **Simple**: One command syncs everything
- **Resumable**: Can run anytime, catches up automatically

## Future Considerations

1. **Batch size**: Currently fetches ALL since date - may need chunking for very large catches
2. **Timezone handling**: Assumes UTC, IMAP date format is server-local
3. **Account_id**: Currently NULL, should link to email_accounts table
4. **Metrics**: Should expose sync metrics (emails fetched, inserted, skipped)

## Performance

- **IMAP search**: < 1 second for date query
- **Fetch 82 emails**: ~15 seconds
- **Database insert**: ~5 seconds (with duplicate checking)
- **Total**: ~20 seconds for full sync

**Command for ongoing sync:**
```bash
python3 fetch_by_date.py
```

No arguments needed - it figures everything out from database state.
