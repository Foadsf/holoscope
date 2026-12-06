package io.github.foadsf.holoscope;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.json.JSONObject;
import org.junit.Test;

/**
 * Issue #87: with fewer than 3 cells with a depth, lo, hi, ra and rq are NaN, and JSONObject.put threw "Forbidden
 * numeric value: NaN" before Surface wrote its report's surface object and files. They are written as null now.
 */
public class SurfaceJsonTest {
    private static JSONObject surfaceWith(int validCells) throws Exception {
        int gw = 4, gh = 4;
        float[] depth = new float[gw * gh];
        boolean[] valid = new boolean[gw * gh];
        for (int i = 0; i < validCells; i++) {
            valid[i] = true;
            depth[i] = 3f + 0.1f * i;
        }
        SurfaceMap map = SurfaceMap.from(depth, valid, gw, gh, false);
        SurfaceMap.Roughness all = map.roughness(0, 0, map.gw, map.gh);
        return SurfaceMode.surfaceJson(map, all, Double.NaN, new JSONObject());
    }

    @Test
    public void fewerThanThreeCellsWritesNullsNotAnException() throws Exception {
        for (int cells : new int[]{0, 2}) {
            JSONObject j = surfaceWith(cells);
            assertEquals(cells, j.getInt("valid_cells"));
            for (String k : new String[]{"lo", "hi", "ra", "rq", "noise_floor"}) assertTrue(k, j.isNull(k));
            new JSONObject(j.toString());  // and it serialises to valid JSON
        }
    }

    @Test
    public void enoughCellsKeepTheirNumbers() throws Exception {
        JSONObject j = surfaceWith(9);
        for (String k : new String[]{"lo", "hi", "ra", "rq"}) assertTrue(k, !j.isNull(k) && !Double.isNaN(j.getDouble(k)));
    }

    @Test
    public void planeJsonMapsNonFiniteToNull() {
        assertEquals(JSONObject.NULL, Plane.json(Double.NaN));
        assertEquals(JSONObject.NULL, Plane.json(Double.POSITIVE_INFINITY));
        assertEquals(1.5, (double) (Double) Plane.json(1.5), 0.0);
    }
}
