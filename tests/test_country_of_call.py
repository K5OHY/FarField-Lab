"""The country a callsign is in (rbn_data.country_location), above all for receivers that add what they are to their callsign."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rbn_data import country_location  # noqa: E402


def country(call):
    found = country_location(call)
    return found[2] if found else None


class CountryOfACall(unittest.TestCase):
    def check(self, expected):
        self.assertEqual({call: country(call) for call in expected}, expected)

    def test_a_word_for_the_receiver_is_not_a_country(self):
        """KG6IQH/SDR, 1,169 miles from Texas, was read as Sweden (SD) and counted as DX."""
        self.check({"KG6IQH/SDR": "United States", "VK4DL/SDR2": "Australia", "ZL2AIU/SWL": "New Zealand", "OE3GBB/KIWI": "Austria",
                    "IK1JNS/OWRX": "Italy", "KX4AZ/LOOP": "United States", "SM4JST/RX1": "Sweden", "WJ8A/729": "United States",
                    "DF9JL/QDX": "Fed. Rep. of Germany", "KFS/OMNI": "United States", "N9OG/QRP": "United States"})

    def test_a_portable_call_is_still_in_the_country_it_says(self):
        self.check({"KH6/K5OHY": "Hawaii", "AI6VN/KH6": "Hawaii", "EA8/DF4UE": "Canary Islands", "KJ6EI/VE7": "Canada", "N5UTV/A3S": "Tonga",
                    "DL/KG5ZDA": "Fed. Rep. of Germany", "3V/KF5EYY": "Tunisia", "SV9/DK5HH": "Crete", "SM6/SA0LEK": "Sweden", "K5OHY/P": "United States",
                    "KW7MM/7": "United States", "SM0HXM/X": "Sweden"})

    def test_a_listeners_made_up_name_has_no_country(self):
        self.check({"PLANB/SWL": None, "KM4BLG/SWL": "United States"})

    def test_the_word_can_come_first(self):
        self.check({"SDR/HB9ABC": "Switzerland", "SDR/JN69BA": None,     # JN69BA is a grid square, not a Japanese call
                    "SWL/HU1UB": None})                                 # a listener in the Netherlands, not in El Salvador (HU)


if __name__ == "__main__":
    unittest.main()
