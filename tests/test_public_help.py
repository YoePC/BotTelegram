import sqlite3
import unittest

from bot.main import (build_open_bets_keyboard, build_raise_amount_keyboard, build_user_bets_keyboard, get_current_user_bets, get_user_bet_history, build_competition_matches_keyboard, build_competitions_keyboard, build_help_text, is_public_competition, is_public_match, is_public_menu_button, match_winner_label, parse_positive_callback_int)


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
            "🎟 Mis apuestas", "📜 Historial de apuestas", "ℹ️ Ayuda",
        )
        for button_text in menu_buttons:
            with self.subTest(button=button_text):
                self.assertTrue(is_public_menu_button(button_text))

        self.assertFalse(is_public_menu_button("Hola 🐓"))
        self.assertFalse(is_public_menu_button("🏆 Competencias extra"))

    def test_open_bets_keyboard_has_one_manual_accept_button_per_offer(self):
        keyboard = build_open_bets_keyboard([
            {"id": 7, "user_id": 101, "first_name": "Telegram Alpha", "display_name": "El Tigre", "robot_side": "A", "amount": 100},
            {"id": 8, "user_id": 202, "first_name": "Telegram Beta", "display_name": None, "robot_side": "B", "amount": 200},
        ])
        buttons = [row[0] for row in keyboard.inline_keyboard]
        self.assertEqual([button.callback_data for button in buttons], ["betaccept:7", "betaccept:8"])
        self.assertIn("Ir en contra", buttons[0].text)
        self.assertIn("El Tigre", buttons[0].text)
        self.assertIn("100 pts", buttons[0].text)

    def test_user_bets_keyboard_has_separate_raise_option_for_each_waiting_match(self):
        keyboard = build_user_bets_keyboard([
            {"id": 1, "match_id": 10, "title": "Copa Norte", "status": "waiting"},
            {"id": 2, "match_id": 11, "title": "Copa Sur", "status": "waiting"},
            {"id": 3, "match_id": 12, "title": "Tope cerrado", "status": "matched"},
        ])
        buttons = [row[0] for row in keyboard.inline_keyboard]
        self.assertEqual([button.callback_data for button in buttons], ["betraise:1", "betraise:2"])
        self.assertIn("Copa Norte", buttons[0].text)
        self.assertIn("Copa Sur", buttons[1].text)
        self.assertNotIn("#10", buttons[0].text)
        self.assertNotIn("#11", buttons[1].text)

    def test_bet_lists_use_match_name_instead_of_match_identifier(self):
        from bot.main import build_user_bets_keyboard

        keyboard = build_user_bets_keyboard([
            {"id": 1, "match_id": 42, "title": "Gallo Canelo vs Gallo Jabao", "status": "waiting"},
        ])
        label = keyboard.inline_keyboard[0][0].text
        self.assertIn("Gallo Canelo vs Gallo Jabao", label)
        self.assertNotIn("#42", label)

    def test_current_bets_and_history_are_separated(self):
        items = [
            {"id": 1, "status": "waiting"},
            {"id": 2, "status": "matched"},
            {"id": 3, "status": "won"},
            {"id": 4, "status": "lost"},
            {"id": 5, "status": "refunded"},
            {"id": 6, "status": "cancelled"},
        ]
        self.assertEqual([item["id"] for item in get_current_user_bets(items)], [1, 2])
        self.assertEqual([item["id"] for item in get_user_bet_history(items)], [3, 4, 5])

    def test_raise_amount_keyboard_respects_balance(self):
        keyboard = build_raise_amount_keyboard(7, 100, 65)
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertIn("betraiseto:7:110", callbacks)
        self.assertIn("betraiseto:7:150", callbacks)
        self.assertIn("betraiseto:7:160", callbacks)
        self.assertNotIn("betraiseto:7:200", callbacks)

    def test_competitions_keyboard_selects_each_competition(self):
        keyboard = build_competitions_keyboard([
            {"id": 3, "name": "Copa Norte"},
            {"id": 8, "name": "Copa Sur"},
        ])
        self.assertEqual(len(keyboard.inline_keyboard), 2)
        self.assertEqual(keyboard.inline_keyboard[0][0].callback_data, "compview:3")
        self.assertEqual(keyboard.inline_keyboard[1][0].callback_data, "compview:8")

    def test_competition_keyboard_offers_bets_only_for_scheduled_matches(self):
        keyboard = build_competition_matches_keyboard([
            {"id": 10, "title": "Gallo A vs Gallo B", "status": "scheduled", "scheduled_at": "2030-01-01 19:00"},
            {"id": 11, "title": "Gallo C vs Gallo D", "status": "live"},
            {"id": 12, "title": "Gallo E vs Gallo F", "status": "finished"},
        ], 3, "registration")
        callbacks = [
            button.callback_data
            for row in keyboard.inline_keyboard
            for button in row
        ]
        self.assertIn("betmatch:10", callbacks)
        self.assertNotIn("betmatch:11", callbacks)
        self.assertNotIn("betmatch:12", callbacks)
        self.assertIn("standings:3", callbacks)

    def test_competition_in_progress_does_not_offer_bet_buttons(self):
        keyboard = build_competition_matches_keyboard([
            {"id": 20, "title": "Gallo A vs Gallo B", "status": "scheduled", "scheduled_at": "2030-01-01 19:00"},
        ], 7, "active")
        callbacks = [
            button.callback_data
            for row in keyboard.inline_keyboard
            for button in row
        ]
        self.assertNotIn("betmatch:20", callbacks)
        self.assertIn("standings:7", callbacks)

    def test_public_match_filter_hides_finished_and_cancelled(self):
        self.assertTrue(is_public_match({"status": "scheduled"}))
        self.assertTrue(is_public_match({"status": "live"}))
        self.assertFalse(is_public_match({"status": "finished"}))
        self.assertFalse(is_public_match({"status": "cancelled"}))

    def test_public_competition_filter_hides_finished_and_cancelled(self):
        self.assertTrue(is_public_competition({"status": "registration"}))
        self.assertTrue(is_public_competition({"status": "active"}))
        self.assertFalse(is_public_competition({"status": "finished"}))
        self.assertFalse(is_public_competition({"status": "cancelled"}))

    def test_match_winner_label_supports_sqlite_rows(self):
        connection = sqlite3.connect(':memory:')
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT 'Gallo Rojo' AS winner"
        ).fetchone()
        self.assertEqual(match_winner_label(row), 'Gallo Rojo')
        connection.close()

    def test_match_winner_label_supports_missing_winner(self):
        self.assertEqual(match_winner_label({'winner': None}), 'Pendiente')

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
