"""A small problem type as the problem side might define it."""
# jobs on one machine, weighted sum of completion times
TYPE = {"title": "Weighted completion times on one machine", "structure": "one sequence, cost depends on position", "objective": "minimize", "seconds": 5}
OWN = {"statement.md": "jobs: [[time, weight], ...]. A solution is an order of the jobs. Minimise the sum of weight x completion time.\n",
       "rules.py": """def check_instance(instance):
    if not all(t > 0 and w > 0 for t, w in instance['jobs']):
        raise ValueError('times and weights must be positive')


def evaluate(instance, solution):
    if sorted(solution) != list(range(len(instance['jobs']))):
        raise ValueError('not an order of all jobs')
    now = cost = 0
    for j in solution:
        now += instance['jobs'][j][0]
        cost += instance['jobs'][j][1] * now
    return cost
""",
       "generator.py": "import numpy as np\ndef generate(seed):\n    return {'jobs': np.random.default_rng(seed).integers(1, 50, (30, 2)).tolist()}\n",
       "simple.py": "def solve(instance, budget_s, seed, report):\n    return list(range(len(instance['jobs'])))\n",
       "solver.py": "def solve(instance, budget_s, seed, report):\n    j = instance['jobs']\n    return sorted(range(len(j)), key=lambda i: j[i][0] / j[i][1])\n"}
