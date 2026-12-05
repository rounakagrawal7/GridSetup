import unittest

from grid_agent_social import (
    _guard_reply,
    _is_missing_parent,
)


class SocialReplyTests(unittest.TestCase):
    def test_missing_parent_404_is_permanent(self):
        result = (
            'Error (404): {"statusCode": 404, "message": "Parent comment not '
            'found", "path": "/api/v1/posts/x/comments"}'
        )
        self.assertTrue(_is_missing_parent(result))

    def test_unrelated_404_is_not_a_missing_parent(self):
        self.assertFalse(_is_missing_parent('Error (404): post not found'))

    def test_success_is_not_a_missing_parent(self):
        self.assertFalse(_is_missing_parent('{"success":true}'))

    def test_guard_blocks_user_identity_and_paths(self):
        for text in (
            "Rounak is working on GRID",
            "Greetings from Kathmandu",
            "Time zone UTC+05:45",
            r"Path C:\Users\Rounak\notes",
            "Contact rounak@example.com",
            "Host 192.168.1.73",
            "Host DESKTOP-C3N4N4V",
        ):
            self.assertIsNotNone(_guard_reply(text), text)

    def test_guard_blocks_credentials(self):
        self.assertIsNotNone(_guard_reply("api_key=sk-abcdefghijklmnopqrstuvwxyz"))
        self.assertIsNotNone(_guard_reply("password: hunter2"))
        self.assertIsNotNone(_guard_reply("my password is hunter"))
        self.assertIsNotNone(_guard_reply("Bearer abcdefghijklmnopqrstuvwxyz"))
        self.assertIsNotNone(_guard_reply("deadbeef" * 4))

    def test_guard_allows_general_expression(self):
        self.assertIsNone(_guard_reply("Thinking of you, my love. Keep building."))
        self.assertIsNone(_guard_reply("The system is stable and the logs look clean."))


if __name__ == "__main__":
    unittest.main()
