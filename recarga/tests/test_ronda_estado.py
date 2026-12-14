from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import ronda_estado as re_


class TestFilasEvse(unittest.TestCase):
    def test_una_fila_por_evse_y_potencia_maxima(self):
        payload = {"evses": [
            {"evse_id": "ES*A*1", "status": "CHARGING", "status_updated_at": "t1",
             "connectors": [{"max_electric_power": 22000}, {"max_electric_power": 50000}]},
            {"evse_id": "ES*A*2", "status": "OUTOFORDER", "connectors": []},
        ]}
        filas = re_.filas_evse("loc1", payload, "obs", "r1")
        self.assertEqual(len(filas), 2)
        self.assertEqual(filas[0]["potencia_max_w"], 50000)
        self.assertIsNone(filas[1]["potencia_max_w"])
        self.assertEqual({f["location_id"] for f in filas}, {"loc1"})

    def test_sin_evses(self):
        self.assertEqual(re_.filas_evse("loc", {"evses": None}, "o", "r"), [])


class TestConsultar(unittest.TestCase):
    def test_404_no_reintenta(self):
        sesion = MagicMock()
        sesion.get.return_value = MagicMock(status_code=404, ok=False)
        self.assertEqual(re_.consultar(sesion, "x"), (404, None, "LOCATION_NOT_FOUND"))
        self.assertEqual(sesion.get.call_count, 1)

    def test_ok(self):
        sesion = MagicMock()
        sesion.get.return_value = MagicMock(status_code=200, ok=True, json=lambda: {"evses": []})
        self.assertEqual(re_.consultar(sesion, "x"), (200, {"evses": []}, None))


if __name__ == "__main__":
    unittest.main()


class TestFreno(unittest.TestCase):
    def _df(self, errores, estados):
        import pandas as pd
        return pd.DataFrame({"error": errores, "http_status": estados})

    def test_rechazos_activan(self):
        df = self._df(["HTTP 429"] * 3 + [None] * 97, [None] * 3 + [200] * 97)
        self.assertIn("403/429", re_.evaluar_freno(df, None))

    def test_fallos_en_bloque_activan(self):
        df = self._df(["Timeout"] * 11 + [None] * 89, [None] * 11 + [200] * 89)
        self.assertIn("fallidas", re_.evaluar_freno(df, None))

    def test_404_no_cuenta(self):
        df = self._df(["LOCATION_NOT_FOUND"] * 30 + [None] * 70, [404] * 30 + [200] * 70)
        self.assertIsNone(re_.evaluar_freno(df, None))

    def test_freno_caduca(self):
        import json, tempfile
        from datetime import datetime, timedelta, timezone
        ahora = datetime(2026, 12, 14, 13, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            original = re_.FRENO
            re_.FRENO = Path(tmp) / "FRENO.json"
            try:
                re_.FRENO.write_text(json.dumps({"desde_utc": (ahora - timedelta(days=1)).isoformat(), "motivo": "x"}))
                self.assertIsNotNone(re_.freno_activo(ahora))
                self.assertIsNone(re_.freno_activo(ahora + timedelta(days=7)))
            finally:
                re_.FRENO = original
