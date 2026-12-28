from concurrent.futures import ThreadPoolExecutor
from threading import Event
import unittest

from control_api import OrganBusy, OrganCoordinator


class CoordinatorTest(unittest.TestCase):
    def test_same_organ_is_busy_until_failed_operation_releases_it(self):
        started = Event()
        finish = Event()

        def capture(organ_id=None):
            if organ_id == "camera":
                started.set()
                if not finish.wait(3):
                    raise TimeoutError("test request did not finish")
                raise OSError("capture failed")
            return organ_id

        coordinated = OrganCoordinator().exclusive(capture, lambda key: key or "camera")
        with ThreadPoolExecutor() as pool:
            first = pool.submit(coordinated)
            try:
                self.assertTrue(started.wait(3))
                with self.assertRaises(OrganBusy):
                    coordinated("camera")
                self.assertEqual(coordinated("second-camera"), "second-camera")
            finally:
                finish.set()
            with self.assertRaisesRegex(OSError, "capture failed"):
                first.result()
        with self.assertRaisesRegex(OSError, "capture failed"):
            coordinated("camera")
