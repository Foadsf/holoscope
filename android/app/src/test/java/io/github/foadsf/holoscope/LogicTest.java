package io.github.foadsf.holoscope;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.io.File;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/** Pure logic of the app: scale, camera choice, focus-peak fit, header layout, preview rotation, live stats. */
public class LogicTest {
    @Test
    public void scaleMatchesOpticsPy() {
        // python/holoscope/optics.py and docs/GATES.md: 31.16 µm at 10 D for 4.30 mm, 1.40 µm.
        assertEquals(31.158, ScaleModel.objectPixelUm(4.30, 1.40, 10.0), 0.001);
        assertTrue(Double.isNaN(ScaleModel.objectPixelUm(4.3, 1.4, 0)));
        assertTrue(Double.isNaN(ScaleModel.objectPixelUm(4.3, 1.4, 300)));  // inside the focal length
        // stream pitch: a 2016-wide stream of a 4032 array is 2.8 µm; a 2x crop to 2016 restores 1.4 µm
        assertEquals(2.8, ScaleModel.pitchUm(5.6448, 4032, 2016, 0), 1e-6);
        assertEquals(1.4, ScaleModel.pitchUm(5.6448, 4032, 2016, 2016), 1e-6);
        assertEquals(500, ScaleModel.niceBarUm(430), 0);
        assertEquals(2000, ScaleModel.niceBarUm(2600), 0);
        assertEquals(10, ScaleModel.niceBarUm(8), 0);
        assertEquals("2 mm", ScaleModel.format(2000));
        assertEquals("12.5 µm", ScaleModel.format(12.5));
    }

    @Test
    public void scaleGateGivesATierAndNoScaleWithoutAValidFocus() {
        double[] cal = {8.5};
        int locked = android.hardware.camera2.CaptureResult.CONTROL_AF_STATE_FOCUSED_LOCKED;
        int passive = android.hardware.camera2.CaptureResult.CONTROL_AF_STATE_PASSIVE_FOCUSED;
        ScaleGate.Tier C = ScaleGate.Tier.CALIBRATED, A = ScaleGate.Tier.APPROX, U = ScaleGate.Tier.UNKNOWN;
        // the 2026-12-04 screencap: autofocus unlocked in the dark at 0.03 D on a camera calibrated at 8.50 D
        assertEquals(U, ScaleGate.decide(0.03, false,
                android.hardware.camera2.CaptureResult.CONTROL_AF_STATE_PASSIVE_UNFOCUSED, cal, 10, false).tier);
        // negative controls: infinity or no focus distance
        assertEquals("focus at infinity or unknown", ScaleGate.decide(0, true, null, cal, 10, false).reason);
        assertEquals(U, ScaleGate.decide(Double.NaN, true, null, cal, 10, false).tier);
        // autofocus that has not locked, in every unsettled state and with no state reported, even at 8.50 D
        for (Integer s : new Integer[]{null, 0, 1, 3, 5, 6}) {
            ScaleGate.Verdict v = ScaleGate.decide(8.5, false, s, cal, 10, false);
            assertEquals(U, v.tier);
            assertEquals("autofocus not locked", v.reason);
        }
        // a locked focus far outside the calibrated settings
        assertEquals("focus 0.03 D is outside the calibrated 8.50\u20138.50 D",
                ScaleGate.decide(0.03, false, locked, cal, 10, false).reason);
        // CALIBRATED at a calibrated setting: locked, passive or manual; no reason
        assertEquals(C, ScaleGate.decide(8.5, false, locked, cal, 10, false).tier);
        assertEquals(C, ScaleGate.decide(8.5, false, passive, cal, 10, false).tier);
        assertEquals(null, ScaleGate.decide(8.5, true, null, cal, 10, false).reason);
        // boundary CALIBRATED | APPROX at FOCUS_MATCH_D = 0.02 D on both sides
        assertEquals(C, ScaleGate.decide(8.52, true, null, cal, 10, false).tier);
        assertEquals(C, ScaleGate.decide(8.48, true, null, cal, 10, false).tier);
        assertEquals(A, ScaleGate.decide(8.53, true, null, cal, 10, false).tier);
        assertEquals(A, ScaleGate.decide(8.47, true, null, cal, 10, false).tier);
        // boundary APPROX | UNKNOWN at M = 1.0 D beyond the calibrated range, both ends
        assertEquals(A, ScaleGate.decide(9.5, true, null, cal, 10, false).tier);
        assertEquals(U, ScaleGate.decide(9.51, true, null, cal, 10, false).tier);
        assertEquals(A, ScaleGate.decide(7.5, true, null, cal, 10, false).tier);
        assertEquals(U, ScaleGate.decide(7.49, true, null, cal, 10, false).tier);
        // the range spans several calibrated settings
        assertEquals(A, ScaleGate.decide(7.0, true, null, new double[]{6.0, 8.5}, 10, false).tier);
        assertEquals(C, ScaleGate.decide(6.0, true, null, new double[]{6.0, 8.5}, 10, false).tier);
        // no calibration: at best APPROX, within the lens's own range, if its focus distances are not uncalibrated
        assertEquals(A, ScaleGate.decide(0.03, false, locked, new double[0], 10, false).tier);
        assertEquals(U, ScaleGate.decide(8.5, true, null, new double[0], 10, true).tier);
        assertEquals(U, ScaleGate.decide(11, true, null, new double[0], 10, false).tier);
        // the same test decides where a calibrated height applies (Calibration.apply) and the CALIBRATED tier
        assertTrue(Calibration.focusMatches(8.5, 8.52) && !Calibration.focusMatches(8.5, 8.53));
    }

