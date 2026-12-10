# Nearest neighbour and 2-opt

## Idea
Greedy tour improved by the best 2-opt move per city until none is left.

## Works well on
Small instances where a quick answer is enough.

## Weaknesses
Stops at the first local optimum and leaves the rest of the time unused.

## Usage
solve(instance, budget_s, seed, report)
