"""Ronda de observación del estado operativo de la red de recarga en Canarias.

Recorre las Locations del catálogo oficial REVE (recarga/catalogo/locations_oficial.csv)
mediante los endpoints públicos del mapa REVE (sin API key ni cuota) y guarda una
fila por EVSE observado.

Reglas metodológicas heredadas de Mapa REVEE:
- Location != EVSE != conector.
- observed_at_utc (momento de la consulta) != status_updated_at (momento declarado por REVE).
- CHARGING no es avería; UNKNOWN no equivale a OUTOFORDER.
- Dos observaciones no prueban continuidad del estado entre ellas.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys
import time

import pandas as pd
import requests

BASE_URL = "https://www.mapareve.es/api/public/v1"
RAIZ = Path(__file__).resolve().parents[1]
CATALOGO = RAIZ / "catalogo" / "locations_oficial.csv"
DESTINO = RAIZ / "data" / "estado"
CABECERAS = {"Accept": "application/json", "User-Agent": "observatorio-recarga-canarias/0.1"}
UMBRAL_FALLO = 0.20  # fracción máxima de Locations fallidas antes de marcar la ronda como errónea


def ahora_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def filas_evse(location_id: str, payload: dict, observado: str, ronda: str) -> list[dict]:
    filas = []
    for evse in payload.get("evses") or []:
        conectores = evse.get("connectors") or []
        potencias = [c.get("max_electric_power") for c in conectores if c.get("max_electric_power")]
        filas.append({
            "ronda_id": ronda,
            "observed_at_utc": observado,
            "location_id": location_id,
            "evse_id": evse.get("evse_id"),
            "physical_reference": evse.get("physical_reference"),
            "status": evse.get("status"),
            "status_updated_at": evse.get("status_updated_at"),
            "evse_last_updated": evse.get("last_updated"),
            "n_conectores": len(conectores),
            "potencia_max_w": max(potencias) if potencias else None,
        })
    return filas


def consultar(sesion: requests.Session, location_id: str, reintentos: int = 2) -> tuple[int | None, dict | None, str | None]:
    ultimo_error = None
    for intento in range(reintentos + 1):
        try:
            r = sesion.get(f"{BASE_URL}/locations/{location_id}", timeout=30)
            if r.status_code == 404:
                return 404, None, "LOCATION_NOT_FOUND"
            if r.ok:
                datos = r.json()
                if isinstance(datos, dict):
                    return r.status_code, datos, None
                ultimo_error = f"formato inesperado: {type(datos).__name__}"
            else:
                ultimo_error = f"HTTP {r.status_code}"
        except (requests.RequestException, ValueError) as exc:
            ultimo_error = f"{type(exc).__name__}: {exc}"[:200]
        time.sleep(2 * (intento + 1))
    return None, None, ultimo_error


def ejecutar(limite: int | None = None, pausa: float = 0.05) -> int:
    catalogo = pd.read_csv(CATALOGO, dtype=str)
    ids = catalogo["location_id"].dropna().unique().tolist()[:limite]
    inicio = datetime.now(timezone.utc)
    ronda = inicio.strftime("%Y%m%dT%H%MZ")
    sesion = requests.Session()
    sesion.headers.update(CABECERAS)

    evses, intentos = [], []
    for location_id in ids:
        t0 = time.perf_counter()
        codigo, datos, error = consultar(sesion, location_id)
        observado = ahora_utc()
        intentos.append({
            "ronda_id": ronda, "observed_at_utc": observado, "location_id": location_id,
            "http_status": codigo, "error": error,
            "n_evses": len(datos.get("evses") or []) if datos else None,
            "ms": round((time.perf_counter() - t0) * 1000),
        })
        if datos:
            evses.extend(filas_evse(location_id, datos, observado, ronda))
        time.sleep(pausa)

    carpeta = DESTINO / inicio.strftime("%Y") / inicio.strftime("%m")
    carpeta.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(evses).to_parquet(carpeta / f"evses_{ronda}.parquet", index=False)
    df_int = pd.DataFrame(intentos)
    df_int.to_parquet(carpeta / f"intentos_{ronda}.parquet", index=False)

    fallidas = int((df_int["error"].notna() & (df_int["http_status"] != 404)).sum())
    no_encontradas = int((df_int["http_status"] == 404).sum())
    duracion = (datetime.now(timezone.utc) - inicio).total_seconds() / 60
    resumen = pd.Series([e["status"] for e in evses]).value_counts().to_dict() if evses else {}
    print(f"Ronda {ronda}: {len(ids)} Locations, {len(evses)} EVSE, "
          f"{fallidas} fallidas, {no_encontradas} no encontradas (404), {duracion:.1f} min")
    print(f"Estados: {resumen}")
    return 1 if ids and fallidas / len(ids) > UMBRAL_FALLO else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limite", type=int, help="consultar solo las N primeras Locations (pruebas)")
    ap.add_argument("--pausa", type=float, default=0.05, help="segundos entre peticiones")
    args = ap.parse_args()
    sys.exit(ejecutar(args.limite, args.pausa))
