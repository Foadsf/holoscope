package io.github.foadsf.holoscope;

/**
 * Object-space pixel size. Pure logic, unit-tested; python/holoscope/optics.py uses the same thin-lens formulas.
 *
 * <p>Uncalibrated ("≈"): thin lens from the reported focal length, pixel pitch and focus distance (diopters, valid when
 * the camera's focus calibration is APPROXIMATE or CALIBRATED): object pixel = pitch (u − f) / f with u = 1/D.
 * Calibrated: a measured scale replaces it (later: a per-phone scale-against-focus curve).
 */
final class ScaleModel {
    private ScaleModel() {
    }

    /** µm per pixel at the object for a sensor pixel of pitchUm, or NaN when the distance is unknown or invalid. */
    static double objectPixelUm(double focalMm, double pitchUm, double focusDiopters) {
        if (!(focalMm > 0) || !(pitchUm > 0) || !(focusDiopters > 0)) return Double.NaN;
        double uMm = 1000.0 / focusDiopters;
        if (uMm <= focalMm) return Double.NaN;
        return pitchUm * (uMm - focalMm) / focalMm;
    }

    /** Object distance in mm for a focus distance in diopters (NaN at infinity). */
    static double distanceMm(double focusDiopters) {
        return focusDiopters > 0 ? 1000.0 / focusDiopters : Double.NaN;
    }

    /** Pixel pitch in µm of a stream of width streamW cut from a sensor of physical width sensorWmm. */
    static double pitchUm(double sensorWmm, int pixelArrayW, int streamW, int cropW) {
        if (!(sensorWmm > 0) || pixelArrayW <= 0 || streamW <= 0) return Double.NaN;
        double native_ = sensorWmm * 1000.0 / pixelArrayW;
        int w = cropW > 0 ? cropW : pixelArrayW;
        return native_ * w / streamW;
    }

    /** A "nice" scale-bar length (1, 2 or 5 × 10^k µm) close to targetUm. */
    static double niceBarUm(double targetUm) {
        if (!(targetUm > 0)) return Double.NaN;
        double p = Math.pow(10, Math.floor(Math.log10(targetUm)));
        double m = targetUm / p;
        double n = m < 1.5 ? 1 : (m < 3.5 ? 2 : (m < 7.5 ? 5 : 10));
        return n * p;
    }

    /** "500 µm", "2 mm", "12.5 µm". */
    static String format(double um) {
        if (Double.isNaN(um)) return "?";
        if (um >= 1000) {
            double mm = um / 1000;
            return (mm == Math.rint(mm) ? String.valueOf((long) mm) : String.format(java.util.Locale.US, "%.1f", mm))
                    + " mm";
        }
        return (um == Math.rint(um) ? String.valueOf((long) um) : String.format(java.util.Locale.US, "%.1f", um))
                + " µm";
    }
}
