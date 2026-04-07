-- Drop unused Gmail sync tables
-- The Gmail sync feature has been removed from the dashboard.

DROP TABLE IF EXISTS gmail_processed_messages;
DROP TABLE IF EXISTS gmail_sync_state;