    @Test
    public void streamFieldFollowsTheZoomCropAndReducesToTheWholeImageAtZoomOne() {
        // the SM-N950F's wide: 4032 x 3024 active array, 1440 x 1080 preview, 4032 x 3024 photo
        double fArr = 3396.36;
        double[] whole = Plane.streamField(null, 4032, 3024, 1440, 1080);
        assertArrayEquals(new double[]{0, 0, 4032, 3024}, whole, 1e-9);
        Plane z1 = Plane.forField(1440, 1080, whole, 4032, 3024, fArr), old = Plane.forImage(1440, 1080, fArr * 1440 / 4032);
        assertArrayEquals(new double[]{old.cx, old.cy, old.norm, old.f}, new double[]{z1.cx, z1.cy, z1.norm, z1.f}, 1e-9);
        // the full-size photo is exactly the calibration photo's geometry
        Plane photo = Plane.forField(4032, 3024, Plane.streamField(null, 4032, 3024, 4032, 3024), 4032, 3024, fArr);
        assertArrayEquals(new double[]{2015.5, 1511.5, 2520, fArr},
                new double[]{photo.cx, photo.cy, photo.norm, photo.f}, 1e-9);
        // 2x zoom: a centred crop half as wide; focal length and distortion radius double in preview px, centre stays
        double[] crop2 = Plane.streamField(new int[]{1008, 756, 2016, 1512}, 4032, 3024, 1440, 1080);
        Plane z2 = Plane.forField(1440, 1080, crop2, 4032, 3024, fArr);
        assertArrayEquals(new double[]{719.5, 539.5, 2 * z1.norm, 2 * z1.f},
                new double[]{z2.cx, z2.cy, z2.norm, z2.f}, 1e-9);
        // an off-centre crop moves the principal point out of the stream's centre
        Plane off = Plane.forField(1440, 1080, Plane.streamField(new int[]{0, 0, 2016, 1512}, 4032, 3024, 1440, 1080),
                4032, 3024, fArr);
        assertEquals(2016 * (1440 / 2016.0) - 0.5, off.cx, 1e-9);
        // a 16:9 stream shows the 4:3 array's middle band
        assertArrayEquals(new double[]{0, 378, 4032, 2268}, Plane.streamField(null, 4032, 3024, 1920, 1080), 1e-9);
        // a calibrated lens follows the crop (it was fitted on a full-field 4032 px photo); without a field, width only
        assertEquals(2 * z1.lensFocalPx(3396.36, 4032, 1440), z2.lensFocalPx(3396.36, 4032, 1440), 1e-9);
        assertEquals(3396.36 * 1440 / 4032, Plane.forImage(1440, 1080, 1).lensFocalPx(3396.36, 4032, 1440), 1e-9);
        // the overlay's normalised buffer coordinates: edges at -0.5 and w - 0.5 px
        assertEquals(-0.5, PlaneMeasureEngine.toPx(0f, 1440), 1e-12);
        assertEquals(1439.5, PlaneMeasureEngine.toPx(1f, 1440), 1e-12);
    }

    @Test
    public void levelBubbleGoesToTheHighSideInEveryDisplayRotation() {
        // the phone's right edge is low: the accelerometer reads up-and-left (-x) in device axes
        double[] a = {-1, 0, 9.7};
        // natural orientation: the high side is screen left
        assertArrayEquals(new double[]{-1, 0}, MainActivity.screenGravity(a, 0), 1e-12);
        // display at 90 (device turned counter-clockwise): the device's right edge is the screen's top, so low is up
        // and the bubble goes down
        assertArrayEquals(new double[]{0, 1}, MainActivity.screenGravity(a, 90), 1e-12);
        assertArrayEquals(new double[]{1, 0}, MainActivity.screenGravity(a, 180), 1e-12);
        // reverse landscape, as the test phone runs: the device's right edge is the screen's bottom
        assertArrayEquals(new double[]{0, -1}, MainActivity.screenGravity(a, 270), 1e-12);
        // the device's top edge low reads -y: in the natural orientation the bubble goes down (screen +y)
        assertArrayEquals(new double[]{0, 1}, MainActivity.screenGravity(new double[]{0, -1, 9.7}, 0), 1e-12);
    }

    @Test
    public void poseTurnsWithGravityAsTheTwinDoes() {
        // python: rotate_like(unit([0.2, 0.1, 1]), unit([-0.1, 0.3, 1]), unit([0.25, 0, 1]))
        double[] a = Calibration.unit(new double[]{0.2, 0.1, 1.0}), b = Calibration.unit(new double[]{-0.1, 0.3, 1.0});
        double[] n = Calibration.unit(new double[]{0.25, 0.0, 1.0});
        assertArrayEquals(new double[]{-0.04461040266746354, 0.19373967883532855, 0.9800381874287502},
                Calibration.rotateLike(a, b, n), 1e-12);
        assertArrayEquals(b, Calibration.rotateLike(a, b, a), 1e-12);
        assertArrayEquals(n, Calibration.rotateLike(a, a, n), 1e-12);
    }

    @Test
    public void storedPoseGoesStaleBeyondHalfADegreeOfTilt() {
        double[] g0 = {0, 0, 1}, n = Calibration.unit(new double[]{0.25, 0.0, 1.0});
        // gravity turned by 0.49 degrees since the pose's photo: the pose applies, turned as gravity turned
        Plane fresh = new Plane();
        double a = Math.toRadians(0.49);
        fresh.down = fresh.gravityDown = new double[]{Math.sin(a), 0, Math.cos(a)};
        Calibration.applyPose(fresh, n, g0);
        assertEquals(0.49, fresh.poseMovedDeg, 1e-9);
        assertEquals(null, fresh.poseStale);
        assertEquals(true, fresh.fromImage);
        assertArrayEquals(Calibration.rotateLike(g0, fresh.gravityDown, n), fresh.down, 1e-12);
        // 0.51 degrees: stale; the plane stays gravity-normal and says why
        Plane stale = new Plane();
        double b = Math.toRadians(0.51);
        double[] g1 = {Math.sin(b), 0, Math.cos(b)};
        stale.down = stale.gravityDown = g1;
        Calibration.applyPose(stale, n, g0);
        assertEquals(0.51, stale.poseMovedDeg, 1e-9);
        assertEquals("pose stale: moved 0.51°", stale.poseStale);
        assertEquals(false, stale.fromImage);
        assertArrayEquals(g1, stale.down, 0);
        // the bench as left on 2026-12-05: 0.72 degrees against the stored pose
        assertEquals("pose stale: moved 0.72°", Calibration.poseStale(0.72));
        assertEquals(null, Calibration.poseStale(Calibration.POSE_STALE_DEG));
        // no gravity at capture: nothing checked, the pose not applied
        Plane none = new Plane();
        Calibration.applyPose(none, n, g0);
        assertEquals(null, none.poseStale);
        assertEquals(false, none.fromImage);
        assertEquals(true, Double.isNaN(none.poseMovedDeg));
        assertArrayEquals(new double[]{0, 0, 1}, none.down, 0);
        // the tiers: a stale pose takes a calibrated setting down to APPROX with the reason; it changes nothing else
        double[] cal = {8.5};
        assertEquals(ScaleGate.Tier.CALIBRATED, ScaleGate.decide(8.5, true, null, cal, 10, false, null).tier);
        assertEquals(ScaleGate.Tier.CALIBRATED, ScaleGate.decide(8.5, true, null, cal, 10, false, fresh.poseStale).tier);
        ScaleGate.Verdict v = ScaleGate.decide(8.5, true, null, cal, 10, false, stale.poseStale);
        assertEquals(ScaleGate.Tier.APPROX, v.tier);
        assertEquals("approximate only: pose stale: moved 0.51°", v.reason);
        assertEquals("approximate only: no calibration at 8.00 D",
                ScaleGate.decide(8.0, true, null, cal, 10, false, stale.poseStale).reason);
        assertEquals(ScaleGate.Tier.UNKNOWN, ScaleGate.decide(0, true, null, cal, 10, false, stale.poseStale).tier);
    }

