from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from capability_adapters import CapabilityAdapters, CapabilityError
from templates.organ.panel import Panel
from templates.app.hello import run


class FirstSignalTest(TestCase):
    def test_incompatible_organ_is_not_written(self):
        call = Mock(return_value={"organs": []})
        with self.assertRaises(RuntimeError):
            run(call, Panel.organ_id)
        call.assert_called_once_with("list_capabilities", {"organ_id": Panel.organ_id})

    def test_cross_device_receipt_is_rejected(self):
        def call(name, args):
            if name == "list_capabilities":
                return {"organs": [Panel(None).describe()]}
            return {"execution": {"request_id": args["request_id"], "organ_id": "another-panel",
                                  "operation": args["capability"], "stage": "responded"}}
        with self.assertRaisesRegex(RuntimeError, "receipt"):
            run(call, Panel.organ_id)

    def test_caller_cannot_pick_a_file(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "panel.png"
            panel = Panel(path)
            adapters = CapabilityAdapters(path.with_suffix(".json"), {panel.organ_id: panel})
            with self.assertRaises(CapabilityError):
                adapters.invoke(panel.organ_id, panel.describe()["capabilities"][0],
                                {"text": "hello", "destination": "other.png"}, "request")
            self.assertFalse(path.exists())
