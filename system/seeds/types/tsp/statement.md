A salesman visits every city once and returns to the first one. Find the shortest tour.

## Instance
{"coords": [[x, y], ...]}, one pair per city: 5 <= n <= 2000 cities, 0 <= x, y <= 1e6, at least 3 distinct points.
Distances are Euclidean, not rounded.

## Solution
A list with every number from 0 to n-1 exactly once: the order in which the cities are visited.

## Objective
The length of the closed tour, to be minimised.

## Example
{"coords": [[0, 0], [2, 0], [2, 1], [0, 1], [1, 0]]}: the tour [0, 4, 1, 2, 3] has length 6.
