#!/usr/bin/env python3
"""Per-user rate limiting with SimpleRateLimiter."""

import fast_litellm


def main() -> None:
    limiter = fast_litellm._rust.SimpleRateLimiter(requests_per_minute=1)

    for key, label in (("user-a", "user A"), ("user-b", "user B")):
        print(f"{label}:")
        for attempt in range(1, 22):
            result = limiter.check(key)
            if not result["allowed"]:
                print(f"  request {attempt}: throttled, retry after {result.get('retry_after_ms')}ms")
                break
        else:
            print("  no throttle seen")


if __name__ == "__main__":
    main()
