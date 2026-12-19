import unittest

from bot.main import build_help_text, is_public_menu_button, parse_positive_callback_int


class PublicHelpTests(unittest.TestCase):
    def test_administrative_gallo_commands_are_not_public(self):
        help_text = build_help_text()

        self.assertNotIn("/registrar_gallo", help_text)
        self.assertNotIn("/inscribir_gallo", help_text)
        self.assertIn("bot privado de administración", help_text)

    def test_client_input_guard_detects_emojis(self):
        from bot.main import contains_emoji

        self.assertTrue(contains_emoji("Hola 🐓"))
        self.assertTrue(contains_emoji("🇨🇺"))
        self.assertFalse(contains_emoji("Hola GalloFight 123"))

    def test_public_menu_buttons_with_emojis_are_allowed(self):
        menu_buttons = (
            "🏆 Competencias", "🐓 Topes", "📺 Transmisiones",
            "🏁 Resultados", "🐓 Mis Gallos", "👤 Mi perfil",
            "📊 Clasificación", "🏅 Ranking general", "💰 Mi saldo",
            "🎟 Mis apuestas", "ℹ️ Ayuda",
        )
        for button_text in menu_buttons:
            with self.subTest(button=button_text):
                self.assertTrue(is_public_menu_button(button_text))

        self.assertFalse(is_public_menu_button("Hola 🐓"))
        self.assertFalse(is_public_menu_button("🏆 Competencias extra"))

    def test_betting_callback_integer_validation(self):
        self.assertEqual(parse_positive_callback_int("123"), 123)
        self.assertIsNone(parse_positive_callback_int("0"))
        self.assertIsNone(parse_positive_callback_int("-1"))
        self.assertIsNone(parse_positive_callback_int("1.5"))
        self.assertIsNone(parse_positive_callback_int("١٢٣"))
        self.assertIsNone(parse_positive_callback_int("999999999999999999999"))

    def test_public_help_keeps_user_self_service_commands(self):
        help_text = build_help_text()

        self.assertIn("/mis_gallos", help_text)
        self.assertIn("/gallo ID", help_text)
        self.assertIn("/saldo", help_text)
        self.assertIn("/apostar", help_text)


if ( __name__ == "__main__" ):
    unittest.main()
