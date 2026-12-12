# Bisim

Dos versiones de una tienda muestran **$90**. Una guarda **$100**. Bisim busca el primer paso en el que una migración cambia el resultado de una operación.

![Maqueta de Bisim. En Guardar, ambas pantallas confirman $90 y la candidata registra $100.](docs/diseno/figuras/comparacion.png)

**Estado del proyecto** · Especificación y plan de trabajo. Todavía no hay un ejecutable para instalar. La imagen muestra el diseño propuesto con datos sintéticos.

El primer piloto seguirá una compra mayorista al migrar de Pages Router a App Router en Next.js. El verificador local recorrerá ambas versiones en Chromium y consultará los pedidos guardados. La CLI, el visor, los agentes y CI compartirán el resultado. Solo se certifican los casos y las reglas comprobados en ese entorno.

[Empezar por la fase 1](docs/implementacion.md#fase-1) · [Explorar el PRD](docs/README.md) · [Ver las maquetas](docs/diseno/visor.md)

## Contribuir

Elegí un criterio de [aceptación](docs/producto/aceptacion.md) y revisá el [mapa de trabajo](AGENTS.md). Incluí un ejemplo sintético, cómo verificarlo y qué sigue pendiente. Para revisar la documentación con Python 3.10 o posterior, ejecutá `python scripts/contexto.py` desde la raíz. Solo requiere la biblioteca estándar.

Leé la [política de seguridad](SECURITY.md) antes de compartir un informe. Usamos la [licencia MIT](LICENSE).
