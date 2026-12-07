package io.github.foadsf.holoscope.ui;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** G-UX-3 (docs/gates/UX.md): text sizes from tokens, all ≥ 12 sp; every text/background pair ≥ 4.5 : 1. */
public class UiStyleTest {
    private static final File MAIN = new File("src/main");
    private static final File UI = new File(MAIN, "java/io/github/foadsf/holoscope/ui");

    @Test
    public void textSizeTokensAreAtLeast12sp() {
        for (float sp : Style.TEXT_SIZES_SP) assertTrue("token " + sp + " sp", sp >= 12f);
    }

    @Test
    public void everyTextPairMeetsWcagAA() {
        for (int[] p : Style.TEXT_PAIRS) {
            double c = Style.worstContrast(p[0], p[1]);
            assertTrue(String.format("text %08X on %08X: %.2f", p[0], p[1], c), c >= 4.5);
        }
    }

    /**
     * Issue #123: the level's white ring vanished over a white card (docs/evidence/surface-mode/2026-12-05-phone/
     * 1_surface_mode.png). Every mark drawn on the live image stands out at 3 : 1 (WCAG 1.4.11, non-text) over a white
     * and over a black image, by itself or through its dark halo.
     */
    @Test
    public void overlayMarksStandOutOnWhiteAndBlack() {
        for (int m : Style.OVERLAY_MARKS) {
            for (int image : new int[]{0xFFFFFFFF, 0xFF000000}) {
                double c = Style.markContrast(m, Style.OVERLAY_HALO, image);
                assertTrue(String.format("mark %08X over %08X: %.2f", m, image, c), c >= 3.0);
            }
        }
    }

    @Test
    public void contrastFormulaMatchesWcag() {
        assertEquals(21.0, Style.contrast(0xFF000000, 0xFFFFFFFF), 1e-9);
        assertEquals(1.0, Style.contrast(0xFF777777, 0xFF777777), 1e-9);
        // #767676 on white is the classic 4.54 : 1 grey.
        assertEquals(4.54, Style.contrast(0xFF767676, 0xFFFFFFFF), 0.01);
    }

    /** Every setTextSize in ui/ and ScaleBarView goes through a Style token; no layout XML sets a size below 12 sp. */
    @Test
    public void textSizesComeFromTokens() throws IOException {
        assertTrue("run from the app module: " + UI.getAbsolutePath(), UI.isDirectory());
        List<File> src = new ArrayList<>();
        File[] ui = UI.listFiles((d, n) -> n.endsWith(".java"));
        if (ui != null) for (File f : ui) src.add(f);
        src.add(new File(MAIN, "java/io/github/foadsf/holoscope/ScaleBarView.java"));
        Pattern call = Pattern.compile("setTextSize\\(([^;]*)\\);");
        Pattern styleText = Pattern.compile("Style\\.text\\([^,]+,\\s*([^,]+),");
        List<String> bad = new ArrayList<>();
        for (File f : src) {
            String s = new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8);
            Matcher m = call.matcher(s);
            while (m.find()) {
                String arg = m.group(1);
                if (f.getName().equals("Style.java") && arg.contains("COMPLEX_UNIT_SP, sp")) continue;
                if (!tokensOnly(arg)) bad.add(f.getName() + ": " + m.group());
            }
            m = styleText.matcher(s);
            while (m.find()) if (!tokensOnly(m.group(1))) bad.add(f.getName() + ": " + m.group());
        }
        File res = new File(MAIN, "res");
        Pattern xmlSize = Pattern.compile("textSize=\"([0-9.]+)sp\"");
        File[] dirs = res.listFiles();
        if (dirs != null) for (File d : dirs) {
            File[] xs = d.listFiles((dd, n) -> n.endsWith(".xml"));
            if (xs != null) for (File x : xs) {
                Matcher m = xmlSize.matcher(new String(Files.readAllBytes(x.toPath()), StandardCharsets.UTF_8));
                while (m.find()) if (Float.parseFloat(m.group(1)) < 12f) bad.add(x.getName() + ": " + m.group());
            }
        }
        assertTrue("text sizes not from tokens: " + bad, bad.isEmpty());
    }

    /** An expression that names Style text tokens (possibly in a ternary or times a density) and no literal size. */
    private static boolean tokensOnly(String arg) {
        return arg.contains("TEXT_") && !arg.replaceAll("(Style\\.)?TEXT_[A-Z_]+", "").matches(".*\\d.*");
    }

    @Test
    public void shakeLevels() {
        assertEquals(0, ShakeMeterView.level(0.005f));
        assertEquals(1, ShakeMeterView.level(0.05f));
        assertEquals(2, ShakeMeterView.level(0.3f));
        assertEquals(0, ShakeMeterView.lit(0.001f));
        assertEquals(5, ShakeMeterView.lit(0.5f));
        assertTrue(ShakeMeterView.lit(0.02f) >= 1 && ShakeMeterView.lit(0.02f) <= 3);
    }
}
