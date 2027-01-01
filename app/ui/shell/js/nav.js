// Navigation (SH-01, UX-S3, A4 FLY DAY group, UX-S9 Simple/Full). Pages map to the T5 module ids
// whose solve state their sidebar dot shows; sub-tabs and primary actions follow UI_SPEC 5.
// "task" names the task that builds the page; until then the page shows its frame and an empty
// state saying so (UX-P4: no dead ends).

export const GROUPS = [
  { id: "home", label: null, items: ["home"] },
  { id: "propulsion", label: "Propulsion", items: ["propellants", "liquid", "solid", "hybrid", "nozzle", "test-data", "motor-library"] },
  { id: "vehicle", label: "Vehicle", items: ["designer", "aero", "structures"] },
  { id: "flight", label: "Flight", items: ["flight", "monte-carlo", "optimize", "bench"] },
  { id: "flyday", label: "Fly day", items: ["simple", "certification", "go-no-go", "flight-card", "logbook"] },
  { id: "cfd", label: "CFD", items: ["flowfield"] },
  { id: "workspace", label: "Workspace", items: ["reports", "explorer", "settings", "help"] },
];

export const PAGES = {
  home: { title: "Home", icon: "house", kind: "home", task: "T25" },
  propellants: { title: "Propellants", icon: "flask-conical", kind: "propellants", modules: ["thermo"], task: "T7", engine: "thermo",
    tabs: ["Point", "Sweeps", "Library"], primary: "Solve", simple: false },
  // T27 adds two tabs to UI_SPEC 5.3's four: Cycle (UX-L6, LIQ-17) and Stability (UX-L7, LIQ-12)
  liquid: { title: "Liquid Engine", icon: "droplet", kind: "liquid", modules: ["liquid"], task: "T27", engine: "thermo",
    tabs: ["Define", "Injector", "Feed", "Thermal", "Cycle", "Stability"], primary: "Solve", simple: false },
  solid: { title: "Solid Motor", icon: "cylinder", kind: "solid", modules: ["solid"], task: "T9",
    tabs: ["Define", "Review", "Burnback", "Port flow", "Drawings"], primary: "Solve", simple: false },
  hybrid: { title: "Hybrid Motor", icon: "blend", kind: "hybrid", modules: ["hybrid"], task: "T20", engine: "thermo",
    tabs: ["Define", "Review", "Tank", "Drawings"], primary: "Solve", simple: false },
  nozzle: { title: "Nozzle", icon: "cone", kind: "nozzle", modules: ["nozzle"], task: "T9",
    tabs: ["Contour", "3-D", "Export"], primary: "Solve", simple: false },
  "test-data": { title: "Test Data", icon: "activity", kind: "test_data", modules: ["test_data"], task: "T20",
    tabs: ["Import", "Results", "Calibration", "Erosion"], primary: "Reduce", simple: false },
  "motor-library": { title: "Motor Library", icon: "library", kind: "motor_library", modules: ["motor_library"], task: "T10",
    tabs: ["Browse", "Finder", "Compare", "Configurations"], primary: "Solve configurations" },
  designer: { title: "Rocket Designer", icon: "rocket", kind: "designer", modules: ["design"], task: "T13",
    tabs: ["Side view", "3D view", "Design aids", "Budgets", "Parts & build", "Export", "Photo studio"], primary: null },
  aero: { title: "Aerodynamics", icon: "wind", kind: "aero", modules: ["aero"], task: "T12",
    tabs: ["Components", "Sweep", "Drag breakdown", "High angle", "Roll and wind"], primary: "Solve" },
  structures: { title: "Structures & Recovery", icon: "umbrella", kind: "structures", modules: ["recovery", "structures"], task: "T14",
    tabs: ["Loads", "Fin flutter", "Recovery", "Safety checks", "Heating", "Charge & vents"], primary: "Solve" },
  flight: { title: "Flight", icon: "trending-up", kind: "flight", modules: ["flight"], task: "T15", engine: "flight",
    tabs: ["Summary", "Trajectory", "Plots", "Replay", "Simulations", "Compare"], primary: "Run flight" },
  "monte-carlo": { title: "Monte Carlo", icon: "dices", kind: "mc", modules: ["mc"], task: "T16", engine: "flight",
    tabs: ["Landing", "Distributions", "Convergence", "Runs", "Sensitivity"], primary: "Run Monte Carlo" },
  optimize: { title: "Optimize", icon: "target", kind: "optimize", modules: ["opt"], task: "T30",
    tabs: ["Rocket", "Engine", "Sensitivity"], primary: "Optimise", simple: false },
  bench: { title: "Flight Computer Bench", icon: "cpu", kind: "bench", task: "T30a", tabs: ["Test", "Format"], primary: "Start test", simple: false },
  // T17: Simple flight wizard (CERT-07), Certification (UX-CE1, CE2), Flight Card (UX-FC1)
  simple: { title: "Simple flight wizard", icon: "target", kind: "simple", task: "T17", tabs: [], primary: null },
  certification: { title: "Certification & Competition", icon: "badge-check", kind: "certification", task: "T17",
    tabs: ["Level", "Checklist", "Documents", "IREC checks", "Rocketry Challenge", "FMEA", "Document packs"], primary: null },
  "flight-card": { title: "Flight Card", icon: "clipboard-check", kind: "flight_card", task: "T17", tabs: ["Card", "Print preview"], primary: null },
  // T23a: Go/no-go (UX-GN1) and the flight logbook (UX-LB1 to LB3)
  "go-no-go": { title: "Go / No-go", icon: "shield-check", kind: "gonogo", task: "T23a", tabs: [], primary: "Check now" },
  logbook: { title: "Flight Logbook", icon: "clipboard", kind: "logbook", task: "T23a", tabs: ["Flights", "Predicted and measured", "Drag correction"], primary: null },
  flowfield: { title: "Flowfield Studio", icon: "waves-horizontal", kind: "flowfield", modules: ["cfd"], task: "T28", engine: "gpu",
    tabs: ["Field", "Residuals", "Drag table", "Export"], primary: "Start CFD", simple: false },
  reports: { title: "Reports", icon: "file-text", kind: "reports", task: "T17", tabs: ["Builder", "Preview"], primary: "Export PDF" },
  // T17: the Design diff tab (UX-DF1); T31: the runs table (UX-EX1) and the correlogram (UX-EX2)
  explorer: { title: "Explorer & Provenance", icon: "archive", kind: "explorer", task: "T31", tabs: ["Runs", "Correlogram", "Design diff"],
    primary: null, simple: false },
  // T25: the tabs of Settings are the sections of its list (UX-SE1), those of Certification that T25 adds stand behind T17's
  settings: { title: "Settings", icon: "settings", kind: "settings", tabs: ["Appearance", "Units", "Solvers", "Launch site defaults", "Libraries & data folder", "Online data", "GPU", "Reports",
    "Safety checks", "Plugins", "AI agents", "Shortcuts", "Advanced"] },
  help: { title: "Help", icon: "circle-question-mark", kind: "help", task: "T17", tabs: ["Docs", "Glossary", "Validation", "About", "Tutorials"], primary: null },
  // hidden pages: reachable by address or shortcut, not listed in the sidebar
  gallery: { title: "UI gallery", icon: "layers", kind: "gallery", hidden: true },
  diagnostics: { title: "Diagnostics", icon: "bug", kind: "diagnostics", hidden: true },
};

