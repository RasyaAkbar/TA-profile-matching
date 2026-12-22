# Team Re-Formation DSS: prototype

A small working prototype of the system in the proposal (Chapters II and III). It shows the flow of the application:

1. **Data**: people, running projects, current teams, workload, and settings
2. **Gate**: the PM confirms who can use the main tool of each role (Equation II-10)
3. **ROC weights**: the PM ranks the criteria of each role, with "=" for equal importance (Equation II-1)
4. **SAW fit**: a fit score from 0 to 1 for each person, role, and project, normalized by the target (Equations II-2 and II-3)
5. **Options**: the binary integer programming model is solved for each limit on people pulled (ε) and paused projects (k), with the lexicographic order H, L, -F, D (Equations II-4 to II-13)
6. **Decision**: the PM picks an option, sees the new teams and workloads, and open seats go to the recruitment module

The same model serves the three moments of Figure II-1: a normal new project, an urgent project, and a re-run after a new person joins.

All data in `data/sample.json` are **invented examples** (names, tools, levels, workloads).

## Run it

Needs Python 3.9 or newer.

```
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 in your browser. PuLP 2.9.0 includes the CBC solver, so nothing else is needed.

## Files

| File | What it does |
|---|---|
| `model.py` | The method: gate, ROC, SAW, the integer programming model, and the option list |
| `app.py` | The web app (Flask): one page per step |
| `templates/` | The HTML pages |
| `data/sample.json` | Example data. Change it to try other cases |
| `export_static.py` | Renders the urgent-project walkthrough to plain HTML in `site/` |

## Choices in the prototype that the proposal does not state yet

- **Recommended option**: fewest open seats, then fewest paused projects, then fewest people pulled, then lowest workload, then highest fit.
- **Hidden options**: an option that another option beats on every measure (open seats, pauses, people pulled, workload, fit) is not shown.
- **Alternatives**: up to three, preferring options with a different number of paused projects.
