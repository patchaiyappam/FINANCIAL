"""Overlap independent Supabase requests without multiplying process memory."""
worker_class = "gthread"
threads = 12
