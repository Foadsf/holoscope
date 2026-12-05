package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.Arrays;

import org.junit.Test;

/** G-UX-18: the calibration panel's line shows the in-app calibration's own refusal reason and its plane distance. */
public class CalibrationTextTest {
    private static InAppCalibration.Drag drag(double mm, double unit, double px) {
        return new InAppCalibration.Drag(mm, unit, px, 8.62);
    }

    @Test
    public void aRefusalShowsTheCalibrationsReasonWordForWord() {
        // the lead's gs4neg: 42 mm entered for the 40 mm mark
        InAppCalibration.Result r = InAppCalibration.evaluate(Arrays.asList(drag(35, 35 / 108.05, 370),
                drag(42, 40 / 108.05, 429), drag(45, 45 / 108.05, 490)), true, 110);
        assertEquals("Not calibrated: " + r.reason, MainActivity.calibrationText(r, false));
        assertTrue(r.reason, r.reason.startsWith("the drags disagree by"));
    }

    @Test
    public void anAcceptedCheckShowsThePlaneDistanceToTwoDecimals() {
        InAppCalibration.Result r = InAppCalibration.evaluate(Arrays.asList(drag(35, 35 / 108.02, 370),
                drag(40, 40 / 108.05, 429), drag(45, 45 / 108.08, 490)), true, 110);
        assertTrue(r.reason, r.accepted);
        String t = MainActivity.calibrationText(r, false);
        assertTrue(t, t.startsWith("Check passed: plane distance 108.05 mm at 8.62 D"));
        assertTrue(MainActivity.calibrationText(r, true).startsWith("Saved: plane distance 108.05 mm"));
    }

    @Test
    public void tooFewDragsIsTheCalibrationsCallNotThePanels() {
        InAppCalibration.Result r = InAppCalibration.evaluate(Arrays.asList(drag(35, 35 / 108.0, 370)), true, 110);
        assertEquals("Not calibrated: needs at least 3 drags, got 1", MainActivity.calibrationText(r, false));
    }
}
