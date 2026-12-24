// SPDX-License-Identifier: GPL-3.0-or-later
//
// tools/or_reference/src/ORReference.java - dev-only reference generator (PLAN 3 option F3, T11).
//
// Drives a locally installed OpenRocket 24.12 to write, for every .ork file given, the numbers our
// designer is checked against (CERT-05): mass, CG and inertia of the structure, at launch and at
// burnout for every flight configuration; each motor's own mass, length and CG; the Barrowman CP and
// the stability margin at Mach 0.3, AOA 0 (OpenRocket's UI defaults); per-component masses and CGs
// (OpenRocket's CM analysis) to explain differences; and apogee from re-running each stored
// simulation.
//
// This file calls OpenRocket's (GPL-3.0-or-later) Java API, so it is licensed GPL-3.0-or-later like
// OpenRocket. It is never shipped, never imported by the engine and never linked into the app
// (verify_T11 X1 checks the installer and the engine). The app stays MIT.
//
// Usage: java -cp <OpenRocket-24.12.jar>;or_reference.jar ORReference <out.json> <source> <file.ork>...
//   <source> is written into the JSON ("laptop" counts in verify_T11; anything else is a dry run).

import com.google.inject.AbstractModule;
import info.openrocket.core.aerodynamics.BarrowmanCalculator;
import info.openrocket.core.aerodynamics.FlightConditions;
import info.openrocket.core.database.ComponentPresetDao;
import info.openrocket.core.database.ComponentPresetDatabase;
import info.openrocket.core.document.OpenRocketDocument;
import info.openrocket.core.document.Simulation;
import info.openrocket.core.file.GeneralRocketLoader;
import info.openrocket.core.logging.WarningSet;
import info.openrocket.core.masscalc.CMAnalysisEntry;
import info.openrocket.core.masscalc.MassCalculator;
import info.openrocket.core.masscalc.RigidBody;
import info.openrocket.core.plugin.PluginModule;
import info.openrocket.core.motor.Motor;
import info.openrocket.core.motor.MotorConfiguration;
import info.openrocket.core.rocketcomponent.FlightConfiguration;
import info.openrocket.core.rocketcomponent.FlightConfigurationId;
import info.openrocket.core.rocketcomponent.Rocket;
import info.openrocket.core.rocketcomponent.RocketComponent;
import info.openrocket.core.simulation.FlightData;
import info.openrocket.core.startup.OpenRocketCore;
import info.openrocket.core.util.Coordinate;

import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

public final class ORReference {

