#!/usr/bin/env python3
"""Get, return and inspect connections with SimpleConnectionPool."""

from fast_litellm import _rust


def main() -> None:
    pool = _rust.SimpleConnectionPool()

    conn_id = pool.get_connection("https://api.openai.com")
    print(f"acquired: {conn_id}")
    print(f"healthy: {pool.health_check(conn_id)}")

    pool.return_connection(conn_id)
    pool.cleanup()
    print(f"stats: {pool.get_stats()}")


if __name__ == "__main__":
    main()
