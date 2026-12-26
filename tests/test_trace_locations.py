"""Exercise file and directory aliases without starting an editor."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import trace_trial as trial
from layout_support import editor


class TraceLocations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.index = Path(temp.name).resolve()/"project/board.eprj3"
        (self.index.parent/"pcb").mkdir(parents=True)
        self.index.touch()

    def windows_aliases(self):
        path = str(self.index)
        alias = Path("\\\\?\\" + ("UNC" + path[1:] if path.startswith("\\\\") else path))
        self.assertTrue(alias.samefile(self.index))
        return ((self.index, alias), (alias, self.index))

    @unittest.skipUnless(os.name == "nt", "Windows extended paths")
    def test_nested_output_rejected_before_reading_inputs_in_both_directions(self):
        for project, alias in self.windows_aliases():
            out = alias.parent/"pcb/new/results"
            args = SimpleNamespace(project=project, out_dir=out, net=Mock(spec=Path))
            args.net.read_bytes.side_effect = AssertionError("Read the netlist before rejecting nested output")
            with self.subTest(project=project), patch.object(editor, "call") as call:
                with self.assertRaisesRegex(ValueError, "new output"):
                    trial.run(args)
                call.assert_not_called()
                self.assertFalse(out.parent.exists())

    def check_open_alias(self, project, alias):
        active = {"user": {"path": str(alias)}}
        with patch.object(editor, "sessions", return_value=active), patch.object(editor, "call") as call:
            with self.assertRaisesRegex(editor.EditorError, "close"):
                editor.unopened("client", project)
            session = editor.CopySession("client", project, "board")
            with self.assertRaisesRegex(editor.EditorError, "already open"), session.open():
                self.fail("Opened a second session for the same file")
            call.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows extended paths")
    def test_open_project_recognized_with_either_windows_spelling(self):
        for project, alias in self.windows_aliases():
            with self.subTest(project=project):
                self.check_open_alias(project, alias)

    def test_open_project_recognized_through_hard_link(self):
        alias = self.index.parent.parent/"alias.eprj3"
        alias.hardlink_to(self.index)
        self.check_open_alias(self.index, alias)


if __name__ == "__main__":
    unittest.main()
