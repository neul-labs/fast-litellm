#!/usr/bin/env python3
"""Count a batch of prompts and drop the ones over a token budget."""

import fast_litellm


def main() -> None:
    counter = fast_litellm.SimpleTokenCounter()
    prompts = [
        "Explain caching in one sentence.",
        "Write a long, detailed essay about distributed systems, consistency models, "
        "replication protocols, failure handling and observability.",
        "What is 2 + 2?",
    ]
    budget = 20

    counts = counter.count_tokens_batch(prompts, model="gpt-4")
    kept = []
    for prompt, count in zip(prompts, counts):
        if count <= budget:
            kept.append(prompt)
            print(f"keep ({count} tokens): {prompt}")
        else:
            print(f"drop ({count} tokens): {prompt[:40]}...")

    input_tokens = sum(counter.count_tokens(p, model="gpt-4") for p in kept)
    cost = counter.estimate_cost(input_tokens=input_tokens, output_tokens=100, model="gpt-4")
    print(f"kept {len(kept)} prompts, {input_tokens} input tokens, estimated cost ${cost:.4f}")


if __name__ == "__main__":
    main()
