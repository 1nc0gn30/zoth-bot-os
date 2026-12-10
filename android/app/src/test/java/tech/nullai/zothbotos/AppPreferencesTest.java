package tech.nullai.zothbotos;

import org.junit.Test;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

public class AppPreferencesTest {

    @Test
    public void normalizeServerUrl_handlesBlankSchemeAndTrailingSlash() {
        assertEquals(AppPreferences.DEFAULT_SERVER_URL, AppPreferences.normalizeServerUrl(null));
        assertEquals(AppPreferences.DEFAULT_SERVER_URL, AppPreferences.normalizeServerUrl("   "));
        assertEquals("https://zothos.tailb0828c.ts.net:8190",
                AppPreferences.normalizeServerUrl("zothos.tailb0828c.ts.net:8190///"));
        assertEquals("http://127.0.0.1:8190",
                AppPreferences.normalizeServerUrl("http://127.0.0.1:8190/"));
    }

    @Test
    public void normalizeTtsRate_clampsAndRoundsCleanly() {
        assertEquals(1.05f, AppPreferences.normalizeTtsRate(Float.NaN), 0.001f);
        assertEquals(0.6f, AppPreferences.normalizeTtsRate(0.1f), 0.001f);
        assertEquals(2.0f, AppPreferences.normalizeTtsRate(3.5f), 0.001f);
        assertEquals(1.25f, AppPreferences.normalizeTtsRate(1.24f), 0.001f);
    }

    @Test
    public void isSameOrLocalHostName_allowsTailnetAndLoopbackBlocksExternal() {
        assertTrue(AppPreferences.isSameOrLocalHostName("zothos.tailb0828c.ts.net", "zothos.tailb0828c.ts.net"));
        assertTrue(AppPreferences.isSameOrLocalHostName("127.0.0.1", "zothos.tailb0828c.ts.net"));
        assertTrue(AppPreferences.isSameOrLocalHostName("100.88.42.10", "zothos.tailb0828c.ts.net"));
        assertTrue(AppPreferences.isSameOrLocalHostName("other.tailb0828c.ts.net", "zothos.tailb0828c.ts.net"));
        assertFalse(AppPreferences.isSameOrLocalHostName("github.com", "zothos.tailb0828c.ts.net"));
        assertFalse(AppPreferences.isSameOrLocalHostName("buy.stripe.com", "zothos.tailb0828c.ts.net"));
    }

    @Test
    public void sanitizeFilename_stripsTraversalAndSpecialChars() {
        assertEquals("export.md", AppPreferences.sanitizeFilename("export.md", "fallback.md"));
        String traversed = AppPreferences.sanitizeFilename("../../etc/passwd", "fallback.md");
        assertEquals("etc_passwd", traversed);
        assertFalse(traversed.contains(".."));
        assertFalse(traversed.contains("/"));
        assertFalse(AppPreferences.sanitizeFilename("..hidden", "fallback.md").startsWith("."));
        assertEquals("fallback.md", AppPreferences.sanitizeFilename("   ", "fallback.md"));
    }

    @Test
    public void escapeJsString_escapesQuotesAndNewlines() {
        assertEquals("hello \\'world\\'\\nline2",
                AppPreferences.escapeJsString("hello 'world'\nline2"));
        assertEquals("path\\\\to\\\\file",
                AppPreferences.escapeJsString("path\\to\\file"));
    }

    @Test
    public void isValidApkDownload_checksMinimumSizeAndShaPrefix() {
        assertFalse(AppPreferences.isValidApkDownload(1024L, null, null));
        assertTrue(AppPreferences.isValidApkDownload(3_500_000L, null, null));
        assertTrue(AppPreferences.isValidApkDownload(3_500_000L, "a1b2c3d4", "a1b2c3d4e5f60708"));
        assertFalse(AppPreferences.isValidApkDownload(3_500_000L, "deadbeef", "a1b2c3d4e5f60708"));
    }

    @Test
    public void normalizeRmsDb_mapsDecibelsToUnitRange() {
        assertEquals(0.0f, AppPreferences.normalizeRmsDb(-5.0f), 0.001f);
        assertEquals(0.0f, AppPreferences.normalizeRmsDb(Float.NaN), 0.001f);
        assertEquals(0.5f, AppPreferences.normalizeRmsDb(4.0f), 0.001f);
        assertEquals(1.0f, AppPreferences.normalizeRmsDb(14.0f), 0.001f);
    }

    @Test
    public void formatWidgetStatus_uppercasesAndTruncatesCleanly() {
        assertEquals("v2.1.0 · READY", AppPreferences.formatWidgetStatus(""));
        assertEquals("10/10 DAEMONS LIVE", AppPreferences.formatWidgetStatus("  10/10   daemons live  "));
        String longStatus = AppPreferences.formatWidgetStatus("This is an extraordinarily long status string for a small widget");
        assertTrue(longStatus.length() <= 26);
        assertTrue(longStatus.endsWith("…"));
    }

    @Test
    public void formatOfflineSnapshot_normalizesMetaAndTruncatesBody() {
        assertEquals("", AppPreferences.formatOfflineSnapshotMeta(null));
        assertEquals("AGY · 10/10 live · RAM 42%", AppPreferences.formatOfflineSnapshotMeta("  AGY · 10/10   live · RAM 42%  "));
        StringBuilder huge = new StringBuilder();
        for (int i = 0; i < 300; i++) huge.append("0123456789");
        String bounded = AppPreferences.formatOfflineSnapshotBody(huge.toString());
        assertTrue(bounded.length() <= 2200);
        assertTrue(bounded.endsWith("…"));
    }

    @Test
    public void normalizeTextZoom_clampsAndStepsByFive() {
        assertEquals(85, AppPreferences.normalizeTextZoom(40));
        assertEquals(100, AppPreferences.normalizeTextZoom(100));
        assertEquals(115, AppPreferences.normalizeTextZoom(114));
        assertEquals(130, AppPreferences.normalizeTextZoom(180));
    }

    @Test
    public void formatProcessTextPrompt_quotesSelectedPassageSafely() {
        assertEquals("", AppPreferences.formatProcessTextPrompt("   "));
        String q = AppPreferences.formatProcessTextPrompt("Line one\nLine two");
        assertTrue(q.startsWith("Analyze or help with this selected text:\n\n> Line one\n> Line two"));
    }

    @Test
    public void formatDiagnosticsReport_includesCoreRuntimeAndOptionalError() {
        String report = AppPreferences.formatDiagnosticsReport(
                "1.9.0", 11, "15", 35, "131.0.0", "zothos.tailb0828c.ts.net:8190/", true, "Wi-Fi", "HTTP 502");
        assertTrue(report.contains("App: v1.9.0 (code 11)"));
        assertTrue(report.contains("Android: 15 (API 35)"));
        assertTrue(report.contains("Server: https://zothos.tailb0828c.ts.net:8190"));
        assertTrue(report.contains("Tailscale VPN: ACTIVE"));
        assertTrue(report.contains("Last Error: HTTP 502"));

        String clean = AppPreferences.formatDiagnosticsReport(
                "1.9.0", 11, "15", 35, "131.0.0", "", false, "Cellular", "");
        assertFalse(clean.contains("Last Error:"));
        assertTrue(clean.contains("Tailscale VPN: OFF"));
    }
}