    private static List<InAppCalibration.Drag> drags(double h, double... lengths) {
        // each drag measures its length exactly at plane distance h: unit length L / h, 400 px, at 8.50 D
        List<InAppCalibration.Drag> l = new ArrayList<>();
        for (double len : lengths) l.add(new InAppCalibration.Drag(len, len / h, 400, 8.5));
        return l;
    }

    @Test
    public void inAppCalibrationAcceptsOnlyConsistentPlausibleDrags() {
        double thin = 113.0;  // 1000 / 8.5 * cos(16 deg)
        InAppCalibration.Result ok = InAppCalibration.evaluate(drags(107.5, 30, 40, 45), true, thin);
        assertEquals(true, ok.accepted);
        assertEquals(107.5, ok.heightMm, 1e-9);
        assertEquals(0, ok.spread, 1e-12);
        // (a) count, autofocus, one focus setting
        assertEquals(false, InAppCalibration.evaluate(drags(107.5, 30, 40), true, thin).accepted);
        assertEquals("needs a manual focus (autofocus is on)",
                InAppCalibration.evaluate(drags(107.5, 30, 40, 45), false, thin).reason);
        List<InAppCalibration.Drag> two = drags(107.5, 30, 40);
        two.add(new InAppCalibration.Drag(45, 45 / 107.5, 400, 8.53));
        assertEquals(false, InAppCalibration.evaluate(two, true, thin).accepted);
        two.set(2, new InAppCalibration.Drag(45, 45 / 107.5, 400, 8.52));
        assertEquals(true, InAppCalibration.evaluate(two, true, thin).accepted);
        // (b) 300 px passes, 299 px refuses
        List<InAppCalibration.Drag> s = drags(107.5, 30, 40);
        s.add(new InAppCalibration.Drag(45, 45 / 107.5, 300, 8.5));
        assertEquals(true, InAppCalibration.evaluate(s, true, thin).accepted);
        s.set(2, new InAppCalibration.Drag(45, 45 / 107.5, 299, 8.5));
        assertEquals("drag 3 is 299 px; each needs at least 300 px", InAppCalibration.evaluate(s, true, thin).reason);
        // (c) one length three times refuses: a length entered wrong the same way in every drag would pass otherwise
        assertEquals("needs at least two different lengths",
                InAppCalibration.evaluate(drags(107.5, 40, 40, 40), true, thin).reason);
        // (d) agreement: a range of exactly 1.0 % of the median passes, 1.01 % refuses
        List<InAppCalibration.Drag> d = drags(100.0, 30, 40);
        d.add(new InAppCalibration.Drag(45, 45 / 101.0, 400, 8.5));
        InAppCalibration.Result edge = InAppCalibration.evaluate(d, true, thin);
        assertEquals(0.010, edge.spread, 1e-12);
        assertEquals(true, edge.accepted);
        d.set(2, new InAppCalibration.Drag(45, 45 / 101.01, 400, 8.5));
        assertEquals(false, InAppCalibration.evaluate(d, true, thin).accepted);
        // the negative control of the gate: 42 mm entered for a 40 mm interval is refused under (d)
        List<InAppCalibration.Drag> wrong = drags(107.5, 30, 45);
        wrong.add(new InAppCalibration.Drag(42, 40 / 107.5, 400, 8.5));
        InAppCalibration.Result w = InAppCalibration.evaluate(wrong, true, thin);
        assertEquals(false, w.accepted);
        assertEquals(true, w.reason.startsWith("the drags disagree by 5.00 %"));
        // (e) plausibility: 20 % from the thin lens passes, more refuses (an inch entered as mm, 25.4x, is far out)
        assertEquals(true, InAppCalibration.evaluate(drags(thin * 1.2, 30, 40, 45), true, thin).accepted);
        assertEquals(false, InAppCalibration.evaluate(drags(thin * 1.2001, 30, 40, 45), true, thin).accepted);
        assertEquals(true, InAppCalibration.evaluate(drags(thin * 0.8, 30, 40, 45), true, thin).accepted);
        assertEquals(false, InAppCalibration.evaluate(drags(thin * 25.4, 30, 40, 45), true, thin).accepted);
    }

