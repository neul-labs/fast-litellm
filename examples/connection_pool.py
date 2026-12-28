#!/usr/bin/env python3
"""Get, return and inspect connections in SimpleConnectionPool."""

import fast_litellm


def main() -> None:
    pool = fast_litellm.SimpleConnectionPool()

    first = pool.get_connection("https://api.openai.com")
    second = pool.get_connection("https://api.anthropic.com")
    print(f"connections: {first}, {second}")
    print(f"healthy: {pool.health_check(first)}")

    pool.return_connection(first)
    pool.return_connection(second)
    pool.cleanup()
    print(f"stats: {pool.get_stats()}")


if __name__ == "__main__":
    main()
