"""Core of the prototype: gate, ROC weights, SAW fit scores, and the re-formation model.

Each function follows one part of Chapter II of the proposal:
  roc_weights      Equation II-1 (ROC), with the equal-importance rule
  fit_scores       Equations II-2 and II-3 (normalization by the target, SAW)
  solve_lex        Equations II-4 to II-13 (seats, roles, workload, protection, gate, measures, lexicographic goal)
  make_options     the epsilon-constraint loop and the 0.02 rule that builds the options for the PM
"""
import pulp


# ---------- Step 1: gate (Equation II-10) ----------
def gate(data):
    """g[(i, r)] = 1 if the PM confirms that person i can use the main tool of role r."""
    return {(p['id'], r): int(r in p['gate']) for p in data['people'] for r in data['roles']}


# ---------- Step 2: ROC weights (Equation II-1) ----------
def roc_weights(ranking):
    """ranking: list of groups, most important first, e.g. [["main_tool"], ["problem", "comm"], ["domain"]].
    Criteria in the same group are equally important and share the average of their ROC weights."""
    flat = [c for g in ranking for c in g]
    n = len(flat)
    w_pos = [sum(1 / m for m in range(k, n + 1)) / n for k in range(1, n + 1)]
    weights, pos = {}, 0
    for g in ranking:
        avg = sum(w_pos[pos:pos + len(g)]) / len(g)
        for c in g:
            weights[c] = avg
        pos += len(g)
    return weights


def all_weights(data):
    return {r: roc_weights(data['ranking'][r]) for r in data['roles']}


# ---------- Step 3: SAW fit scores (Equations II-2 and II-3) ----------
def level(person, crit, role, data):
    """Level of a person on a criterion of a role. The main tool depends on the role."""
    if crit == 'main_tool':
        return person['tools'].get(data['roles'][role]['tool'], 0)
    return person['levels'][crit]


def fit_scores(data, weights):
    """u[(i, p, r)] from 0 to 1. Normalization by the target t of the project, so a new person never changes others."""
    u, detail = {}, {}
    for proj in data['projects']:
        t = data['targets'][proj['type']]
        for r in data['roles']:
            for person in data['people']:
                parts = []
                for c, w in weights[r].items():
                    v = level(person, c, r, data)
                    rij = min(v, t) / t
                    parts.append((c, v, rij, w, w * rij))
                key = (person['id'], proj['id'], r)
                u[key] = round(sum(x[4] for x in parts), 4)
                detail[key] = parts
    return u, detail


# ---------- Step 4: re-formation model (Equations II-4 to II-13) ----------
def current_assignment(data):
    x0 = {}
    for proj in data['projects']:
        for r, ids in proj.get('team', {}).items():
            for i in ids:
                x0[(i, proj['id'], r)] = 1
    return x0


def solve_lex(data, u, g, eps, k, a_max=1, protect=True):
    """Solve lex min (H, L, -F, D) subject to D <= eps and K = k. Returns None if no solution."""
    P = [p['id'] for p in data['projects']]
    R = list(data['roles'])
    I = [p['id'] for p in data['people']]
    proj = {p['id']: p for p in data['projects']}
    person = {p['id']: p for p in data['people']}
    x0 = current_assignment(data)
    n = {(p, r): proj[p]['seats'].get(r, 0) for p in P for r in R}
    h0 = {(p, r): max(0, n[(p, r)] - len(proj[p].get('team', {}).get(r, []))) for p in P for r in R}
    m = {p: sum(len(v) for v in proj[p].get('team', {}).values()) for p in P}
    q = {(p, r): proj[p]['load'] for p in P for r in R}
    b = {i: person[i]['other_load'] for i in I}
    Lmax = data['settings']['L_max']
    l0 = {i: b[i] + sum(q[(p, r)] for (j, p, r) in x0 if j == i) for i in I}

    def build():
        mdl = pulp.LpProblem('reform', pulp.LpMinimize)
        x = pulp.LpVariable.dicts('x', [(i, p, r) for i in I for p in P for r in R], cat='Binary')
        h = pulp.LpVariable.dicts('h', [(p, r) for p in P for r in R], lowBound=0, cat='Integer')
        z = pulp.LpVariable.dicts('z', P, cat='Binary')
        L = pulp.LpVariable('L', lowBound=0)
        for p in P:
            for r in R:  # II-4 seats
                mdl += pulp.lpSum(x[(i, p, r)] for i in I) + h[(p, r)] == n[(p, r)] * (1 - z[p])
        for i in I:
            for p in P:  # II-5 one role per project
                mdl += pulp.lpSum(x[(i, p, r)] for r in R) <= 1
            mdl += pulp.lpSum(x[(i, p, r)] for p in P for r in R) <= a_max  # II-6
            li = b[i] + pulp.lpSum(q[(p, r)] * x[(i, p, r)] for p in P for r in R)  # II-7
            mdl += li <= max(Lmax, l0[i])  # II-8
            mdl += li <= L
        for p in P:  # II-9 protected projects and the urgent project
            if proj[p].get('urgent') or (protect and proj[p].get('protected')):
                mdl += z[p] == 0
            if protect and proj[p].get('protected'):
                for r in R:
                    mdl += h[(p, r)] <= h0[(p, r)]
            if not proj[p].get('can_pause', True) and not proj[p].get('urgent'):
                mdl += z[p] == 0
        for i in I:
            for p in P:
                for r in R:
                    if not g[(i, r)]:  # II-10 gate
                        mdl += x[(i, p, r)] == 0
        D = pulp.lpSum(x0[key] * (1 - x[key]) for key in x0) - pulp.lpSum(m[p] * z[p] for p in P)  # II-11
        K = pulp.lpSum(z[p] for p in P)  # II-12
        H = pulp.lpSum(h.values())
        F = pulp.lpSum(u[(i, p, r)] * x[(i, p, r)] for i in I for p in P for r in R)
        mdl += D <= eps
        mdl += K == k
        return mdl, x, h, z, L, D, H, F

    mdl, x, h, z, L, D, H, F = build()
    solver = pulp.PULP_CBC_CMD(msg=False)
    fixed = []
    for goal, sense in ((H, 1), (L, 1), (F, -1), (D, 1)):  # II-13 lexicographic order
        mdl.setObjective(sense * goal)
        mdl.solve(solver)
        if pulp.LpStatus[mdl.status] != 'Optimal':
            return None
        val = pulp.value(goal)
        mdl += (goal <= val + 1e-6) if sense == 1 else (goal >= val - 1e-6)
        fixed.append(val)

    assign = {key: 1 for key, var in x.items() if var.value() > 0.5}
    teams = {p: {r: [i for (i, pp, rr) in assign if pp == p and rr == r] for r in R if n[(p, r)]} for p in P}
    pulled = [(i, p, r) for (i, p, r) in x0 if (i, p, r) not in assign and z[p].value() < 0.5]
    loads = {i: round(b[i] + sum(q[(p, r)] for (j, p, r) in assign if j == i), 2) for i in I}
    filled = len(assign)
    return {
        'eps': eps, 'k': k, 'status': 'Optimal',
        'H': round(fixed[0]), 'L': round(fixed[1], 2), 'F': round(fixed[2], 3), 'D': round(fixed[3]),
        'mean_fit': round(fixed[2] / filled, 3) if filled else 0,
        'paused': [p for p in P if z[p].value() > 0.5],
        'open': [(p, r, round(h[(p, r)].value())) for p in P for r in R if h[(p, r)].value() > 0.5],
        'pulled': pulled, 'teams': teams, 'loads': loads, 'assign': sorted(assign),
    }


