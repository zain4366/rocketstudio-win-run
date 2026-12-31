# examples

The v0.1 example projects (SH-09; T18, ADR-018), each with a tutorial in Help > Tutorials (`data/help/tutorials.json`, HLP-03).
Home's examples gallery opens them as new, unsaved projects; they hold inputs only and solve when you press Solve.

| File | Level | What it shows |
|---|---|---|
| `l1-generic-h.rocketstudio` | L1 | 54 mm rocket on the app's generic H motor, one parachute at apogee |
| `l2-generic-j.rocketstudio` | L2 | 76 mm fibreglass rocket on the generic J motor, drogue at apogee, main at 200 m |
| `l3-generic-m.rocketstudio` | L3 | 152 mm fibreglass rocket on the generic M motor, drogue at apogee, main at 300 m |
| `knsb-dual-deploy.rocketstudio` | L2 | the project's own four-grain KNSB motor (Solid Motor page) in a 76 mm dual-deployment rocket |
| `rocketpy-valetudo.rocketstudio` | L3 | Valetudo (Projeto Jupiter, 2019), one of RocketPy's published validation flights (V-FLT-03), rebuilt in this app's model |
| `liquid-lox-rp1-pressure-fed.rocketstudio` | engine only | T27: a 5 kN oxygen and kerosene engine fed by pressure, our own design, with its nozzle |
| `liquid-lm-ascent-class.rocketstudio` | engine only | T27: an engine of the class of the lunar module's ascent engine, from NASA's published design point (V-LIQ-01) |

Our own generic solved motors only; no third-party thrust-curve file. The one exception is the validated flight, whose motor curve,
drag tables and geometry come from RocketPy's MIT-licensed repository: they are numbers inside the project file, cited in
`index.json` (`third_party`), and no data file is copied here or into the installer (ADR-018 decision 2: the owner decides at G2).

- `index.json`: title, description, difficulty, certification level, tutorial and third-party data of each example.
- `goldens/<id>.json`: the solved values of each example, seeded once on the laptop by `tools/run_T18.py goldens` (QA-01: never
  edited by hand); verify_T18 E3 compares the engine stage and the installed app with them at 1e-9 relative.
- Built by `tools/t18/make_examples.py` through the app's own routes; `--check` says whether the files on disk still match.
- The two liquid engines: `tools/t27/make_examples.py`, with `--check` as well; their numbers are judged by verify_T27 E1.
