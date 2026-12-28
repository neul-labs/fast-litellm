#!/usr/bin/env python3
"""Per-user rate limiting with SimpleRateLimiter."""

import fast_litellm


def main() -> None:
    limiter = fast_litellm.SimpleRateLimiter(requests_per_minute=1)

    # One key eventually hits the limit while the other stays available.
    throttled = None
    for _ in range(100):
        result = limiter.check("user_a")
        if not result["allowed"]:
            throttled = result
            break

    if throttled is None:
        raise RuntimeError("expected user_a to be throttled")

    print(f"user_a throttled: retry_after_ms={throttled.get('retry_after_ms', 0)}")
    other = limiter.check("user_b")
    print(f"user_b allowed: {other['allowed']} remaining={other['remaining_requests']}")


if __name__ == "__main__":
    main()
