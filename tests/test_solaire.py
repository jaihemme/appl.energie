"""Contrats SolarEdge V2 avec horloge fixe et réponses simulées."""
import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import logger_solar as solar


class Horloge(datetime):
    @classmethod
    def now(cls, tz):
        return cls(2026, 12, 21, 16, 39, tzinfo=tz)


class CollecteSolaire(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.api = Mock(folder=self.root)
        self.api.get.side_effect = self.reponse
        self.wh = 56
        clock = patch.object(solar, "datetime", Horloge)
        clock.start()
        self.addCleanup(clock.stop)

    def reponse(self, endpoint, **params):
        if endpoint == "lifetime-energy":
            return {"unit": "KWH", "energy": 123}
        self.assertEqual(endpoint, "energy")
        self.assertEqual(params["resolution"], "QUARTER_HOUR")
        return {"unit": "WH", "resolution": "QUARTER_HOUR", "values": [
            {"timestamp": "2026-12-21T15:00:00Z", "value": self.wh},
            {"timestamp": "2026-12-21T15:15:00Z", "value": None},
            {"timestamp": "2026-12-21T15:30:00Z", "value": 80},
        ]}

    def test_fenetres_et_dernier_quart_termine(self):
        solar.collect(self.api, 2)
        plages = [(datetime.fromisoformat(c.kwargs["from"]), datetime.fromisoformat(c.kwargs["to"]))
                  for c in self.api.get.call_args_list if c.args[0] == "energy"]
        self.assertEqual(len(plages), 4)
        for debut, fin in plages:
            self.assertTrue(timedelta(0) < fin - debut <= timedelta(hours=12))
        self.assertEqual([p[1] for p in plages[:-1]], [p[0] for p in plages[1:]])
        self.assertEqual(plages[-1][1].isoformat(), "2026-12-21T15:30:00+00:00")
        bilan = json.loads((self.root / "solar_overview.json").read_text())
        self.assertEqual(bilan["timestamp"], "2026-12-21T16:00:00+01:00")
        self.assertEqual(bilan["power_w"], 224)
        self.assertEqual(bilan["today_wh"], 56)
        self.assertEqual(bilan["lifetime_wh"], 123000)

    def test_correction_sans_doublon(self):
        solar.collect(self.api, 1)
        self.wh = 60
        solar.collect(self.api, 0)
        with (self.root / "solar.csv").open() as f:
            row, = csv.DictReader(f)
        self.assertEqual(float(row["average_power_w"]), 240)
        self.assertEqual(float(row["energy_wh"]), 60)

    def test_rotation_solaire(self):
        solar.collect(self.api, 1)
        solar.rotate(self.root, Horloge.now(solar.TZ).date() + timedelta(days=1))
        self.assertTrue((self.root / "solar_2026-12-21.csv").exists())
        self.assertFalse((self.root / "solar.csv").exists())

    @patch("logger_solar.request")
    def test_renouvellement_oauth(self, request):
        cache = self.root / "jetons.json"
        api = solar.API(self.root, "123", "client", "fictif", cache)
        solar.save(cache, dict(site="123", refresh_token="ancien", expires=0))
        request.side_effect = [dict(access_token="a", refresh_token="nouveau", expires_in=7200), {}]
        api.get("energy")
        self.assertEqual(request.call_args_list[0].kwargs["payload"]["refresh_token"], "ancien")
        self.assertEqual(json.loads(cache.read_text())["refresh_token"], "nouveau")
        request.assert_called_with("sites/123/energy", token="a")
        self.assertEqual(cache.stat().st_mode & 0o077, 0)

    @patch("logger_solar.time.time", return_value=1000)
    def test_plafond_local(self, horloge):
        compteur = self.root / ".solar_calls.json"
        solar.save(compteur, [999] * 1950)
        with self.assertRaises(SystemExit):
            solar.reserve(compteur)
