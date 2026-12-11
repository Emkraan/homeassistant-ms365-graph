"""Constants for the Microsoft 365 (Graph, app-only) integration."""

from datetime import timedelta

DOMAIN = "ms365_graph"

CONF_TENANT_ID = "tenant_id"
CONF_CLIENT_ID = "client_id"
CONF_CLIENT_SECRET = "client_secret"
CONF_MAILBOXES = "mailboxes"
CONF_TODO_USERS = "todo_users"

GRAPH_URL = "https://graph.microsoft.com/v1.0"
LOGIN_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
SCOPE = "https://graph.microsoft.com/.default"

SCAN_INTERVAL = timedelta(minutes=15)
LOOKAHEAD_DAYS = 14
MAX_RETRIES = 4
