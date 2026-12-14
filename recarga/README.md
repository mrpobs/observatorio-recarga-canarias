# Módulo de recarga

Observación periódica del estado operativo de los puntos de recarga públicos de Canarias.

## Fuentes

- **Catálogo** (`catalogo/`): Locations y EVSE oficiales de Canarias según la API autenticada de REVE, corte 16/09/2026 (631 Locations y 1.758 registros Location-EVSE), heredado del proyecto Mapa REVEE. Pendiente: actualización periódica del catálogo.
- **Estado operativo**: endpoints públicos del mapa REVE (`/api/public/v1/locations/{id}`), sin API key ni consumo de cuota. No es una API documentada, por lo que puede cambiar sin aviso.

## Datos

- `data/estado/historico_pre_v1.parquet`: 7.076 observaciones (24/08/2026 a 04/09/2026) del proyecto anterior.
- Release `recarga-estado-AAAAMM`, fichero `evses_AAAAMM.parquet`: una fila por EVSE observado en cada ronda del mes.
- Misma release, fichero `intentos_AAAAMM.parquet`: resultado de cada consulta por Location (HTTP, error, duración).

Las rondas no se versionan en el repositorio: cada ejecución las acumula en la release del mes (`scripts/recarga_release.py`). Para trabajar en local: `python scripts/recarga_release.py bajar 202612`.

La ronda se ejecuta cada hora con GitHub Actions (`.github/workflows/recarga-estado.yml`). Si REVE responde con 403/429 o fallan más del 10 % de las consultas, se crea `recarga/FRENO.json` y durante 7 días la ronda solo se ejecuta cada 4 h; la ejecución que lo activa sale en rojo para que llegue el aviso por correo.

## Reglas metodológicas

- Location, EVSE y conector son unidades distintas.
- `observed_at_utc` (consulta) no es `status_updated_at` (declarado por REVE).
- `CHARGING` no es avería y `UNKNOWN` no equivale a `OUTOFORDER`.
- Dos observaciones no prueban que el estado se mantuviera entre ellas: la duración de una avería se acota entre observaciones, no se mide exactamente.
