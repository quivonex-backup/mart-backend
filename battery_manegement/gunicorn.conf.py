"""Gunicorn settings for production. Everything can be overridden by env vars.

Start with:  gunicorn -c gunicorn.conf.py battery_manegement.wsgi:application

Sizing rule: MySQL connections in use ~= servers x workers x threads (each
thread can hold one connection while CONN_MAX_AGE > 0). Keep that below the
MySQL ``max_connections`` (minus headroom for cron/admin tools).
"""
import multiprocessing
import os

bind = os.getenv("GUNICORN_BIND", "0.0.0.0:8000")

# gthread: a worker serves several requests at once, so slow upstream calls
# (Shiprocket, Razorpay, WhatsApp, Gemini) do not block the whole worker.
worker_class = "gthread"
workers = int(os.getenv("WEB_CONCURRENCY", min(multiprocessing.cpu_count() * 2 + 1, 8)))
threads = int(os.getenv("GUNICORN_THREADS", "4"))

# AI image generation is synchronous and can run for a minute or more.
timeout = int(os.getenv("GUNICORN_TIMEOUT", "120"))
graceful_timeout = int(os.getenv("GUNICORN_GRACEFUL_TIMEOUT", "30"))
# Keep-alive slightly above the load balancer's idle timeout avoids 502s.
keepalive = int(os.getenv("GUNICORN_KEEPALIVE", "5"))

# Recycle workers periodically to bound memory growth.
max_requests = int(os.getenv("GUNICORN_MAX_REQUESTS", "1000"))
max_requests_jitter = int(os.getenv("GUNICORN_MAX_REQUESTS_JITTER", "100"))

# Heartbeat files in RAM (avoids false timeouts on slow/overlay disks).
if os.path.isdir("/dev/shm"):
    worker_tmp_dir = "/dev/shm"

accesslog = "-"
errorlog = "-"
loglevel = os.getenv("LOG_LEVEL", "info").lower()
