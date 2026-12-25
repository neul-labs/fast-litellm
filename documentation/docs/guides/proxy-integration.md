# Proxy Integration

Fast LiteLLM accelerates LiteLLM through import-time monkeypatching. When running the LiteLLM proxy server, the key requirement is ensuring `fast_litellm` is imported **before** the proxy server loads `litellm`.

## Gunicorn

### Wrapper Module (Recommended)

The simplest approach is a two-line wrapper module combined with gunicorn's `--preload` flag.

**Create `app.py`:**

```python
import fast_litellm  # Apply acceleration before litellm loads
from litellm.proxy.proxy_server import app
```

**Run with gunicorn:**

```bash
gunicorn app:app --preload -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:4000
```

The `--preload` flag loads the app in the master process before forking workers. This means:

- Fast LiteLLM patches LiteLLM once in the master process
- All workers inherit the accelerated components
- No redundant patching overhead per worker

### Gunicorn Config File

For more control, use a gunicorn configuration file.

**Create `gunicorn_conf.py`:**

```python
import fast_litellm  # Applied before workers fork

# Server socket
bind = "0.0.0.0:4000"

# Worker processes
workers = 4
worker_class = "uvicorn.workers.UvicornWorker"

# Timeouts
timeout = 120
keepalive = 5

# Logging
accesslog = "-"
errorlog = "-"
loglevel = "info"

def on_starting(server):
    """Called before the master process is initialized."""
    print("Fast LiteLLM acceleration enabled")

def post_fork(server, worker):
    """Called after a worker has been forked."""
    import fast_litellm
    if fast_litellm.RUST_ACCELERATION_AVAILABLE:
        print(f"Worker {worker.pid}: Rust acceleration active")
```

**Run with:**

```bash
gunicorn litellm.proxy.proxy_server:app -c gunicorn_conf.py
```

### Wrapper with Feature Settings

For production, the wrapper module can also set the feature flags before `fast_litellm` loads and log the acceleration status when the proxy starts.

**Create `proxy_app.py`:**

```python
"""
Fast LiteLLM accelerated proxy server.

Usage:
    gunicorn proxy_app:app -c gunicorn_conf.py
"""
import os

# Configure features before import
os.environ.setdefault("FAST_LITELLM_RUST_ROUTING", "enabled")
os.environ.setdefault("FAST_LITELLM_RUST_RATE_LIMITING", "enabled")
os.environ.setdefault("FAST_LITELLM_RUST_CONNECTION_POOLING", "enabled")

# Apply acceleration
import fast_litellm

# Import the proxy app
from litellm.proxy.proxy_server import app


# Optional: log the acceleration status at startup
@app.on_event("startup")
async def log_acceleration_status():
    print(f"Rust available: {fast_litellm.RUST_ACCELERATION_AVAILABLE}")
    print(f"Health: {fast_litellm.health_check()}")
```

## Docker

**Dockerfile:**

```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY gunicorn_conf.py .

EXPOSE 4000

CMD ["gunicorn", "app:app", "-c", "gunicorn_conf.py"]
```

**requirements.txt:**

```
fast-litellm
litellm
gunicorn
uvicorn
```

**docker-compose.yml:**

```yaml
version: '3.8'

services:
  litellm-proxy:
    build: .
    ports:
      - "4000:4000"
    environment:
      - FAST_LITELLM_RUST_ROUTING=enabled
      - FAST_LITELLM_RUST_RATE_LIMITING=enabled
      - LITELLM_MASTER_KEY=${LITELLM_MASTER_KEY}
    volumes:
      - ./litellm_config.yaml:/app/litellm_config.yaml
    command: >
      gunicorn app:app
      --preload
      -w 4
      -k uvicorn.workers.UvicornWorker
      -b 0.0.0.0:4000
```

## systemd

Create `/etc/systemd/system/litellm-proxy.service`:

```ini
[Unit]
Description=LiteLLM Proxy with Fast LiteLLM Acceleration
After=network.target

[Service]
Type=notify
User=litellm
Group=litellm
WorkingDirectory=/opt/litellm
Environment="PATH=/opt/litellm/venv/bin"
Environment="FAST_LITELLM_RUST_ROUTING=enabled"
Environment="FAST_LITELLM_RUST_RATE_LIMITING=enabled"
ExecStart=/opt/litellm/venv/bin/gunicorn app:app \
    --preload \
    -w 4 \
    -k uvicorn.workers.UvicornWorker \
    -b 0.0.0.0:4000
ExecReload=/bin/kill -s HUP $MAINPID
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Then:

```bash
sudo systemctl daemon-reload
sudo systemctl enable litellm-proxy
sudo systemctl start litellm-proxy
```

## Kubernetes

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: litellm-proxy
spec:
  replicas: 3
  selector:
    matchLabels:
      app: litellm-proxy
  template:
    metadata:
      labels:
        app: litellm-proxy
    spec:
      containers:
      - name: litellm-proxy
        image: your-registry/litellm-proxy:latest
        ports:
        - containerPort: 4000
        env:
        - name: FAST_LITELLM_RUST_ROUTING
          value: "enabled"
        - name: FAST_LITELLM_RUST_RATE_LIMITING
          value: "enabled"
        - name: LITELLM_MASTER_KEY
          valueFrom:
            secretKeyRef:
              name: litellm-secrets
              key: master-key
        resources:
          requests:
            memory: "512Mi"
            cpu: "500m"
          limits:
            memory: "2Gi"
            cpu: "2000m"
        readinessProbe:
          httpGet:
            path: /health
            port: 4000
          initialDelaySeconds: 10
          periodSeconds: 5
        livenessProbe:
          httpGet:
            path: /health
            port: 4000
          initialDelaySeconds: 30
          periodSeconds: 10
---
apiVersion: v1
kind: Service
metadata:
  name: litellm-proxy
spec:
  selector:
    app: litellm-proxy
  ports:
  - port: 4000
    targetPort: 4000
  type: ClusterIP
```

## Verifying Acceleration

Add a custom health endpoint to confirm acceleration is active in each worker:

```python
import fast_litellm
from litellm.proxy.proxy_server import app

@app.get("/acceleration/health")
async def acceleration_health():
    return fast_litellm.health_check()

@app.get("/acceleration/stats")
async def acceleration_stats():
    return fast_litellm.get_performance_stats()
```

Then:

```bash
curl http://localhost:4000/acceleration/health
curl http://localhost:4000/acceleration/stats
```

## Worker Count

For CPU-bound workloads (token counting, routing):

```bash
workers = (2 * CPU_CORES) + 1
```

For I/O-bound workloads (API calls):

```bash
workers = (4 * CPU_CORES)
```

To cap the worker count by available memory in `gunicorn_conf.py`:

```python
import os

# About 0.5 GB per worker, and at most 2 * CPU_CORES + 1 workers
total_memory_gb = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (1024**3)
workers = min(int(total_memory_gb / 0.5), os.cpu_count() * 2 + 1)
```

See [Performance Tuning](performance.md) for the memory use of each component.

## Common Issues

### Acceleration Not Applied

If `RUST_ACCELERATION_AVAILABLE` is `False`:

1. Ensure `fast_litellm` is imported before `litellm`.
2. Use `--preload` with gunicorn so patches apply once in the master.
3. Verify the Rust extension is installed: `python -c "import fast_litellm._rust"`.

### Worker Isolation

If different workers report different acceleration status, you forgot `--preload`. Always preload so all workers inherit the same patched modules.

### Import Order

If you see patching warnings or acceleration is missing, `litellm` was imported before `fast_litellm`. Use the wrapper module above, which imports `fast_litellm` first.

### Slower Than Expected

1. Check that the feature flags are enabled: `fast_litellm.get_feature_status()`.
2. Review the performance stats: `fast_litellm.get_performance_stats()`.
3. Make sure the Rust components are used, not the Python fallbacks.

## Next Steps

- [Configuration](configuration.md) - Feature flags and environment variables
- [Monitoring](monitoring.md) - Health checks, metrics, and alerts
- [Troubleshooting](troubleshooting.md) - Diagnose common runtime issues