    @Test
    public void inAppHeightGoesStaleWithTiltAndGivesTheTiers() {
        double[] cal = {8.5};
        // a height stored with gravity g0; at capture gravity has turned 0.49 or 0.51 degrees
        double[] g0 = {0, 0, 1};
        Plane fresh = new Plane();
        double a = Math.toRadians(0.49);
        fresh.down = fresh.gravityDown = new double[]{Math.sin(a), 0, Math.cos(a)};
        Calibration.heightStale(fresh, g0);
        assertEquals(null, fresh.poseStale);
        assertEquals(0.49, fresh.poseMovedDeg, 1e-9);
        assertEquals(ScaleGate.Tier.CALIBRATED, ScaleGate.decide(8.5, true, null, cal, 10, false, fresh.poseStale).tier);
        Plane stale = new Plane();
        double b = Math.toRadians(0.51);
        stale.down = stale.gravityDown = new double[]{Math.sin(b), 0, Math.cos(b)};
        Calibration.heightStale(stale, g0);
        assertEquals("pose stale: moved 0.51°", stale.poseStale);
        ScaleGate.Verdict v = ScaleGate.decide(8.5, true, null, cal, 10, false, stale.poseStale);
        assertEquals(ScaleGate.Tier.APPROX, v.tier);
        assertEquals("approximate only: pose stale: moved 0.51°", v.reason);
        // a stale pose found first keeps its reason
        Plane both = new Plane();
        both.down = both.gravityDown = new double[]{Math.sin(b), 0, Math.cos(b)};
        both.poseStale = "pose stale: moved 0.90°";
        both.poseMovedDeg = 0.9;
        Calibration.heightStale(both, g0);
        assertEquals("pose stale: moved 0.90°", both.poseStale);
        // no gravity at capture: nothing checked
        Plane none = new Plane();
        Calibration.heightStale(none, g0);
        assertEquals(null, none.poseStale);
        // the rest of G-SCALE-0 after an in-app calibration at 8.50 D
        assertEquals(ScaleGate.Tier.APPROX, ScaleGate.decide(8.53, true, null, cal, 10, false, null).tier);
        assertEquals(ScaleGate.Tier.UNKNOWN, ScaleGate.decide(9.51, true, null, cal, 10, false, null).tier);
        assertEquals(ScaleGate.Tier.UNKNOWN, ScaleGate.decide(8.5, false, null, cal, 10, false, null).tier);
    }

    /** A plane at capture with gravity turned deg degrees (about y) from {0, 0, 1}. */
    private static Plane capturedAt(double deg) {
        Plane p = new Plane();
        double a = Math.toRadians(deg);
        p.down = p.gravityDown = new double[]{Math.sin(a), 0, Math.cos(a)};
        return p;
    }

    private static org.json.JSONObject height(String planeFrom, double spread) throws Exception {
        org.json.JSONObject h = new org.json.JSONObject().put("focus_d", 8.62).put("height_mm", 108.1)
                .put("run_id", "s").put("gravity_ref", new org.json.JSONArray().put(0).put(0).put(1));
        if (planeFrom != null) h.put("plane_from", planeFrom).put("spread", spread);
        return h;
    }

    private static ScaleGate.Verdict tier(Plane p) {
        return ScaleGate.decide(8.62, true, null, new double[]{8.62}, 10, false, p.demoteReason());
    }

    @Test
    public void inAppHeightAppliesOnlyOnThePlaneModelItWasMeasuredOn() throws Exception {
        // an image pose fitted on an earlier bench: gravity was then 16° away from now, so it is stale
        double[] oldN = {0.278, 0.0135, 0.960}, oldG = {0.273, 0.0416, 0.961};
        // a stale image pose with a fresh "gravity" height: CALIBRATED on the gravity-normal plane
        Plane p = capturedAt(0.49);
        Calibration.applyPose(p, oldN, oldG);
        assertTrue(p.poseStale != null && !p.fromImage);
        Calibration.applyHeight(p, height("gravity", 0.003));
        assertEquals(ScaleGate.Tier.CALIBRATED, tier(p).tier);
        assertEquals(null, p.poseStale);
        assertEquals(0.49, p.poseMovedDeg, 1e-9);  // from the height's own gravity_ref, not the pose's
        assertArrayEquals(p.gravityDown, p.down, 0);
        assertEquals("ruler_calibration", p.source);
        assertEquals("gravity", p.heightUsed.getString("plane_from"));
        assertEquals(0.003, p.heightUsed.getDouble("spread"), 0);
        // past POSE_STALE_DEG from the height's gravity_ref: APPROX
        Plane q = capturedAt(0.51);
        Calibration.applyPose(q, oldN, oldG);
        Calibration.applyHeight(q, height("gravity", 0.003));
        assertEquals("approximate only: pose stale: moved 0.51°", tier(q).reason);
        assertEquals(ScaleGate.Tier.APPROX, tier(q).tier);
        // a fresh image pose does not take a "gravity" height off the gravity plane
        Plane f = capturedAt(0);
        Calibration.applyPose(f, new double[]{0.1, 0, 0.995}, new double[]{0, 0, 1});
        assertTrue(f.fromImage);
        Calibration.applyHeight(f, height("gravity", 0.003));
        assertTrue(!f.fromImage);
        assertArrayEquals(f.gravityDown, f.down, 0);
        assertEquals(ScaleGate.Tier.CALIBRATED, tier(f).tier);
        // the spread bound on the gravity plane: 0.5 % passes, 0.51 % does not
        Plane s0 = capturedAt(0);
        Calibration.applyHeight(s0, height("gravity", 0.005));
        assertEquals(ScaleGate.Tier.CALIBRATED, tier(s0).tier);
        Plane s1 = capturedAt(0);
        Calibration.applyHeight(s1, height("gravity", 0.0051));
        assertEquals(ScaleGate.Tier.APPROX, tier(s1).tier);
        assertEquals("approximate only: calibration spread 0.51 % over 0.5 % on the gravity plane", tier(s1).reason);
        // no gravity at capture: nothing to check the height's pose against
        Plane ng = new Plane();
        Calibration.applyHeight(ng, height("gravity", 0.003));
        assertEquals(ScaleGate.Tier.APPROX, tier(ng).tier);
        // an "image" height with a stale pose: APPROX, the pose's reason
        Plane i = capturedAt(0);
        Calibration.applyPose(i, oldN, oldG);
        Calibration.applyHeight(i, height("image", 0.003));
        assertEquals(ScaleGate.Tier.APPROX, tier(i).tier);
        assertTrue(tier(i).reason.startsWith("approximate only: pose stale: moved 16."));
        // an "image" height with no image pose applied: APPROX
        Plane i0 = capturedAt(0);
        Calibration.applyHeight(i0, height("image", 0.003));
        assertEquals("approximate only: calibrated on the image plane, and no image pose applies", tier(i0).reason);
        // an "image" height on a fresh image pose: CALIBRATED on the image plane
        Plane i1 = capturedAt(0);
        Calibration.applyPose(i1, new double[]{0.1, 0, 0.995}, new double[]{0, 0, 1});
        Calibration.applyHeight(i1, height("image", 0.003));
        assertTrue(i1.fromImage);
        assertEquals(ScaleGate.Tier.CALIBRATED, tier(i1).tier);
        // a height without plane_from (a computer calibration) behaves as before: a stale pose takes it to APPROX
        Plane l = capturedAt(0);
        Calibration.applyPose(l, oldN, oldG);
        Calibration.applyHeight(l, height(null, Double.NaN));
        assertEquals(ScaleGate.Tier.APPROX, tier(l).tier);
        assertTrue(l.heightUsed.isNull("plane_from"));
        assertNull(Calibration.gravitySpreadLimit(Double.NaN));
    }