    static final double MACH = 0.3;   // OpenRocket's default Mach for the CP shown in the designer

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: ORReference <out.json> <source> <file.ork>...");
            System.exit(2);
        }
        long t0 = System.nanoTime();
        // An empty preset database: the core start-up binds none, and files that name presets need one
        // (T11 round 3). Empty, so OpenRocket keeps every part's geometry as the file stores it, whatever
        // parts database the computer has.
        // initialize(Module...) replaces the PluginModule the no-argument form passes, so it is passed again
        // here (T11 round 4: without it Guice has no Set<RocketSubstitutor>).
        OpenRocketCore.initialize(new PluginModule(), new AbstractModule() {
            @Override
            protected void configure() {
                bind(ComponentPresetDao.class).toInstance(new ComponentPresetDatabase());
            }
        });
        StringBuilder sb = new StringBuilder();
        sb.append("{\n  \"tool\": \"tools/or_reference/ORReference.java\",\n");
        sb.append("  \"source\": ").append(q(args[1])).append(",\n");
        sb.append("  \"openrocket_version\": ").append(q(orVersion())).append(",\n");
        sb.append("  \"java_version\": ").append(q(System.getProperty("java.version"))).append(",\n");
        sb.append("  \"cp_conditions\": {\"mach\": ").append(num(MACH))
          .append(", \"aoa_rad\": 0, \"theta_rad\": 0, \"roll_rate\": 0},\n");
        sb.append("  \"files\": [\n");
        for (int i = 2; i < args.length; i++) {
            File f = new File(args[i]);
            sb.append("    {\"file\": ").append(q(f.getName())).append(", \"sha256\": ").append(q(sha256(f)));
            try {
                fileBlock(sb, f);
            } catch (Throwable e) {
                sb.append(", \"error\": ").append(q(e.toString()));
            }
            sb.append("}").append(i + 1 < args.length ? ",\n" : "\n");
            System.out.println("or_reference: " + f.getName());
        }
        sb.append("  ],\n  \"elapsed_s\": ").append(num((System.nanoTime() - t0) / 1e9)).append("\n}\n");
        try (Writer w = new OutputStreamWriter(Files.newOutputStream(new File(args[0]).toPath()),
                StandardCharsets.UTF_8)) {
            w.write(sb.toString());
        }
        System.exit(0);   // OpenRocket's loader threads are not daemons
    }

    static void fileBlock(StringBuilder sb, File f) throws Exception {
        GeneralRocketLoader loader = new GeneralRocketLoader(f);
        OpenRocketDocument doc = loader.load();
        Rocket rocket = doc.getRocket();
        sb.append(", \"rocket\": ").append(q(rocket.getName()));
        sb.append(", \"load_warnings\": ").append(q(String.valueOf(loader.getWarnings())));
        FlightConfiguration selected = rocket.getSelectedConfiguration();
        sb.append(", \"default_config\": ").append(q(selected.getId().toString()));
        // every configuration (the default first is not guaranteed; the flag says which)
        List<FlightConfigurationId> ids = new ArrayList<>(rocket.getIds());
        // the selected configuration may be OpenRocket's motorless default, which getIds() leaves out (T11 round 3);
        // the flag is written before the array (round 5: inside it the JSON was invalid)
        sb.append(", \"selected_in_ids\": ").append(ids.contains(selected.getId()));
        if (!ids.contains(selected.getId())) ids.add(0, selected.getId());
        sb.append(", \"configs\": [");
        boolean first = true;
        for (FlightConfigurationId id : ids) {
            FlightConfiguration cfg = rocket.getFlightConfiguration(id);
            if (!first) sb.append(", ");
            first = false;
            configBlock(sb, cfg, cfg.getId().equals(selected.getId()));
        }
        sb.append("]");
        componentsBlock(sb, rocket, selected);
        simulationsBlock(sb, doc);
    }

    static void configBlock(StringBuilder sb, FlightConfiguration cfg, boolean isDefault) {
        sb.append("{\"id\": ").append(q(cfg.getId().toString()));
        sb.append(", \"name\": ").append(q(cfg.getName()));
        sb.append(", \"default\": ").append(isDefault);
        sb.append(", \"length_m\": ").append(num(cfg.getLength()));
        sb.append(", \"active_stages\": ").append(cfg.getActiveStageCount());
        sb.append(", \"structure\": ").append(body(MassCalculator.calculateStructure(cfg)));
        RigidBody launch = MassCalculator.calculateLaunch(cfg);
        sb.append(", \"launch\": ").append(body(launch));
        sb.append(", \"burnout\": ").append(body(MassCalculator.calculateBurnout(cfg)));
        sb.append(", \"motors_only\": ").append(body(MassCalculator.calculateMotor(cfg)));
        sb.append(", \"motors\": [");
        boolean first = true;
        for (MotorConfiguration mc : cfg.getActiveMotors()) {
            Motor m = mc.getMotor();
            if (m == null) continue;
            if (!first) sb.append(", ");
            first = false;
            RocketComponent mount = (RocketComponent) mc.getMount();
            sb.append("{\"mount_id\": ").append(q(mount.getID().toString()));
            sb.append(", \"mount\": ").append(q(mount.getName()));
            sb.append(", \"designation\": ").append(q(m.getDesignation()));
            sb.append(", \"digest\": ").append(q(m.getDigest()));
            sb.append(", \"count\": ").append(mc.getMotorCount());
            sb.append(", \"length_m\": ").append(num(m.getLength()));
            sb.append(", \"launch_mass_kg\": ").append(num(m.getLaunchMass()));
            sb.append(", \"burnout_mass_kg\": ").append(num(m.getBurnoutMass()));
            sb.append(", \"launch_cg_from_front_m\": ").append(num(m.getLaunchCGx()));
            sb.append(", \"burnout_cg_from_front_m\": ").append(num(m.getBurnoutCGx()));
            Coordinate p = mc.getPosition();
            sb.append(", \"position_rel_mount_m\": ").append(num(p.x));
            sb.append("}");
        }
        sb.append("]");
        try {
            FlightConditions fc = new FlightConditions(cfg);
            fc.setMach(MACH);
            fc.setAOA(0);
            fc.setTheta(0);
            fc.setRollRate(0);
            BarrowmanCalculator calc = new BarrowmanCalculator();
            WarningSet ws = new WarningSet();
            Coordinate cp = calc.getCP(cfg, fc, ws);
            double ref = fc.getRefLength();
            sb.append(", \"cp\": {\"x_m\": ").append(num(cp.x)).append(", \"cna\": ").append(num(cp.weight));
            sb.append(", \"ref_length_m\": ").append(num(ref));
            sb.append(", \"ref_area_m2\": ").append(num(fc.getRefArea()));
            double margin = (cp.weight > 1e-9 && ref > 0) ? (cp.x - launch.getCM().x) / ref : Double.NaN;
            sb.append(", \"margin_cal_launch\": ").append(num(margin));
            sb.append(", \"warnings\": ").append(q(String.valueOf(ws))).append("}");
        } catch (Throwable e) {
            sb.append(", \"cp_error\": ").append(q(e.toString()));
        }
        sb.append("}");
    }

    static void componentsBlock(StringBuilder sb, Rocket rocket, FlightConfiguration cfg) {
        sb.append(", \"components\": [");
        boolean first = true;
        for (RocketComponent c : rocket) {
            if (c == rocket) continue;
            if (!first) sb.append(", ");
            first = false;
            sb.append("{\"id\": ").append(q(c.getID().toString()));
            sb.append(", \"name\": ").append(q(c.getName()));
            sb.append(", \"type\": ").append(q(c.getClass().getSimpleName()));
            sb.append(", \"parent_id\": ").append(c.getParent() == null ? "null" : q(c.getParent().getID().toString()));
            sb.append(", \"massive\": ").append(c.isMassive());
            sb.append(", \"length_m\": ").append(num(c.getLength()));
            sb.append(", \"component_mass_kg\": ").append(num(c.getComponentMass()));
            Coordinate cg = c.getComponentCG();
            sb.append(", \"component_cg_local_m\": ").append(num(cg.x));
            sb.append(", \"mass_overridden\": ").append(c.isMassOverridden());
            sb.append(", \"long_unit_inertia\": ").append(num(c.getLongitudinalUnitInertia()));
            sb.append(", \"rot_unit_inertia\": ").append(num(c.getRotationalUnitInertia()));
            sb.append(", \"instances\": [");
            Coordinate[] locs = c.getComponentLocations();
            for (int i = 0; i < locs.length; i++) {
                if (i > 0) sb.append(", ");
                sb.append("[").append(num(locs[i].x)).append(", ").append(num(locs[i].y)).append(", ")
                  .append(num(locs[i].z)).append("]");
            }
            sb.append("]}");
        }
        sb.append("]");
        sb.append(", \"cm_analysis\": [");
        first = true;
        try {
            Map<Integer, CMAnalysisEntry> map = MassCalculator.getCMAnalysis(cfg);
            for (CMAnalysisEntry e : map.values()) {
                if (!first) sb.append(", ");
                first = false;
                String id = (e.source instanceof RocketComponent) ? ((RocketComponent) e.source).getID().toString()
                        : String.valueOf(e.source);
                sb.append("{\"name\": ").append(q(e.name)).append(", \"source_id\": ").append(q(id));
                sb.append(", \"each_mass_kg\": ").append(num(e.eachMass));
                sb.append(", \"total_mass_kg\": ").append(num(e.totalCM.weight));
                sb.append(", \"cg_x_m\": ").append(num(e.totalCM.x)).append("}");
            }
        } catch (Throwable ex) {
            sb.append("{\"error\": ").append(q(ex.toString())).append("}");
        }
        sb.append("]");
    }

    static void simulationsBlock(StringBuilder sb, OpenRocketDocument doc) {
        sb.append(", \"simulations\": [");
        boolean first = true;
        for (Simulation sim : doc.getSimulations()) {
            if (!first) sb.append(", ");
            first = false;
            sb.append("{\"name\": ").append(q(sim.getName()));
            sb.append(", \"config_id\": ").append(q(sim.getFlightConfigurationId().toString()));
            FlightData stored = sim.getSimulatedData();
            if (stored != null) sb.append(", \"stored_apogee_m\": ").append(num(stored.getMaxAltitude()));
            try {
                sim.simulate();
                FlightData d = sim.getSimulatedData();
                sb.append(", \"apogee_m\": ").append(num(d.getMaxAltitude()));
                sb.append(", \"max_velocity_ms\": ").append(num(d.getMaxVelocity()));
                sb.append(", \"time_to_apogee_s\": ").append(num(d.getTimeToApogee()));
                sb.append(", \"launch_rod_velocity_ms\": ").append(num(d.getLaunchRodVelocity()));
                sb.append(", \"warnings\": ").append(q(String.valueOf(sim.getSimulatedWarnings())));
            } catch (Throwable e) {
                sb.append(", \"error\": ").append(q(e.toString()));
            }
            sb.append("}");
        }
        sb.append("]");
    }

    static String body(RigidBody b) {
        Coordinate c = b.getCM();
        return "{\"mass_kg\": " + num(b.getMass()) + ", \"cg_m\": [" + num(c.x) + ", " + num(c.y) + ", "
                + num(c.z) + "], \"ixx\": " + num(b.getIxx()) + ", \"iyy\": " + num(b.getIyy())
                + ", \"izz\": " + num(b.getIzz()) + "}";
    }

    static String orVersion() {
        try (InputStream in = ORReference.class.getClassLoader().getResourceAsStream("build.properties")) {
            java.util.Properties p = new java.util.Properties();
            p.load(in);
            return p.getProperty("build.version", "?");
        } catch (Exception e) {
            return "?";
        }
    }

    static String sha256(File f) throws IOException {
        try (InputStream in = new FileInputStream(f)) {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] buf = new byte[65536];
            int n;
            while ((n = in.read(buf)) > 0) md.update(buf, 0, n);
            StringBuilder s = new StringBuilder();
            for (byte b : md.digest()) s.append(String.format("%02x", b));
            return s.toString();
        } catch (java.security.NoSuchAlgorithmException e) {
            throw new IOException(e);
        }
    }

    static String num(double v) {
        if (Double.isNaN(v) || Double.isInfinite(v)) return "null";
        return Double.toString(v).replace("E", "e");
    }

    static String q(String s) {
        if (s == null) return "null";
        StringBuilder b = new StringBuilder("\"");
        for (char ch : s.toCharArray()) {
            switch (ch) {
                case '"': b.append("\\\""); break;
                case '\\': b.append("\\\\"); break;
                case '\n': b.append("\\n"); break;
                case '\r': b.append("\\r"); break;
                case '\t': b.append("\\t"); break;
                default:
                    if (ch < 0x20) b.append(String.format("\\u%04x", (int) ch));
                    else b.append(ch);
            }
        }
        return b.append('"').toString();
    }
}
