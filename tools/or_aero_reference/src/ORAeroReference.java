// SPDX-License-Identifier: GPL-3.0-or-later
//
// tools/or_aero_reference/src/ORAeroReference.java - dev-only reference generator (PLAN 3 option F3, T12).
//
// Drives a locally installed OpenRocket 24.12 to write, for every .ork file given and every flight
// configuration, OpenRocket's zero-angle drag coefficient on a Mach grid: the total (CD and the axial CD),
// its friction, pressure and base parts, and the same per component (OpenRocket's force analysis), plus
// each component's CN_alpha and CP at Mach 0.3 to explain differences. Conditions: OpenRocket's default
// atmosphere (the FlightConditions defaults: standard sea-level air), AOA 0, roll angle 0, no rotation.
//
// Power on and power off: OpenRocket 24.12's aerodynamic calculator has no thrust or motor-state input
// (FlightConditions carries none), so it computes one drag curve, used by its simulations while the motor
// burns and after; the tool records that single curve and says so ("power_on_same_as_off": true).
//
// This file calls OpenRocket's (GPL-3.0-or-later) Java API, so it is licensed GPL-3.0-or-later like
// OpenRocket. It is never shipped, never imported by the engine and never linked into the app
// (verify_T12 X1). The app stays MIT. Separate from tools/or_reference, whose source is in T11's code hash.
//
// Usage: java -cp <OpenRocket-24.12.jar>;or_aero_reference.jar ORAeroReference <out.json> <source> <file.ork>...

import com.google.inject.AbstractModule;
import info.openrocket.core.aerodynamics.AerodynamicForces;
import info.openrocket.core.aerodynamics.BarrowmanCalculator;
import info.openrocket.core.aerodynamics.FlightConditions;
import info.openrocket.core.database.ComponentPresetDao;
import info.openrocket.core.database.ComponentPresetDatabase;
import info.openrocket.core.document.OpenRocketDocument;
import info.openrocket.core.file.GeneralRocketLoader;
import info.openrocket.core.logging.WarningSet;
import info.openrocket.core.models.atmosphere.AtmosphericConditions;
import info.openrocket.core.plugin.PluginModule;
import info.openrocket.core.rocketcomponent.FlightConfiguration;
import info.openrocket.core.rocketcomponent.FlightConfigurationId;
import info.openrocket.core.rocketcomponent.Rocket;
import info.openrocket.core.rocketcomponent.RocketComponent;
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

public final class ORAeroReference {