def make_options(data, u, g, max_eps=None, threshold=None, a_max=1, protect=True):
    """Solve the model for each eps and k (epsilon-constraint idea) and keep only options worth showing.
    With the same k, an option that pulls more people is kept only if it fills a seat, lowers the highest
    workload, or raises the mean fit by at least the threshold (0.02 by default, an assumption of the proposal)."""
    threshold = data['settings']['fit_threshold'] if threshold is None else threshold
    pausable = [p for p in data['projects'] if p.get('can_pause', True) and not p.get('urgent')
                and not (protect and p.get('protected'))]
    max_eps = max_eps if max_eps is not None else sum(len(v) for p in data['projects'] for v in p.get('team', {}).values())
    runs, kept = [], []
    for k in range(0, len(pausable) + 1):
        last = None
        for eps in range(0, max_eps + 1):
            res = solve_lex(data, u, g, eps, k, a_max, protect)
            runs.append({'eps': eps, 'k': k, 'result': res})
            if res is None:
                continue
            if last is not None and res['D'] == last['D']:
                continue  # a looser limit gave the same option
            if last is None or (res['H'] < last['H'] or res['L'] < last['L'] - 1e-9
                                or res['mean_fit'] >= last['mean_fit'] + threshold):
                kept.append(res)
                last = res
    return kept, runs


def rank_options(options):
    """Order used to pick the recommended option (NOT stated in the proposal, an assumption to confirm):
    fewest open seats, then fewest paused projects, then fewest people pulled, then lowest workload, then highest fit."""
    return sorted(options, key=lambda o: (o['H'], o['k'], o['D'], o['L'], -o['F']))


def dominated(a, b):
    """True if option b is at least as good as option a on every measure and better on one."""
    ge = (b['H'] <= a['H'] and b['k'] <= a['k'] and b['D'] <= a['D'] and b['L'] <= a['L'] + 1e-9 and b['F'] >= a['F'] - 1e-9)
    gt = (b['H'] < a['H'] or b['k'] < a['k'] or b['D'] < a['D'] or b['L'] < a['L'] - 1e-9 or b['F'] > a['F'] + 1e-9)
    return ge and gt


def select_display(options, n_alt=3):
    """Recommended option plus up to three alternatives (prototype choice, to confirm):
    drop options that another option beats on every measure, rank the rest with rank_options,
    and prefer alternatives with a different number of paused projects so the PM sees real choices."""
    keep = [a for a in options if not any(dominated(a, b) for b in options if b is not a)]
    ranked = rank_options(keep)
    if not ranked:
        return None, []
    rec, rest = ranked[0], ranked[1:]
    alts = []
    for k in sorted({o['k'] for o in rest}, key=lambda kk: (kk == rec['k'], kk)):
        best = next(o for o in rest if o['k'] == k)
        if best not in alts:
            alts.append(best)
    for o in rest:
        if o not in alts:
            alts.append(o)
    return rec, alts[:n_alt]
