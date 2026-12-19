import unittest

from bot.main import build_help_text


class PublicHelpTests(unittest.TestCase):
    def test_administrative_gallo_commands_are_not_public(self):
        help_text = build_help_text()

        self.assertNotIn("/registrar_gallo", help_text)
        self.assertNotIn("/inscribir_gallo", help_text)
        self.assertIn("bot privado de administración", help_text)

    def test_public_help_keeps_user_self_service_commands(self):
        help_text = build_help_text()

        self.assertIn("/mis_gallos", help_text)
        self.assertIn("/gallo ID", help_text)
        self.assertIn("/saldo", help_text)
        self.assertIn("/apostar", help_text)


if ( __name__ == "__main__" ):
    unittest.main()
