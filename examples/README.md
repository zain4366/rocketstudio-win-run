# examples

The ten example projects (SH-09; T18, T20, T23, T27, T32; ADR-018, ADR-036), each with a tutorial in Help > Tutorials (`data/help/tutorials.json`, HLP-03).
Home's examples gallery opens them as new, unsaved projects; they hold inputs only and solve when you press Solve.

| File | Level | What it shows |
|---|---|---|
| `l1-generic-h.rocketstudio` | L1 | 54 mm rocket on the app's generic H motor, one parachute at apogee |
| `l2-generic-j.rocketstudio` | L2 | 76 mm fibreglass rocket on the generic J motor, drogue at apogee, main at 200 m |
| `l3-generic-m.rocketstudio` | L3 | 152 mm fibreglass rocket on the generic M motor, drogue at apogee, main at 300 m |
| `knsb-dual-deploy.rocketstudio` | L2 | the project's own four-grain KNSB motor (Solid Motor page) in a 76 mm dual-deployment rocket |
| `rocketpy-valetudo.rocketstudio` | L3 | Valetudo (Projeto Jupiter, 2019), one of RocketPy's published validation flights (V-FLT-03), rebuilt in this app's model |
| `three-stage-model.rocketstudio` | low power | T23: three stages with black-powder motors that light each other, and a streamer |
| `hybrid-n2o-htpb-blowdown.rocketstudio` | engine only | T20: nitrous oxide and HTPB, the tank empties itself; our own design (its tank pressure is an estimate, FR-T19-02) |
| `hybrid-gox-htpb-regulated.rocketstudio` | engine only | T20: gaseous oxygen and HTPB, the pressure kept by a regulator |
| `liquid-lox-rp1-pressure-fed.rocketstudio` | engine only | T27: a 5 kN oxygen and kerosene engine fed by pressure, our own design, with its nozzle |
| `liquid-lm-ascent-class.rocketstudio` | engine only | T27: an engine of the class of the lunar module's ascent engine, from NASA's published design point (V-LIQ-01) |

Our own generic solved motors only; no third-party thrust-curve file. The one exception is the validated flight, whose motor curve,
drag tables and geometry come from RocketPy's MIT-licensed repository: they are numbers inside the project file, cited in
`index.json` (`third_party`), and no data file is copied here or into the installer (ADR-018 decision 2: the owner decides at G2).

- `index.json`: title, description, difficulty, certification level, tutorial and third-party data of each example.
- `goldens/<id>.json`: the solved values of each example, seeded once (QA-01: never edited by hand): the first six on the laptop by
  `tools/run_T18.py goldens`, the two hybrid motors and the two liquid engines on GitHub's Windows machine by `tools/t32/goldens.py seed`.
  verify_T18 E3 and verify_T32 E1 compare the solved examples with them at 1e-9 relative, on Windows.
- Built by `tools/t18/make_examples.py` through the app's own routes; `--check` says whether the files on disk still match.
- The two liquid engines: `tools/t27/make_examples.py`, with `--check` as well; their numbers are judged by verify_T27 E1.
