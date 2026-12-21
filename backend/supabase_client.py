import os
import httpx
from supabase import create_client, Client, ClientOptions
from dotenv import load_dotenv

load_dotenv()

url = os.environ.get("SUPABASE_URL", "")
key = os.environ.get("SUPABASE_SERVICE_KEY", "")

if not url or not key:
    raise ValueError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in environment variables")

# Separate simultaneous requests onto pooled HTTP/1.1 connections. Sharing a
# multiplexed HTTP/2 socket caused concurrent auth reads to fail on Windows.
options = ClientOptions(
    httpx_client=httpx.Client(http2=False, timeout=30.0),
    persist_session=False,
    auto_refresh_token=False,
)
supabase: Client = create_client(url, key, options=options)