    /** A bracket around dCal scored by a parabola peaking at p (exact for FocusSearch.peak's three-point fit). */
    private static FocusCheck.Result checkPeakingAt(double dCal, double p, double[] accel) {
        float[] s = FocusCheck.bracket(dCal);
        double[] v = new double[s.length];
        for (int i = 0; i < s.length; i++) v[i] = 20 - 30 * (s[i] - p) * (s[i] - p);
        return FocusCheck.evaluate("0", dCal, dCal, accel, s, v);
    }

    @Test
    public void focusCheckNeedsTheSpecimenSharpAtTheCalibratedSetting() {
        double d = 8.62, tol = FocusCheck.SHARP_TOL * d;
        float[] b = FocusCheck.bracket(d);
        assertEquals(11, b.length);
        assertEquals(d - 0.30, b[0], 1e-5);
        assertEquals(d + 0.30, b[10], 1e-5);
        assertEquals(0.06, b[1] - b[0], 1e-5);
        // the tolerance's boundary: exactly SHARP_TOL · D_cal passes, just over fails (either side)
        assertTrue(checkPeakingAt(d, d + tol, null).pass);
        assertTrue(checkPeakingAt(d, d - tol, null).pass);
        FocusCheck.Result over = checkPeakingAt(d, d + tol + 1e-6, null);
        assertTrue(!over.pass);
        assertEquals("not sharp at 8.62 D: best focus 8.66 D (+0.043 D, at most ±0.043 D)", over.reason);
        FocusCheck.Result under = checkPeakingAt(d, d - 0.21, null);
        assertEquals("not sharp at 8.62 D: best focus 8.41 D (−0.210 D, at most ±0.043 D)", under.reason);
        assertEquals(-0.21, under.offsetD(), 1e-6);
        // a peak at either end of the bracket, or a flat curve: no peak inside it
        assertEquals("no focus peak within ±0.30 D of 8.62 D", checkPeakingAt(d, d + 1.0, null).reason);
        assertEquals("no focus peak within ±0.30 D of 8.62 D", checkPeakingAt(d, d - 1.0, null).reason);
        double[] flat = new double[b.length];
        java.util.Arrays.fill(flat, 7);
        assertTrue(!FocusCheck.evaluate("0", d, d, null, b, flat).pass);
        assertTrue(!FocusCheck.evaluate("0", d, d, null, new float[0], new double[0]).pass);
        // noise over a faint curve: the fall over half the bracket is under 3 residual RMS, so no peak
        double[] noisy = new double[b.length], clear = new double[b.length];
        for (int i = 0; i < b.length; i++) {
            double x = b[i] - d;
            noisy[i] = 7 + 0.05 * (i % 2 == 0 ? 1 : -1) - 0.1 * x * x;  // fall 0.009, RMS about 0.05
            clear[i] = 7 + 0.05 * (i % 2 == 0 ? 1 : -1) - 5 * x * x;    // fall 0.45: well above 3 RMS
        }
        FocusCheck.Result nr = FocusCheck.evaluate("0", d, d, null, b, noisy);
        assertEquals("no focus peak within ±0.30 D of 8.62 D", nr.reason);
        FocusCheck.Result cr = FocusCheck.evaluate("0", d, d, null, b, clear);
        assertTrue(cr.reason, cr.pass);
        assertTrue(-cr.fitA * 0.09 >= 3 * cr.fitRms);
        // dropped steps: 9 of 11 kept still judges, 8 of 11 is no peak
        float[] s9 = new float[9], s8 = new float[8];
        double[] v9 = new double[9], v8 = new double[8];
        for (int i = 0, k = 0; i < b.length; i++) {
            if (i == 3 || i == 7) continue;
            s9[k] = b[i];
            v9[k++] = clear[i];
        }
        System.arraycopy(s9, 0, s8, 0, 4);
        System.arraycopy(s9, 5, s8, 4, 4);
        System.arraycopy(v9, 0, v8, 0, 4);
        System.arraycopy(v9, 5, v8, 4, 4);
        assertTrue(FocusCheck.evaluate("0", d, d, null, s9, v9).pass);
        assertEquals("no focus peak within ±0.30 D of 8.62 D", FocusCheck.evaluate("0", d, d, null, s8, v8).reason);
    }

    @Test
    public void focusSearchCountsOnlySettledSamples() {
        float step = 8.00f;
        // its own result two after the request, STATIONARY, within 0.03 D of the step (plus the start offset)
        assertTrue(FocusSearch.settled(12, 10, 0, 8.03f, step));
        assertTrue(FocusSearch.settled(12, 10, null, 7.97f, step));  // no lens state reported
        assertTrue(FocusSearch.settled(12, 10, 0, 8.12f, step + 0.10f));
        // too soon, still moving, too far from the step, or no focus reported
        assertTrue(!FocusSearch.settled(11, 10, 0, 8.00f, step));
        assertTrue(!FocusSearch.settled(12, 10, 1, 8.00f, step));
        assertTrue(!FocusSearch.settled(12, 10, 0, 8.031f, step));
        assertTrue(!FocusSearch.settled(12, 10, 0, 7.969f, step));
        assertTrue(!FocusSearch.settled(12, 10, 0, null, step));
        // the fine pass: ±0.5 D around the coarse peak, inside the lens's range
        float[] r = FocusSearch.fineRange(7.2, 10);
        assertEquals(6.7, r[0], 1e-6);
        assertEquals(7.7, r[1], 1e-6);
        r = FocusSearch.fineRange(0.2, 10);
        assertEquals(0, r[0], 0);
        assertEquals(0.7, r[1], 1e-6);
        r = FocusSearch.fineRange(9.8, 10);
        assertEquals(9.3, r[0], 1e-6);
        assertEquals(10, r[1], 0);
        // the fine pass centres on the best coarse step; a peak there at 0 D or the lens's nearest focus is flagged
        float[] c = {0, 0.5f, 1, 1.5f};
        assertEquals(1, FocusSearch.bestStep(c, new double[]{1, 2, 5, 3}), 0);
        assertTrue(Double.isNaN(FocusSearch.bestStep(new float[0], new double[0])));
        float[] f = {9.5f, 9.6f, 9.8f, 10};
        assertTrue(FocusSearch.atRangeEnd(f, new double[]{1, 2, 3, 4}, 9.5f, 10, 10));
        assertTrue(!FocusSearch.atRangeEnd(f, new double[]{4, 3, 2, 1}, 9.5f, 10, 10));  // the pass's low end is not 0 D
        assertTrue(!FocusSearch.atRangeEnd(f, new double[]{1, 3, 2, 1}, 9.5f, 10, 10));
        assertTrue(FocusSearch.atRangeEnd(c, new double[]{5, 3, 2, 1}, 0, 1.5f, 10));
        assertTrue(!FocusSearch.atRangeEnd(new float[0], new double[0], 0, 1.5f, 10));
        assertEquals(21, FocusSearch.COARSE_STEPS);
        assertEquals(11, FocusSearch.FINE_STEPS);
    }

