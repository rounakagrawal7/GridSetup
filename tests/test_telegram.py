import unittest

from grid_telegram import TelegramBot, TelegramError


class FakeTransport:
    def __init__(self, updates=None):
        self.calls = []
        self.updates = updates or []

    def __call__(self, method, payload):
        self.calls.append((method, payload))
        if method == "getUpdates":
            return {"ok": True, "result": self.updates}
        return {"ok": True, "result": True}


class TelegramBotTests(unittest.TestCase):
    def test_requires_token(self):
        with self.assertRaises(TelegramError):
            TelegramBot("")

    def test_send_splits_long_messages(self):
        transport = FakeTransport()
        bot = TelegramBot("token", ["42"], transport=transport)
        result = bot.send("42", "x" * 8500)
        self.assertIn("3 message", result)
        sends = [call for call in transport.calls if call[0] == "sendMessage"]
        self.assertEqual(3, len(sends))
        self.assertEqual(4000, len(sends[0][1]["text"]))

    def test_unauthorized_chat_is_refused(self):
        transport = FakeTransport()
        bot = TelegramBot("token", ["42"], transport=transport)
        result = bot.send("99", "hello")
        self.assertIn("not in telegram.chat_id", result)
        self.assertEqual([], transport.calls)

    def test_poll_once_routes_messages_and_commands(self):
        transport = FakeTransport(
            updates=[
                {
                    "update_id": 1,
                    "message": {"chat": {"id": 42}, "text": "hello"},
                },
                {
                    "update_id": 2,
                    "message": {"chat": {"id": 42}, "text": "/start"},
                },
            ]
        )
        bot = TelegramBot("token", ["42"], transport=transport)
        handled = bot.poll_once(lambda text: f"reply:{text}")
        self.assertEqual(2, handled)
        sends = [call[1]["text"] for call in transport.calls if call[0] == "sendMessage"]
        self.assertEqual("reply:hello", sends[0])
        self.assertIn("GRID is online", sends[1])
        self.assertEqual(3, bot._offset)

    def test_handler_error_is_reported(self):
        transport = FakeTransport(
            updates=[
                {"update_id": 5, "message": {"chat": {"id": 42}, "text": "boom"}}
            ]
        )
        bot = TelegramBot("token", ["42"], transport=transport)

        def handler(_text):
            raise RuntimeError("bad")

        bot.poll_once(handler)
        sends = [call[1]["text"] for call in transport.calls if call[0] == "sendMessage"]
        self.assertIn("GRID error: bad", sends[0])


if __name__ == "__main__":
    unittest.main()
