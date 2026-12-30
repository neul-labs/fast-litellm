# Configuration

Fast LiteLLM works with zero configuration, but provides extensive options for fine-tuning behavior.

## Environment Variables

Every environment variable the package reads at runtime is listed below.
When both a `FAST_LITELLM_*` variable and its legacy alias are set, the
`FAST_LITELLM_*` value wins; using only the legacy alias logs a deprecation
warning once per variable.

| Variable | Accepted values | Default | What it does | Legacy alias |
|----------|-----------------|---------|--------------|--------------|
| `FAST_LITELLM_ENABLED` | `false`, `0` or `disabled` (case-insensitive) disables every feature; any other value leaves the per-feature defaults in place | Unset | Global switch for all features | None |
| `FAST_LITELLM_DISABLE_ALL` | `true` (case-insensitive) disables every feature | Unset | Global kill switch for all features | `LITELLM_RUST_DISABLE_ALL` |
| `FAST_LITELLM_FEATURE_CONFIG` | Path to a JSON file | Unset | Loads feature states and rollout percentages from the named JSON configuration file (see below) | `LITELLM_RUST_FEATURE_CONFIG` |
| `FAST_LITELLM_ALERT_FILE` | Path to a file inside the installed `fast_litellm` package directory; paths outside it are refused with a warning | Unset | Appends performance alerts as JSON lines to the named file | `LITELLM_RUST_ALERT_FILE` |
| `LITELLM_ROLLOUT_SECRET` | Any string; keep it secret | Unset (a fallback hash is used) | Keys the HMAC that buckets a request ID into a canary, rollout or shadow percentage, so the bucket cannot be gamed | None |
| `FAST_LITELLM_RUST_ROUTING` | Feature flag values (see below) | `false` | Feature flag for Rust routing. It remains accepted and appears in feature status, but does not change LiteLLM routing or enable a Router replacement; Rust `AdvancedRouter` is a standalone API whose selector does not preserve LiteLLM's alias and weighted-selection behavior | `LITELLM_RUST_RUST_ROUTING` |
| `FAST_LITELLM_RUST_TOKEN_COUNTING` | Feature flag values (see below) | `false` | Feature flag for Rust token counting. It no longer replaces `litellm.token_counter`; count plain text with `fast_litellm.SimpleTokenCounter` directly | `LITELLM_RUST_RUST_TOKEN_COUNTING` |
| `FAST_LITELLM_RUST_RATE_LIMITING` | Feature flag values (see below) | `true` | Feature flag for Rust rate limiting | `LITELLM_RUST_RUST_RATE_LIMITING` |
| `FAST_LITELLM_RUST_CONNECTION_POOLING` | Feature flag values (see below) | `rollout:50` | Feature flag for Rust connection pooling | `LITELLM_RUST_RUST_CONNECTION_POOLING` |
| `FAST_LITELLM_BATCH_TOKEN_COUNTING` | Feature flag values (see below) | `canary:10` | Feature flag for batch token counting; depends on `FAST_LITELLM_RUST_TOKEN_COUNTING` | `LITELLM_RUST_BATCH_TOKEN_COUNTING` |
| `FAST_LITELLM_ASYNC_ROUTING` | Feature flag values (see below) | `shadow:5` | Feature flag for async routing; depends on `FAST_LITELLM_RUST_ROUTING` | `LITELLM_RUST_ASYNC_ROUTING` |
| `FAST_LITELLM_PERFORMANCE_MONITORING` | Feature flag values (see below) | `true` | Feature flag for performance monitoring | `LITELLM_RUST_PERFORMANCE_MONITORING` |

For example, to disable specific features:

```bash
export FAST_LITELLM_RUST_RATE_LIMITING=false
export FAST_LITELLM_RUST_CONNECTION_POOLING=false
```

### Accepted Flag Values

Feature flags accept the values below. Canary and rollout percentages gate the
flag where the corresponding implementation checks it. These values do not by
themselves connect a component to LiteLLM or route LiteLLM traffic. In
particular, `FAST_LITELLM_RUST_ROUTING` only affects feature status; LiteLLM's
`Router` remains unchanged.

| Value | Effect |
|-------|--------|
| `true` / `enabled` | Enable the feature for 100% of eligible calls |
| `false` / `disabled` | Disable the feature |
| `canary:<pct>` | Set the canary percentage for the feature |
| `rollout:<pct>` | Set the gradual rollout percentage for the feature |
| `shadow` | Set shadow mode to 100%; collect metrics without changing behavior |
| `shadow:<pct>` | Set the shadow percentage |

Percentages are clamped to 0-100.
## Configuration File

Create a JSON configuration file for complex setups:

```json
{
  "features": {
    "rust_token_counting": {
      "enabled": true,
      "rollout_percentage": 100
    },
    "rust_rate_limiting": {
      "enabled": true,
      "rollout_percentage": 100,
      "config": {
        "requests_per_minute": 100,
        "burst_size": 10
      }
    },
    "rust_connection_pool": {
      "enabled": true,
      "rollout_percentage": 100,
      "config": {
        "max_connections_per_endpoint": 10,
        "idle_timeout_seconds": 300
      }
    }
  },
  "monitoring": {
    "enabled": true,
    "sample_rate": 0.1
  },
  "fallback": {
    "auto_disable_on_errors": true,
    "max_errors_before_disable": 10
  }
}
```

Load the configuration:

```bash
export FAST_LITELLM_FEATURE_CONFIG=/path/to/config.json
```

## Programmatic Configuration

Configure features at runtime:

```python
import fast_litellm

# Check current feature status
features = fast_litellm.get_feature_status()
print(features)

# Features are controlled via environment variables
# or configuration file - no runtime toggle API
```

## Rate Limiter Configuration

### Default Settings

```python
from fast_litellm import SimpleRateLimiter

# Default: 60 requests per minute
limiter = SimpleRateLimiter()

# Custom rate
limiter = SimpleRateLimiter(requests_per_minute=100)
```

### Per-Key Limits

Rate limits are applied per-key, allowing different limits for different users:

```python
from fast_litellm import SimpleRateLimiter

# Create limiters with different rates
standard_limiter = SimpleRateLimiter(requests_per_minute=60)
premium_limiter = SimpleRateLimiter(requests_per_minute=300)

def handle_request(user_type: str, user_id: str):
    if user_type == "premium":
        allowed = premium_limiter.is_allowed(user_id)
    else:
        allowed = standard_limiter.is_allowed(user_id)
    return allowed
```

## Connection Pool Configuration

### Pool Settings

```python
from fast_litellm import SimpleConnectionPool

# Default pool
pool = SimpleConnectionPool()

# Named pool
pool = SimpleConnectionPool(pool_name="openai_pool")
```

### Connection Cleanup

Configure automatic cleanup:

```python
import threading
import time
import fast_litellm

def cleanup_worker():
    while True:
        fast_litellm.cleanup_expired_connections()
        time.sleep(60)  # Run every minute

# Start background cleanup
thread = threading.Thread(target=cleanup_worker, daemon=True)
thread.start()
```

## Router Configuration

### Strategy Selection

```python
from fast_litellm import AdvancedRouter

# Available strategies
router_shuffle = AdvancedRouter(strategy="simple_shuffle")
router_busy = AdvancedRouter(strategy="least_busy")
router_latency = AdvancedRouter(strategy="latency_based")
router_cost = AdvancedRouter(strategy="cost_based")
```

## Monitoring Configuration

### Enable Performance Tracking

Performance tracking is enabled by default. Configure sampling:

```json
{
  "monitoring": {
    "enabled": true,
    "sample_rate": 0.1
  }
}
```

### Export Data

```python
import fast_litellm

# Export as JSON
json_data = fast_litellm.export_performance_data(format="json")

# Export as CSV
csv_data = fast_litellm.export_performance_data(format="csv")

# Export specific component
routing_data = fast_litellm.export_performance_data(
    component="routing",
    format="json"
)
```

## Error Handling Configuration

### Automatic Fallback

Configure automatic fallback behavior:

```json
{
  "fallback": {
    "auto_disable_on_errors": true,
    "max_errors_before_disable": 10
  }
}
```

### Reset Errors

```python
import fast_litellm

# Reset all error counts
fast_litellm.reset_errors()

# Reset specific feature
fast_litellm.reset_errors("rust_routing")
```

## Production Recommendations

### Recommended Configuration

```json
{
  "features": {
    "rust_token_counting": {
      "enabled": true,
      "rollout_percentage": 100
    },
    "rust_rate_limiting": {
      "enabled": true,
      "rollout_percentage": 100
    },
    "rust_connection_pool": {
      "enabled": true,
      "rollout_percentage": 100
    }
  },
  "monitoring": {
    "enabled": true,
    "sample_rate": 0.01
  },
  "fallback": {
    "auto_disable_on_errors": true,
    "max_errors_before_disable": 10
  }
}
```

### Gradual Rollout Strategy

1. **Start with a canary** for the feature you are evaluating.

2. **Monitor metrics** for errors and performance

3. **Increase rollout** gradually.

4. **Complete rollout** when confident.

## Next Steps

- [Performance Tuning](performance.md) - Optimize for your workload
- [Monitoring](monitoring.md) - Set up monitoring and alerting
