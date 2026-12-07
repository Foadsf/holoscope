package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertSame;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.List;
import org.junit.Test;

/**
 * Issue #127: the calibration panel's drags are judged at the focus each was added at, not the focus in use when
 * Check or Save is pressed. A focus search, a focus drag or a nudge between drags changes the magnification, so drags
 * from two focus settings must be refused, and drags from one setting stored at that setting.
 */
public class InAppCalibrationFocusTest {
    private static final double THIN = 1000 / 2.73 * 0.96;

    /** Three drags as the app measures them when Check is pressed: each carries the focus in use then, 3.40 D. */
    private static List<InAppCalibration.Drag> measuredAt(double nowD) {
        double h = THIN;
        List<InAppCalibration.Drag> l = new ArrayList<>();
        for (double len : new double[]{30, 40, 45}) l.add(new InAppCalibration.Drag(len, len / h, 400, nowD));
        return l;
    }

    @Test
    public void dragsAddedAtTwoFocusSettingsAreRefused() {
        InAppCalibration.Result r = InAppCalibration.evaluate(
                InAppCalibration.atFocus(measuredAt(3.40), new double[]{2.73, 2.73, 3.40}), true, THIN);
        assertFalse(r.accepted);
        assertEquals("drags at more than one focus setting (2.73 and 3.40 D)", r.reason);
    }

    @Test
    public void dragsAddedAtOneSettingAreJudgedAtThatSetting() {
        InAppCalibration.Result r = InAppCalibration.evaluate(
                InAppCalibration.atFocus(measuredAt(3.40), new double[]{2.73, 2.73, 2.73}), true, THIN);
        assertTrue(r.reason, r.accepted);
        assertEquals(2.73, r.focusD, 0);
    }

    @Test
    public void aScriptedCalibrationKeepsTheMeasuredFocus() {
        List<InAppCalibration.Drag> m = measuredAt(2.73);
        assertSame(m, InAppCalibration.atFocus(m, null));
    }
}