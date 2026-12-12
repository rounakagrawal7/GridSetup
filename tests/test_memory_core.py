import tempfile
import unittest
from pathlib import Path

from grid_core.memory import Memory


class MemoryCoreTests(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.md"
            memory = Memory(str(path))
            memory.add_turn("hello", "world")
            memory.save()
            loaded = Memory(str(path))
        self.assertEqual(
            loaded.history,
            [
                {"role": "user", "content": "hello"},
                {"role": "assistant", "content": "world"},
            ],
        )
        self.assertEqual(
            loaded.get_recent(1),
            [
                {"role": "user", "content": "hello"},
                {"role": "assistant", "content": "world"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