    static final double[] MACH = {0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.2,
                                  1.3, 1.5, 1.75, 2.0, 2.5, 3.0};
    static final double CP_MACH = 0.3;

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("usage: ORAeroReference <out.json> <source> <file.ork>...");
            System.exit(2);
        }
        long t0 = System.nanoTime();
        // As tools/or_reference (T11 rounds 3-4): the plugin module plus an empty preset database, so every
        // part keeps the geometry its file stores.
        OpenRocketCore.initialize(new PluginModule(), new AbstractModule() {
            @Override
            protected void configure() {
                bind(ComponentPresetDao.class).toInstance(new ComponentPresetDatabase());
            }
        });
        StringBuilder sb = new StringBuilder();
        sb.append("{\n  \"tool\": \"tools/or_aero_reference/ORAeroReference.java\",\n");
        sb.append("  \"source\": ").append(q(args[1])).append(",\n");
        sb.append("  \"openrocket_version\": ").append(q(orVersion())).append(",\n");
        sb.append("  \"java_version\": ").append(q(System.getProperty("java.version"))).append(",\n");
        sb.append("  \"conditions\": {\"aoa_rad\": 0, \"theta_rad\": 0, \"roll_rate\": 0, \"atmosphere\": \"FlightConditions default\"},\n");
        sb.append("  \"power_on_same_as_off\": true,\n");
        sb.append("  \"power_note\": \"OpenRocket 24.12's aerodynamic calculator has no thrust input: one drag curve for both\",\n");
        sb.append("  \"mach_grid\": [");
        for (int i = 0; i < MACH.length; i++) sb.append(i > 0 ? ", " : "").append(num(MACH[i]));
        sb.append("],\n  \"files\": [\n");
        for (int i = 2; i < args.length; i++) {
            File f = new File(args[i]);
            sb.append("    {\"file\": ").append(q(f.getName())).append(", \"sha256\": ").append(q(sha256(f)));
            try {
                fileBlock(sb, f);
            } catch (Throwable e) {
                sb.append(", \"error\": ").append(q(e.toString()));
            }
            sb.append("}").append(i + 1 < args.length ? ",\n" : "\n");
            System.out.println("or_aero_reference: " + f.getName());
        }
        sb.append("  ],\n  \"elapsed_s\": ").append(num((System.nanoTime() - t0) / 1e9)).append("\n}\n");
        try (Writer w = new OutputStreamWriter(Files.newOutputStream(new File(args[0]).toPath()), StandardCharsets.UTF_8)) {
            w.write(sb.toString());
        }
        System.exit(0);   // OpenRocket's loader threads are not daemons
    }

    static void fileBlock(StringBuilder sb, File f) throws Exception {
        GeneralRocketLoader loader = new GeneralRocketLoader(f);
        OpenRocketDocument doc = loader.load();
        Rocket rocket = doc.getRocket();
        sb.append(", \"rocket\": ").append(q(rocket.getName()));
        FlightConfiguration selected = rocket.getSelectedConfiguration();
        sb.append(", \"default_config\": ").append(q(selected.getId().toString()));
        List<FlightConfigurationId> ids = new ArrayList<>(rocket.getIds());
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
    }

    static FlightConditions conditions(FlightConfiguration cfg, double mach) {
        FlightConditions fc = new FlightConditions(cfg);
        fc.setMach(mach);
        fc.setAOA(0);
        fc.setTheta(0);
        fc.setRollRate(0);
        return fc;
    }

    static void configBlock(StringBuilder sb, FlightConfiguration cfg, boolean isDefault) {
        sb.append("{\"id\": ").append(q(cfg.getId().toString()));
        sb.append(", \"name\": ").append(q(cfg.getName()));
        sb.append(", \"default\": ").append(isDefault);
        sb.append(", \"length_m\": ").append(num(cfg.getLength()));
        sb.append(", \"length_aerodynamic_m\": ").append(num(cfg.getLengthAerodynamic()));
        sb.append(", \"ref_length_m\": ").append(num(cfg.getReferenceLength()));
        sb.append(", \"ref_area_m2\": ").append(num(cfg.getReferenceArea()));
        try {
            FlightConditions fc0 = conditions(cfg, CP_MACH);
            AtmosphericConditions at = fc0.getAtmosphericConditions();
            sb.append(", \"atmosphere\": {\"temperature_K\": ").append(num(at.getTemperature()))
              .append(", \"pressure_Pa\": ").append(num(at.getPressure()))
              .append(", \"density\": ").append(num(at.getDensity()))
              .append(", \"speed_of_sound\": ").append(num(at.getMachSpeed()))
              .append(", \"kinematic_viscosity\": ").append(num(at.getKinematicViscosity())).append("}");
            // per-component CN_alpha and CP at Mach 0.3 (to explain CERT-05 CP differences)
            BarrowmanCalculator calc = new BarrowmanCalculator();
            WarningSet ws = new WarningSet();
            Map<RocketComponent, AerodynamicForces> fa = calc.getForceAnalysis(cfg, fc0, ws);
            sb.append(", \"cp_components\": [");
            boolean first = true;
            for (Map.Entry<RocketComponent, AerodynamicForces> e : fa.entrySet()) {
                AerodynamicForces af = e.getValue();
                if (af == null) continue;
                Coordinate cp = af.getCP();
                if (!first) sb.append(", ");
                first = false;
                sb.append("{\"id\": ").append(q(e.getKey().getID().toString()));
                sb.append(", \"name\": ").append(q(e.getKey().getName()));
                sb.append(", \"type\": ").append(q(e.getKey().getClass().getSimpleName()));
                sb.append(", \"cna\": ").append(cp == null ? "null" : num(cp.weight));
                sb.append(", \"cp_x_m\": ").append(cp == null ? "null" : num(cp.x)).append("}");
            }
            sb.append("]");
            sb.append(", \"drag\": [");
            for (int i = 0; i < MACH.length; i++) {
                if (i > 0) sb.append(", ");
                dragPoint(sb, cfg, MACH[i]);
            }
            sb.append("]");
        } catch (Throwable e) {
            sb.append(", \"drag_error\": ").append(q(e.toString()));
        }
        sb.append("}");
    }

    static void dragPoint(StringBuilder sb, FlightConfiguration cfg, double mach) {
        FlightConditions fc = conditions(cfg, mach);
        BarrowmanCalculator calc = new BarrowmanCalculator();
        WarningSet ws = new WarningSet();
        AerodynamicForces tot = calc.getAerodynamicForces(cfg, fc, ws);
        sb.append("{\"mach\": ").append(num(mach));
        sb.append(", \"velocity_m_s\": ").append(num(fc.getVelocity()));
        sb.append(", \"cd\": ").append(num(tot.getCD()));
        sb.append(", \"cd_axial\": ").append(num(tot.getCDaxial()));
        sb.append(", \"friction_cd\": ").append(num(tot.getFrictionCD()));
        sb.append(", \"pressure_cd\": ").append(num(tot.getPressureCD()));
        sb.append(", \"base_cd\": ").append(num(tot.getBaseCD()));
        sb.append(", \"override_cd\": ").append(num(tot.getOverrideCD()));
        sb.append(", \"warnings\": ").append(q(String.valueOf(ws)));
        sb.append(", \"components\": [");
        BarrowmanCalculator calc2 = new BarrowmanCalculator();
        Map<RocketComponent, AerodynamicForces> fa = calc2.getForceAnalysis(cfg, conditions(cfg, mach), new WarningSet());
        boolean first = true;
        for (Map.Entry<RocketComponent, AerodynamicForces> e : fa.entrySet()) {
            AerodynamicForces af = e.getValue();
            if (af == null) continue;
            if (!first) sb.append(", ");
            first = false;
            sb.append("{\"id\": ").append(q(e.getKey().getID().toString()));
            sb.append(", \"type\": ").append(q(e.getKey().getClass().getSimpleName()));
            sb.append(", \"cd\": ").append(num(af.getCD()));
            sb.append(", \"friction_cd\": ").append(num(af.getFrictionCD()));
            sb.append(", \"pressure_cd\": ").append(num(af.getPressureCD()));
            sb.append(", \"base_cd\": ").append(num(af.getBaseCD()));
            sb.append(", \"override_cd\": ").append(num(af.getOverrideCD())).append("}");
        }
        sb.append("]}");
    }

    static String orVersion() {
        try (InputStream in = ORAeroReference.class.getClassLoader().getResourceAsStream("build.properties")) {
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
