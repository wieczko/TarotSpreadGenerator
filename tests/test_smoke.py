import tkinter as tk
import unittest

from tarot_cards import TAROT_CARDS
from tarot_spread_generator_gui import TarotSpreadApp


class TarotSpreadAppSmokeTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = TarotSpreadApp(self.root)

    def tearDown(self):
        self.root.destroy()

    def test_loads_deck_and_generates_spread(self):
        self.assertEqual(len(TAROT_CARDS), 78)
        self.assertEqual(len(self.app.image_cache), 156)

        self.app.num_entry.delete(0, tk.END)
        self.app.num_entry.insert(0, "3")
        self.app.generate_cards()

        self.assertEqual(len(self.app.current_spread), 3)
        self.assertEqual(len(self.app.cards_container.winfo_children()), 3)


if __name__ == "__main__":
    unittest.main()
