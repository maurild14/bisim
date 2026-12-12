# Mapa del PRD de Bisim

**Versión 0.3 · 12 de diciembre de 2026** · Producto, diseño, ingeniería y seguridad.

Bisim verificará operaciones de negocio entre dos versiones de una aplicación web. El equipo aprueba las reglas. Un motor local recoge evidencia independiente. Una persona decide si integra el cambio.

Para empezar a construir, abrí el [plan de implementación](implementacion.md). Para retomar una tarea, usá los identificadores de esta tabla. Cada fila indica dónde se mantiene el requisito.

| Sección | Documento | Pregunta que resuelve |
| --- | --- | --- |
| 1 | [Viabilidad y ensayos](producto/ensayos.md) | ¿Qué se observó y qué queda por demostrar? |
| 2 | [Piloto y alcance](producto/piloto.md) | ¿Qué compra debe conservarse y para quién? |
| 3 | [Arquitectura](ingenieria/arquitectura.md) | ¿Quién ejecuta, quién compara y quién autoriza? |
| 4 | [CLI](ingenieria/cli.md) | ¿Qué operaciones C1–C7 y salidas ofrece la terminal? |
| 5 | [Codex](agentes/codex.md) | ¿Cómo se conecta y cómo se recupera un hilo? |
| 6 | [Claude Code](agentes/claude-code.md) | ¿Cómo se limitan herramientas, configuración y sesiones? |
| 7 | [Servidor MCP](agentes/mcp.md) | ¿Qué puede pedir un cliente y con qué protocolo? |
| 8 | [Reparación supervisada](agentes/reparacion.md) | ¿Cómo se autoriza, comprueba y detiene un intento R1–R5? |
| 9 | [Comparación](ingenieria/comparacion.md) | ¿Qué constituye una diferencia verificable? |
| 10 | [Visor](diseno/visor.md) y [sistema visual](diseno/sistema.md) | ¿Cómo se presentan V1–V6 y las cinco maquetas? |
| 11 | [Estado y recuperación](ingenieria/estado.md) | ¿Qué se conserva y cómo se repite sin duplicar? |
| 12 | [Seguridad y datos](seguridad.md) | ¿Qué debe quedar aislado, filtrado o bloqueado? |
| 13 | [GitHub y despliegue](ingenieria/github.md) | ¿Cómo se publica el resultado de la revisión correcta, CI1–CI5? |
| 14 | [Aceptación y medición](producto/aceptacion.md) | ¿Cómo se prueban A1–A7, D1–D5 y las metas? |
| 15 | [Implementación](implementacion.md) | ¿En qué orden se entrega y qué decisiones siguen abiertas? |
| Anexo | [Primera conexión](agentes/conexion.md) | ¿Cómo se valida cada cliente en una máquina limpia? |

## Cómo interpretar los documentos

- Los [ensayos previos](producto/ensayos.md) registran observaciones del PRD. Las maquetas ilustran una propuesta. Los demás requisitos describen trabajo por realizar.
- P0, P1 y P2 identifican el alcance de cada entrega. Las cinco fases ordenan el desarrollo. El plan conserva la evidencia de avance y las decisiones pendientes.
- Las fuentes externas se enlazan en el requisito correspondiente. Las [prácticas de contexto](contexto.md) y la [política de publicación](../SECURITY.md) rigen el trabajo en este repositorio.
