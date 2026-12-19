import json
import re
import unittest
from pathlib import Path


class Interface(unittest.TestCase):
    def test_translations(self):
        folder = Path(__file__).resolve().parents[1] / 'app/static'
        catalog = json.loads((folder/'interface.json').read_text())
        for key, translations in catalog.items():
            self.assertEqual(set(translations), {'pt','en','es','fr'}, key)
            self.assertTrue(all(translations.values()),key)
        for script in folder.glob('*.js'):
            for key in re.findall(r'''\btr\(["']([^"']+)["']\)''',script.read_text()):
                self.assertIn(key, catalog)
