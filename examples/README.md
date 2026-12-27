# Examples

- [`basic_usage.py`](basic_usage.py) — health check, feature status, token counting with `SimpleTokenCounter`, model info and performance stats.
- [`rate_limit_per_user.py`](rate_limit_per_user.py) — `SimpleRateLimiter` with two keys and a throttled request showing `retry_after_ms`.
- [`token_budget.py`](token_budget.py) — `SimpleTokenCounter` batch counting, dropping prompts over a budget and estimating input cost.
- [`connection_pool.py`](connection_pool.py) — `SimpleConnectionPool` get, health check, return and stats.
