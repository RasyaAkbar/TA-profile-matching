"""Render the urgent-project walkthrough (moment 2) to plain HTML files in site/, so it can be viewed without Python.
Forms are disabled in these files; use app.py to change data and run the model again."""
import os
import app as A

OUT = os.path.join(A.HERE, 'site')
os.makedirs(OUT, exist_ok=True)
A.app.config['STATIC_EXPORT'] = True
A.reset()
A.STATE['moment'] = 'urgent'
pages = {}
with A.app.test_request_context():
    pages['index'] = A.index()
    pages['data'] = A.data()
    pages['gate'] = A.gate()
    pages['weights'] = A.weights()
    pages['fit'] = A.fit_page('URG')
    for p in A.STATE['data']['projects']:
        pages[f"fit_{p['id']}"] = A.fit_page(p['id'])
    pages['reform'] = A.reform()
    c = A.compute()
    n = (1 if c['rec'] else 0) + len(c['alts'])
    for k in range(n):
        A.STATE['choice'] = k
        pages[f'decide_{k}'] = A.decide()
    A.STATE['choice'] = 0
    pages['decide'] = A.decide()
for name, html in pages.items():
    with open(os.path.join(OUT, f'{name}.html'), 'w', encoding='utf-8') as f:
        f.write(html)
os.replace(os.path.join(OUT, 'index.html'), os.path.join(OUT, 'index.html'))
print('wrote', len(pages), 'pages to', OUT)