    @Test
    public void focusCheckCountsOnlyWhereAndWhileItWasMade() throws Exception {
        double d = 8.62;
        double[] g0 = {0, 0, 9.81};
        FocusCheck.Result ok = checkPeakingAt(d, d, g0);
        assertTrue(ok.pass);
        // autofocus locked needs no check
        assertNull(FocusCheck.limit(null, "0", d, d, false, g0));
        // a manual calibrated setting with no check, another camera's, or another setting's
        assertEquals("focus not checked at 8.62 D", FocusCheck.limit(null, "0", d, d, true, g0));
        assertEquals("focus not checked at 8.62 D", FocusCheck.limit(ok, "1", d, d, true, g0));
        assertNull(FocusCheck.limit(ok, "0", d, d, true, g0));
        assertNull(FocusCheck.limit(ok, "0", d, d + 0.02, true, g0));
        assertEquals("focus not checked at 8.62 D", FocusCheck.limit(ok, "0", d, d + 0.03, true, g0));
        // gravity turned since the check: 0.49° still counts, 0.51° does not
        double a = Math.toRadians(0.49), c = Math.toRadians(0.51);
        assertNull(FocusCheck.limit(ok, "0", d, d, true, new double[]{9.81 * Math.sin(a), 0, 9.81 * Math.cos(a)}));
        assertEquals("focus check stale: moved 0.51° since",
                FocusCheck.limit(ok, "0", d, d, true, new double[]{9.81 * Math.sin(c), 0, 9.81 * Math.cos(c)}));
        // a failed check gives its reason; through the plane it takes CALIBRATED to APPROX (a stale pose first)
        FocusCheck.Result bad = checkPeakingAt(d, d - 0.21, g0);
        Plane p = new Plane();
        p.sharpLimit = FocusCheck.limit(bad, "0", d, d, true, g0);
        ScaleGate.Verdict v = ScaleGate.decide(d, true, null, new double[]{d}, 10, false, p.demoteReason());
        assertEquals(ScaleGate.Tier.APPROX, v.tier);
        assertEquals("approximate only: not sharp at 8.62 D: best focus 8.41 D (−0.210 D, at most ±0.043 D)", v.reason);
        p.poseStale = "pose stale: moved 0.74°";
        assertEquals("pose stale: moved 0.74°", p.demoteReason());
        Plane q = new Plane();
        q.sharpLimit = FocusCheck.limit(ok, "0", d, d, true, g0);
        assertEquals(ScaleGate.Tier.CALIBRATED,
                ScaleGate.decide(d, true, null, new double[]{d}, 10, false, q.demoteReason()).tier);
        assertEquals(0.0, ok.toJson().getDouble("offset_d"), 1e-6);
        assertEquals(11, ok.toJson().getJSONArray("scores").length());
    }

    @Test
    public void chooserPrefersCalibratedCloseFocusAndKeepsFallbacks() {
        List<CameraChooser.Lens> l = new ArrayList<>();
        // A bridged camera that claims tiny pixels but has no manual sensor and an uncalibrated focuser.
        l.add(new CameraChooser.Lens("2", true, false, false, false, 10, 4.2, 0.79, 1));
        l.add(new CameraChooser.Lens("1", false, true, true, false, 10, 2.95, 1.23, 1));
        l.add(new CameraChooser.Lens("0", true, true, true, true, 10, 4.3, 1.4, 2));
        l.add(new CameraChooser.Lens("3", true, true, true, false, 5, 6.0, 1.0, 2));  // tele, focuses at 200 mm
        List<CameraChooser.Lens> r = CameraChooser.rank(l);
        assertEquals("0", r.get(0).id);   // 31 µm beats the tele's 32 µm at its closest focus
        assertEquals("3", r.get(1).id);
        assertEquals("2", r.get(2).id);   // untrusted, but still a fallback
        assertEquals("1", r.get(3).id);   // front last
    }

    /** The test phone's shape: camera 0 the real wide, camera 2 a bridge whose characteristics claim a better sensor. */
    private static List<CameraChooser.Lens> fakeBridge() {
        List<CameraChooser.Lens> l = new ArrayList<>();
        l.add(new CameraChooser.Lens("0", true, true, true, true, 10, 4.3, 1.4, 2));
        l.add(new CameraChooser.Lens("1", false, true, true, false, 10, 2.95, 1.23, 1));
        l.add(new CameraChooser.Lens("2", true, true, true, false, 10, 6.0, 0.8, 2));
        return l;
    }

