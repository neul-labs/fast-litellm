#!/usr/bin/env python3
"""Count a batch of prompts, drop the ones over a token budget and estimate cost."""

from fast_litellm import SimpleTokenCounter

BUDGET = 10


def main() -> None:
    counter = SimpleTokenCounter()
    prompts = [
        "Hello, world!",
        "Write a short story about a robot learning to paint.",
        "Summarize this document in one sentence.",
    ]

    counts = counter.count_tokens_batch(prompts, model="gpt-3.5-turbo")
    kept = 0
    for prompt, count in zip(prompts, counts):
        if count <= BUDGET:
            kept += 1
            cost = counter.estimate_cost(count, 0, model="gpt-3.5-turbo")
            print(f"keep ({count} tokens, ${cost:.6f} input): {prompt[:40]}")
        else:
            print(f"drop ({count} tokens > {BUDGET}): {prompt[:40]}")

    print(f"kept {kept} of {len(prompts)} prompts")


if __name__ == "__main__":
    main()