// What each page is for (page header, Home lanes), the headline numbers its results lead with
// (UX-P2; shown as "—" until solved) and the main figure it draws (UI_SPEC 5).
const INFO = {
  home: ["Your project and where it stands"],
  propellants: ["Equilibrium chemistry: Isp, c* and flame temperature for a propellant pair", ["c*", "Chamber temperature", "Isp vacuum", "Isp sea level", "γ"], "Isp and c* against mixture ratio"],
  liquid: ["Size a liquid engine: chamber, injector, feed system, cooling and pumps", ["Thrust", "Isp", "c*", "Total mass flow", "Mixture ratio"], "Engine cross-section"],
  solid: ["Grains, ballistics and burnback for a solid motor", ["Total impulse", "Motor class", "Burn time", "Peak pressure", "Delivered Isp"], "Thrust and chamber pressure against time"],
  hybrid: ["Regression law, blowdown feed and burn of a hybrid motor", ["Total impulse", "Motor class", "Burn time", "Peak pressure", "Average O/F"], "Thrust, chamber and tank pressure against time"],
  nozzle: ["Nozzle contour, expansion and export", ["Area ratio", "Exit Mach", "Length", "Cf vacuum", "Exit pressure"], "Wall contour"],
  "test-data": ["Reduce a static fire and calibrate the model to it", ["Total impulse", "Burn time", "Average thrust", "c* measured", "Residual"], "Measured and filtered thrust"],
  "motor-library": ["Commercial and your own solved motors", ["Motors", "Diameter", "Class range", "Favourites", "Selected"], "Thrust curve of the selected motor"],
  designer: ["Components, mass, CG, CP and stability of the rocket", ["Length", "Lift-off mass", "CG", "CP", "Stability margin"], "Side view to scale"],
  aero: ["Normal force, CP and drag of every component", ["CNα", "CP", "CD at Mach 0.3", "Max Mach", "Drag at max-Q"], "Drag coefficient against Mach"],
  structures: ["Loads, fin flutter, recovery sizing and safety checks", ["Apogee", "Drogue descent", "Main descent", "Main deploys at", "Checks passed"], "Event timeline from lift-off to landing"],
  flight: ["Six-degree-of-freedom flight from rail to landing", ["Apogee", "Max speed", "Max acceleration", "Rail-exit speed", "Landing distance"], "Altitude against range"],
  "monte-carlo": ["Dispersion of apogee and landing point", ["Runs", "Apogee mean", "Apogee 1σ", "95 % ellipse", "Landing spread"], "Landing points with ellipses"],
  optimize: ["Find the fins, sizes, motor or engine that serve a goal best, and see what matters most", ["Best value", "Before", "Rockets flown", "Limits kept", "Inputs"], "Goal against the rockets flown"],
  bench: ["Play the simulated flight to a real flight computer and see when it acts", ["Events as planned", "Largest difference", "Lines sent", "Came back", "Pace"], "Planned events and what came back"],
  simple: ["From a kit or an .ork file to a printed flight card, in five steps", [], "Steps"],
  certification: ["Check a design against your organisation's level rules", ["Level", "Motor class", "Checks passed", "Open items", "Documents"], "Checklist"],
  "flight-card": ["Pre-launch flight card for the RSO", ["Motor", "Lift-off mass", "Stability margin", "Apogee", "Main deploy"], "Card preview"],
  "go-no-go": ["May I launch now: the weather at hand, the rocket and the field in one answer", ["Verdict", "Wind", "Landing", "Apogee", "Checks"], "Where it may land"],
  logbook: ["What this rocket really did, beside what was predicted", ["Flights", "Predicted apogee", "Measured apogee", "Difference", "Drag"], "Predicted and measured altitude"],
  flowfield: ["The flow through the nozzle, in the motor's port and round the rocket, worked out on the graphics card", ["Cells", "Residual drop", "Exit Mach", "Thrust", "Specific impulse"], "Mach field"],
  reports: ["Assemble a PDF design report", ["Sections", "Pages", "Plots", "Tables", "Last export"], "Page preview"],
  explorer: ["Every run, its inputs and versions; compare two designs", ["Runs", "Projects", "Tags", "Cached", "Last run"], "Runs over time"],
  settings: ["Appearance, units and defaults"],
  help: ["Methods, glossary, validation and licences", ["Pages", "Validation cases", "Glossary terms", "Tutorials", "Version"], "Contents"],
  gallery: ["Every shared component"],
  diagnostics: ["Engines, logs and crash reports on this computer"],
};
for (const [id, [purpose, kpis, figure]] of Object.entries(INFO)) Object.assign(PAGES[id], { purpose, kpis: kpis || [], figure: figure || null });

/** UX-S9: Simple hides PROPULSION design pages, CFD, Optimize and Explorer; Full shows everything. */
export function visibleIn(mode, id) {
  const p = PAGES[id];
  if (!p || p.hidden) return false;
  if (mode === "simple") return p.simple !== false;
  return true;
}

export function orderedPages(mode) {
  return GROUPS.flatMap((g) => g.items).filter((id) => visibleIn(mode, id));
}

export const ENGINE_LABELS = { thermo: "Thermochemistry", flight: "Flight engine", gpu: "GPU" };
