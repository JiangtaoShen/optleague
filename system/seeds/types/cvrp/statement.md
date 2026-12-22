Vehicles of equal capacity start at a depot, serve every customer once and return. Any number of vehicles may be used. Find
the routes of the smallest total length.

## Instance
{"coords": [[x, y], ...], "demands": [...], "capacity": int}. Node 0 is the depot, with demand 0; 5 <= n <= 1001 nodes;
0 <= x, y <= 1e6, at least 3 distinct points; the demands of the customers are integers from 1 to the capacity, which is an
integer from 1 to 1e9. Distances are Euclidean, not rounded.

## Solution
A list of routes; a route is a list of customer numbers in the order of the visit, without the depot. Every customer is in
exactly one route, and the demands of a route add up to at most the capacity.

## Objective
The total length of the routes, each from the depot through its customers and back, to be minimised.

## Example
{"coords": [[0, 0], [3, 4], [0, 5], [6, 8], [0, 1]], "demands": [0, 2, 2, 2, 2], "capacity": 4}: the routes [[1, 3], [4, 2]] have
length 20 + 10 = 30.
