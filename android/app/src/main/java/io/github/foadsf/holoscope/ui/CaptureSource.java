package io.github.foadsf.holoscope.ui;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

/**
 * Who took a gallery file: the user (the app's shutter) or an automated run (an intent: adb, the bench scripts, an
 * intent-armed shutter), by the field Report.source writes ("user" / "automated"). The image's own metadata decides
 * first, then its run's report; a file with neither (no report, or a report from before the field) is automated
 * unless its name is the UI shutter's: a capture prefix, the run id the shutter makes (yyyyMMdd-HHmmss) and an
 * optional output suffix. A preview or a derived image (RAW/HDR preview, Surface's height map and all-in-focus,
 * Stack's result) has its parent run's id in its name, so it follows that run's report. Pure.
 */
public final class CaptureSource {
    public static final String USER = "user", AUTOMATED = "automated";
    /** The names the shutter gives: photo_RUN.png/.jpg, photo_RUN_suffix.png, stitch_RUN.png, RUN from newRunId(). */
    static final Pattern UI_NAME = Pattern.compile("^(photo|stitch)_\\d{8}-\\d{6}(_[a-z]+)?\\.(png|jpg)$");

    private CaptureSource() {
    }

    /**
     * Run ids a gallery file may belong to, longest first: photo_grav_start.png gives grav_start, then grav;
     * photo_20261205-130333_hdr.png gives 20261205-130333_hdr, then 20261205-130333. Empty for other names.
     */
    public static List<String> runCandidates(String name) {
        List<String> out = new ArrayList<>();
        int dot = name.lastIndexOf('.');
        String stem = dot > 0 ? name.substring(0, dot) : name;
        String run;
        if (stem.startsWith("photo_")) run = stem.substring("photo_".length());
        else if (stem.startsWith("stitch_")) run = stem.substring("stitch_".length());
        else return out;
        while (!run.isEmpty()) {
            out.add(run);
            int u = run.lastIndexOf('_');
            if (u <= 0) break;
            run = run.substring(0, u);
        }
        return out;
    }

    /**
     * True for a user capture. imageSource: the "source" in the image's holoscope metadata, or null; reportSource: the
     * "source" of its run's report, or null when there is no report or it has no such field.
     */
    public static boolean isUser(String name, String imageSource, String reportSource) {
        if (imageSource != null) return USER.equals(imageSource);
        if (reportSource != null) return USER.equals(reportSource);
        return UI_NAME.matcher(name).matches();
    }
}
