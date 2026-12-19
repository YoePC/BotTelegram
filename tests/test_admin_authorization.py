import unittest

from bot.admin import is_authorized_admin


class AdminAuthorizationTests(unittest.TestCase):
    def test_authorized_user_in_private_chat_is_allowed(self):
        self.assertTrue(is_authorized_admin(123, "private", {123, 456}))

    def test_authorized_user_in_group_is_denied(self):
        self.assertFalse(is_authorized_admin(123, "group", {123, 456}))

    def test_unauthorized_user_in_private_chat_is_denied(self):
        self.assertFalse(is_authorized_admin(999, "private", {123, 456}))

    def test_missing_user_is_denied(self):
        self.assertFalse(is_authorized_admin(None, "private", {123, 456}))


if __name__ == "__main__":
    unittest.main()
