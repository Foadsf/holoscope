package io.github.foadsf.holoscope;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

/** AN-7: a focus-search step counts only from a frame that has tile scores when tiles were requested. */
public class SearchTileSampleTest {
    private static final double[] TILES = new double[CameraController.TILES * CameraController.TILES];

    @Test
    public void aSettledFrameWithoutTileScoresDoesNotCount() {
        assertFalse(CameraController.countsAsSample(true, null));  // was: counted as a NaN sample
    }

    @Test
    public void aSettledFrameWithTileScoresCounts() {
        assertTrue(CameraController.countsAsSample(true, TILES));
    }

    @Test
    public void tileScoresAreNotNeededWhenTilesWereNotRequested() {
        assertTrue(CameraController.countsAsSample(false, null));  // Photo mode: tiles never computed
        assertTrue(CameraController.countsAsSample(false, TILES));
    }
}
