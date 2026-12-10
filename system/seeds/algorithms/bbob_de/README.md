# Differential evolution

## Idea
DE/rand/1/bin, population 5 per dimension, F 0.6, CR 0.9.

## Works well on
Separable and moderately multimodal functions.

## Weaknesses
Slow on ill-conditioned functions; parameters never adapt.

## Usage
optimize(f, dim, lb, ub, budget, seed)
