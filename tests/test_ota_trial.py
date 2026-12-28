"""Execute the shared OTA worker's trial loop with a failed relay and mock ticks."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase


class TrialTest(TestCase):
    def test_failed_report_cannot_veto_confirmation(self):
        root = Path(__file__).resolve().parents[1]
        code = (root / 'port/esp32/components/body_cloud_ota/body_cloud_ota.c').read_text()
        start = code.index('    bool attempted_report', code.index('static void remote_worker'))
        body = code[start:code.index('    if (board->manual)', start)]
        program = r'''
#include <assert.h>
#include <stdbool.h>
#include <string.h>
static int reports, confirmations, tick, boot_tick;
static bool ready, trial_boot;
#define TRIAL_MS 65000
#define pdMS_TO_TICKS(x) (x)
#define xTaskGetTickCount() tick
#define vTaskDelay(t) tick += (t)
static void rollback(void) { trial_boot = false; }
static bool healthy(void) { return ready; }
static struct config {bool (*healthy)(void);} config={healthy}, *board=&config;
static bool confirm_trial(void) { confirmations++; return true; }
static bool body_cloud_ota_report(const char *name) {
    assert(!strcmp(name, "trial"));
    reports++;
    tick += 900;
    return false;
}
static void run(void) {
    trial_boot = true;
''' + body + r'''
}
int main(void) {
    ready = true;
    run();
    assert(reports == 1 && confirmations == 1);
    tick = 64000;
    run();
    assert(reports == 1 && confirmations == 2);
    tick = 0;
    ready = false;
    run();
    assert(reports == 1 && confirmations == 2 && tick >= TRIAL_MS);
}
'''
        with TemporaryDirectory() as folder:
            exe = Path(folder) / 'test'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-x', 'c', '-', '-o', exe],
                           input=program, text=True, check=True)
            subprocess.run([exe], timeout=3, check=True)
