# Parameter studies and notebooks (API-02, API-03)

Both solve with the app's own engine, on this computer, without a network connection. They need the engine in your own Python (3.12); they are
not part of the installed app:

```
pip install -r engine/requirements.txt -r engine/requirements-notebook.txt
```

pandas is needed for notebooks only.

## A study from a CSV file

```
python -m rocketstudio batch inputs my.rocketstudio
python -m rocketstudio batch run my.rocketstudio cases.csv --out results.csv
```

The first command lists the inputs a column can name. In `cases.csv` the first line names inputs, and each line after it is one case. A unit
can stand behind the name; without one the value is in the project's SI unit. An empty cell keeps the project's own value. A column called
`case` names the rows.

```
case,environment.rail.length_m [ft],design.Fins.span_m [mm]
short rail,5,50
long rail,10,50
large fins,10,70
```

Each row is the project with those inputs, solved as the app solves it: the numbers are the same as solving that one project by itself, to the
last digit. `--results` says which numbers to write, `--jobs` how many cases to solve at the same time. A case that fails is reported in its own
line and the others go on. The project file is not changed.

## Notebooks

```python
from rocketstudio import notebook as rs

p = rs.example("l1-generic-h")          # or rs.open_project("my.rocketstudio")
p.solve()
p.table("flight.summary")               # value and unit of every number, as a pandas table
p.plot("flight", "altitude", "speed")   # units on the axes
```

Three notebooks stand in `docs/notebooks`: a first flight, a parameter study, and a motor of your own.