    @Test
    public void measuredObjectPixelBeatsAClaimedOne() {
        List<CameraChooser.Lens> l = fakeBridge();
        CameraChooser.Lens wide = l.get(0), bridge = l.get(2);
        assertTrue(bridge.closestObjectPixelUm() < wide.closestObjectPixelUm());  // the claim wins on paper
        java.util.Map<String, CameraChooser.Measured> m = new java.util.HashMap<>();
        m.put("2", new CameraChooser.Measured(42.2, "docs/evidence/G-CAM/x"));
        assertTrue(42.2 > wide.closestObjectPixelUm());
        List<CameraChooser.Lens> r = CameraChooser.rank(l, m);
        assertEquals("0", r.get(0).id);  // the measured 42.2 µm loses to the wide's 31 µm
        assertEquals("2", r.get(1).id);
        assertEquals("1", r.get(2).id);  // tier still first: front last
        assertEquals(CameraChooser.MEASURED, CameraChooser.source(bridge, m));
        assertEquals(CameraChooser.CHARACTERISTICS, CameraChooser.source(wide, m));
        assertEquals(42.2, CameraChooser.objectPixelUm(bridge, m), 0);
        assertEquals(wide.closestObjectPixelUm(), CameraChooser.objectPixelUm(wide, m), 0);
        // both measured: the measured values decide
        m.put("0", new CameraChooser.Measured(50.0, "docs/evidence/G-CAM/y"));
        assertEquals("2", CameraChooser.rank(l, m).get(0).id);
        // a measured camera keeps its tier: a measured front camera does not jump the back ones
        m.put("1", new CameraChooser.Measured(1.0, "docs/evidence/G-CAM/z"));
        assertEquals("1", CameraChooser.rank(l, m).get(2).id);
    }

    @Test
    public void noMeasurementKeepsTheCharacteristicsOrder() {
        List<CameraChooser.Lens> l = fakeBridge();
        List<String> plain = new ArrayList<>(), empty = new ArrayList<>(), unusable = new ArrayList<>();
        for (CameraChooser.Lens x : CameraChooser.rank(l)) plain.add(x.id);
        for (CameraChooser.Lens x : CameraChooser.rank(l, new java.util.HashMap<String, CameraChooser.Measured>()))
            empty.add(x.id);
        java.util.Map<String, CameraChooser.Measured> bad = new java.util.HashMap<>();
        bad.put("2", new CameraChooser.Measured(0, "e"));  // not a size: ignored
        bad.put("9", new CameraChooser.Measured(5, "e"));  // no such camera
        for (CameraChooser.Lens x : CameraChooser.rank(l, bad)) unusable.add(x.id);
        assertEquals(Arrays.asList("2", "0", "1"), plain);
        assertEquals(plain, empty);
        assertEquals(plain, unusable);
        assertEquals(CameraChooser.CHARACTERISTICS, CameraChooser.source(l.get(2), bad));
    }

    @Test
    public void measuredTableSpec() {
        java.util.Map<String, Double> m = CameraChooser.parseMeasured(" 2=42.2, 0 = 26.5 ");
        assertEquals(Arrays.asList("2", "0"), new ArrayList<>(m.keySet()));
        assertEquals(42.2, m.get("2"), 0);
        assertEquals(26.5, m.get("0"), 0);
        for (String bad : new String[]{"", "2", "2=", "=3", "2=x", "2=-1", "2=0", "2=Infinity", "2=3=4"}) {
            try {
                CameraChooser.parseMeasured(bad);
                throw new AssertionError("accepted " + bad);
            } catch (IllegalArgumentException expected) {
                // refused
            }
        }
    }

    @Test
    public void focusPeakIsSubSample() {
        float[] d = FocusSearch.steps(6, 10, 9);
        double[] s = new double[d.length];
        for (int i = 0; i < d.length; i++) s[i] = 100 - 20 * (d[i] - 8.3) * (d[i] - 8.3);
        assertEquals(8.3, FocusSearch.peak(d, s), 1e-6);
        // flat curve: no peak
        Arrays.fill(s, 5);
        assertTrue(Double.isNaN(FocusSearch.peak(d, s)));
        // best at either end of the sweep: no peak (G-SCALE-0 (d)), and flagged only at an end of the lens's range
        for (int i = 0; i < d.length; i++) s[i] = 1 + d[i];
        assertTrue(Double.isNaN(FocusSearch.peak(d, s)));
        assertTrue(FocusSearch.atRangeEnd(d, s, 6, 10, 10));
        assertTrue(!FocusSearch.atRangeEnd(d, s, 6, 10, 10.5));
        for (int i = 0; i < d.length; i++) s[i] = 20 - d[i];
        assertTrue(Double.isNaN(FocusSearch.peak(d, s)));
        assertTrue(!FocusSearch.atRangeEnd(d, s, 6, 10, 10));   // a 6–10 D pass: its low end is not 0 D
    }

