"""Prototype of the team re-formation DSS (Flask). Run:  python app.py  then open http://127.0.0.1:5000

The flow follows the proposal: 1 Data -> 2 Gate -> 3 ROC weights -> 4 SAW fit -> 5 Re-formation options -> 6 PM decision.
All data in data/sample.json are FICTIONAL examples.
"""
import copy
import json
import os

from flask import Flask, redirect, render_template, request

import model as M
from recruitment import recruitment

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
app.register_blueprint(recruitment)  # external candidate selection module, at /recruitment/
app.config['STATIC_EXPORT'] = False  # True only while export_static.py renders the pages

STEPS = [('data', '1. Data'), ('gate', '2. Gate'), ('weights', '3. ROC weights'),
         ('fit', '4. SAW fit'), ('reform', '5. Options'), ('decide', '6. Decision')]

STATE = {}


def reset():
    with open(os.path.join(HERE, 'data', 'sample.json')) as f:
        STATE['data'] = json.load(f)
    STATE['moment'] = 'urgent'
    STATE['choice'] = 0
    STATE['cache'] = None


reset()


def compute():
    """Run the whole pipeline once and cache it until the data change."""
    if STATE['cache'] is None:
        d = STATE['data']
        s = d['settings']
        g = M.gate(d)
        w = M.all_weights(d)
        u, detail = M.fit_scores(d, w)
        if STATE['moment'] == 'normal':  # Moment 1: a normal new project, nobody is moved (eps = 0, k = 0)
            res = M.solve_lex(d, u, g, eps=0, k=0, a_max=s['A_max'], protect=s['protect'])
            options, runs = ([res] if res else []), [{'eps': 0, 'k': 0, 'result': res}]
        else:  # Moment 2 (urgent) and Moment 3 (re-run after a new person joins)
            options, runs = M.make_options(d, u, g, a_max=s['A_max'], protect=s['protect'])
        rec, alts = M.select_display(options)
        STATE['cache'] = dict(g=g, w=w, u=u, detail=detail, options=options, runs=runs, rec=rec, alts=alts)
    return STATE['cache']


def invalidate():
    STATE['cache'] = None
    STATE['choice'] = 0


@app.context_processor
def helpers():
    d = STATE['data']
    static = app.config['STATIC_EXPORT']

    def link(name):
        return f'{name}.html' if static else ('/' if name == 'index' else f'/{name}')

    def pname(i):
        p = next((p for p in d['people'] if p['id'] == i), None)
        return f"{i} {p['name']}" if p else i

    def proj_name(pid):
        return next(p['name'] for p in d['projects'] if p['id'] == pid)

    def fitlink(pid):
        return f'fit_{pid}.html' if static else f'/fit?project={pid}'

    def decidelink(n):
        return f'decide_{n}.html' if static else None

    return dict(d=d, STEPS=STEPS, link=link, fitlink=fitlink, decidelink=decidelink, static=static, pname=pname, proj_name=proj_name,
                role_name=lambda r: d['roles'][r]['name'], crit_name=lambda c: d['criteria'][c],
                moment=STATE['moment'])


@app.route('/')
def index():
    return render_template('index.html', active='index')


@app.route('/moment/<m>')
def set_moment(m):
    if m != 'rerun' or STATE['moment'] == 'normal':
        reset()
    if m == 'normal':
        # A normal new project: the same projects, but the new project is not urgent and nobody may be moved.
        STATE['moment'] = 'normal'
        for p in STATE['data']['projects']:
            if p.get('urgent'):
                p['urgent'] = False
                p['can_pause'] = False
                p['name'] = 'New supporting project (normal start, no deadline pressure)'
    elif m == 'rerun':
        d = STATE['data']
        hire = copy.deepcopy(d['new_hire_example'])
        if not any(p['id'] == hire['id'] for p in d['people']):
            d['people'].append(hire)
        STATE['moment'] = 'rerun'
    else:
        STATE['moment'] = 'urgent'
    invalidate()
    return redirect('/data')


@app.route('/data', methods=['GET', 'POST'])
def data():
    d = STATE['data']
    if request.method == 'POST':
        s = d['settings']
        s['L_max'] = float(request.form['L_max'])
        s['fit_threshold'] = float(request.form['fit_threshold'])
        s['A_max'] = int(request.form['A_max'])
        s['protect'] = 'protect' in request.form
        invalidate()
        return redirect('/data')
    x0 = M.current_assignment(d)
    loads = {p['id']: round(p['other_load'] + sum(pr['load'] for pr in d['projects'] for r, ids in pr.get('team', {}).items() if p['id'] in ids), 2)
             for p in d['people']}
    where = {i: f'{p} ({r})' for (i, p, r) in x0}
    return render_template('data.html', active='data', loads=loads, where=where)


@app.route('/gate', methods=['GET', 'POST'])
def gate():
    d = STATE['data']
    if request.method == 'POST':
        for p in d['people']:
            p['gate'] = [r for r in d['roles'] if f"{p['id']}|{r}" in request.form]
        invalidate()
        return redirect('/gate')
    return render_template('gate.html', active='gate', c=compute())


@app.route('/weights', methods=['GET', 'POST'])
def weights():
    d = STATE['data']
    error = None
    if request.method == 'POST':
        try:
            for r in d['roles']:
                text = request.form[r]
                groups = [[c.strip() for c in part.split('=')] for part in text.split('>')]
                flat = [c for g in groups for c in g]
                if sorted(flat) != sorted(d['criteria']):
                    raise ValueError(f'{d["roles"][r]["name"]}: use every criterion exactly once')
                d['ranking'][r] = groups
            invalidate()
            return redirect('/weights')
        except ValueError as e:
            error = str(e)
    text = {r: ' > '.join(' = '.join(g) for g in d['ranking'][r]) for r in d['roles']}
    return render_template('weights.html', active='weights', c=compute(), text=text, error=error)


@app.route('/fit')
def fit():
    c = compute()
    pid = request.args.get('project', 'URG')
    return render_template('fit.html', active='fit', c=c, pid=pid)


def fit_page(pid):
    """Used by the static export: one fit page per project."""
    c = compute()
    return render_template('fit.html', active='fit', c=c, pid=pid)


@app.route('/reform')
def reform():
    return render_template('reform.html', active='reform', c=compute())


@app.route('/decide', methods=['GET', 'POST'])
def decide():
    c = compute()
    if request.method == 'POST':
        STATE['choice'] = int(request.form['choice'])
        return redirect('/decide')
    shown = ([c['rec']] if c['rec'] else []) + c['alts']
    chosen = shown[STATE['choice']] if shown else None
    return render_template('decide.html', active='decide', c=c, shown=shown, chosen=chosen, choice=STATE['choice'])


@app.route('/reset')
def do_reset():
    reset()
    return redirect('/')


if __name__ == '__main__':
    app.run(debug=True)
