# Observatorio de la red de recarga de Canarias

Registro periódico del estado operativo de los puntos de recarga públicos de Canarias, a partir de la información que publica el mapa REVE (Red Eléctrica).

- Metodología, fuentes y estructura de datos: [`recarga/README.md`](recarga/README.md).
- Las observaciones se acumulan en releases mensuales (`recarga-estado-AAAAMM`).
- La ronda se ejecuta cada hora con GitHub Actions, con freno automático a cada 4 h si REVE rechaza peticiones.

Los datos proceden de fuentes públicas. Este repositorio no representa a REVE ni a Red Eléctrica.

`recarga/data/semilla/` contiene las observaciones de diciembre de 2026 anteriores a la creación de este repositorio.