    @Test
    public void headerLayoutMatchesFormat() {
        FrameHeader h = new FrameHeader();
        h.tSensorNs = 123456789012345L;
        h.frameNumber = 42;
        h.iso = 100;
        h.focusDiopters = 9.5f;
        h.aperture = 1.7f;
        h.width = 6;
        h.height = 4;
        h.pixelFormat = FrameHeader.PIX_RAW16;
        h.cfa = 1;
        h.lensState = 0;
        h.whiteLevel = 1023;
        h.blackLevel[3] = 67;
        h.wbGains[3] = 2.5f;
        h.flags = 0x25;
        h.payloadBytes = 48;
        h.timestampSource = 1;
        byte[] b = h.encode();
        assertEquals(128, b.length);
        assertArrayEquals("HSPF".getBytes(StandardCharsets.US_ASCII), Arrays.copyOf(b, 4));
        ByteBuffer v = ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN);
        assertEquals(1, v.getShort(4));
        assertEquals(128, v.getShort(6));
        assertEquals(123456789012345L, v.getLong(8));
        assertEquals(42, v.getLong(40));
        assertEquals(100, v.getInt(48));
        assertEquals(9.5f, v.getFloat(52), 0);
        assertEquals(1.7f, v.getFloat(60), 0);
        assertEquals(6, v.getShort(64));
        assertEquals(2, v.getInt(72));
        assertEquals(1, b[76]);
        assertEquals(0, b[77]);
        assertEquals(1023, v.getShort(78));
        assertEquals(67f, v.getFloat(92), 0);
        assertEquals(2.5f, v.getFloat(108), 0);
        assertEquals(0x25, v.getInt(112));
        assertEquals(48, v.getInt(116));
        assertTrue(Float.isNaN(v.getFloat(120)));
        assertEquals(1, v.getInt(124));
        assertEquals(15 + 2 * 3 * 2, FrameHeader.nv21Bytes(5, 3));
    }

    @Test
    public void previewRotation() {
        // Sensor orientation 90 (most back cameras): the buffer's top edge appears on the right.
        assertArrayEquals(new float[]{0.5f, 1f}, PreviewRenderer.bufferUv(1f, 0.5f, 90), 0);
        assertArrayEquals(new float[]{0f, 0f}, PreviewRenderer.bufferUv(0f, 0f, 0), 0);
        assertArrayEquals(new float[]{1f, 1f}, PreviewRenderer.bufferUv(0f, 0f, 180), 0);
        assertArrayEquals(new float[]{0f, 1f}, PreviewRenderer.bufferUv(0f, 0f, 270), 0);
    }

    @Test
    public void antiFlicker() {
        assertEquals(30_000_000L, CameraController.antiFlicker(33_000_000L, 50));
        assertEquals(8_333_333L * 2, CameraController.antiFlicker(20_000_000L, 60));
        assertEquals(4_000_000L, CameraController.antiFlicker(4_000_000L, 50));  // shorter than a period: kept
        assertEquals(33_000_000L, CameraController.antiFlicker(33_000_000L, 0));
    }

    @Test
    public void antiFlickerSnapsWithinOnePercentBelowAMultiple() {
        // 10 ms period (50 Hz): within 1 % below 20 ms snaps up; further below, or at or above 20 ms, rounds down
        assertEquals(10_000_000L, CameraController.antiFlicker(19_790_000L, 50));
        assertEquals(20_000_000L, CameraController.antiFlicker(19_800_000L, 50));
        assertEquals(20_000_000L, CameraController.antiFlicker(19_990_000L, 50));  // the SM-N950F's auto exposure
        assertEquals(20_000_000L, CameraController.antiFlicker(20_000_000L, 50));
        assertEquals(20_000_000L, CameraController.antiFlicker(20_010_000L, 50));
        assertEquals(10_000_000L, CameraController.antiFlicker(15_000_000L, 50));  // negative control: rounds down
        assertEquals(10_000_000L, CameraController.antiFlicker(9_900_000L, 50));   // within 1 % below one period
        assertEquals(9_890_000L, CameraController.antiFlicker(9_890_000L, 50));    // shorter, beyond 1 %: kept
        // never past the frame duration: 39.7 ms would snap to 40 ms, beyond its own 39.7 ms frame
        assertEquals(30_000_000L, CameraController.antiFlicker(39_700_000L, 50));
        assertEquals(10_000_000L, CameraController.antiFlicker(19_990_000L, 50, 19_990_000L));
        assertEquals(20_000_000L, CameraController.antiFlicker(19_990_000L, 50, 33_333_333L));
    }

    @Test
    public void liveSummary() {
        List<LiveStats.Row> rows = new ArrayList<>();
        for (int i = 0; i < 100; i++) {
            LiveStats.Row r = new LiveStats.Row();
            r.sensorNs = i * 33_333_333L;
            r.swapNs = r.sensorNs + 40_000_000L;
            r.presentNs = i % 10 == 0 ? -1 : r.sensorNs + 60_000_000L;
            rows.add(r);
        }
        double[] s = LiveStats.summarize(rows);
        assertEquals(30.0, s[0], 0.1);
        assertEquals(60.0, s[2], 1e-6);
        assertEquals(0.9, s[4], 1e-9);
        assertEquals(3.0, LiveStats.percentile(new double[]{5, 1, 3, 2, 4}, 50), 0);
    }

    @Test
    public void streamSizeParses() {
        assertArrayEquals(new int[]{1440, 1080}, CameraController.parseWxH("1440x1080"));
        assertArrayEquals(new int[]{1440, 1080}, CameraController.parseWxH(" 1440X1080 "));
        assertNull(CameraController.parseWxH("1440"));
        assertNull(CameraController.parseWxH("0x1080"));
        assertNull(CameraController.parseWxH("ax1080"));
    }

    @Test
    public void versionShimMatchesGradle() throws Exception {
        String g = new String(Files.readAllBytes(new File("build.gradle.kts").toPath()), StandardCharsets.UTF_8);
        assertTrue(g.contains("versionName = \"" + Report.BuildConfigShim.VERSION + "\""));
    }

    /** Another client taking the camera (EVICT in the camera service) disconnects the open device: that is reported. */
    @Test
    public void aTakenCameraIsReportedLost() {
        final int inUse = 1, maxInUse = 2, disabled = 3, device = 4, service = 5;  // CameraDevice.StateCallback
        assertEquals(CameraController.DeviceEvent.LOST, CameraController.disconnectEvent(true, true));
        // onOpened is skipped when the device is disconnected while it opens.
        assertEquals(CameraController.DeviceEvent.LOST, CameraController.disconnectEvent(true, false));
        assertEquals(CameraController.DeviceEvent.IGNORE, CameraController.disconnectEvent(false, true));
        assertEquals(CameraController.DeviceEvent.IGNORE, CameraController.disconnectEvent(false, false));
        // An error is not a taken camera, before or after the device opened: the API 21 legacy shim reports the camera
        // service dying under an open device as error 1 (in use), and the emulator's camera service dies on every open.
        // Waiting for the next resume there left every camera action waiting 30 s (CI run 47493707706, attempt 1);
        // retrying at once, as before, ends in the service's own failure. In use is retried, then the next lens is tried.
        for (boolean opened : new boolean[]{false, true}) {
            assertEquals(CameraController.DeviceEvent.RETRY, CameraController.errorEvent(true, opened, inUse, 0));
            assertEquals(CameraController.DeviceEvent.RETRY, CameraController.errorEvent(true, opened, maxInUse, 2));
            assertEquals(CameraController.DeviceEvent.FALLBACK,
                    CameraController.errorEvent(true, opened, inUse, CameraController.IN_USE_RETRIES));
            for (int e : new int[]{disabled, device, service})
                assertEquals("error " + e, CameraController.DeviceEvent.FALLBACK,
                        CameraController.errorEvent(true, opened, e, 0));
            assertEquals(CameraController.DeviceEvent.IGNORE, CameraController.errorEvent(false, opened, inUse, 0));
        }
    }
}
