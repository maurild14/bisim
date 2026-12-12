# Servidor MCP local

Cada cliente inicia un subproceso local mediante [entrada y salida estándar](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio). El servidor traduce mensajes, valida argumentos y autorización y delega en el coordinador. La ejecución sigue disponible por identificador aunque cierre la conversación. Reservar la salida estándar para el protocolo. Enviar diagnósticos filtrados por separado.

## Operaciones permitidas

| Operación | Entrada o restricción | Respuesta mínima |
| --- | --- | --- |
| Consultar capacidades | Identidad y proyecto autorizados | Versión, proyecto, permisos efectivos, límites y tipos de evidencia. |
| Enumerar flujos | Solo recursos del proyecto | Identificadores, cobertura y requisitos de datos, sin valores sensibles ni rutas externas. |
| Iniciar comparación | Revisiones autorizadas, flujos e ID de solicitud | ID de ejecución y estado inicial. Aplicar [idempotencia](../ingenieria/estado.md). |
| Consultar estado | ID de ejecución y opcionalmente última secuencia recibida | Fase, progreso, cobertura, resultado y eventos posteriores. |
| Explicar diferencia | Ejecución y caso permitidos | Primera discrepancia, valores filtrados, pasos previos y referencias a fragmentos permitidos. |
| Repetir o cancelar | Validar identidad y pertenencia | Repetir crea un intento vinculado. Cancelar de nuevo mantiene el efecto de la primera cancelación. |

Una respuesta debe caber en el contexto del agente. Mantener las trazas completas fuera del intercambio. Diferenciar error de transporte, acceso denegado y regresión funcional. El servidor rechaza comandos libres, archivos arbitrarios, aprobación de reglas o excepciones, publicación oficial e inicio recursivo de agentes.

## Compatibilidad por demostrar

| Revisión del protocolo | Contexto | Prueba necesaria |
| --- | --- | --- |
| [2025-06-18](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle) | Solicitada por Codex en el ensayo | Probar inicialización, negociación, inventario y llamada. |
| [2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) | Usada por Claude Code tras intentar descubrir el servidor | Probar descubrimiento, inicialización, llamada y reconexión. |
| [2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) | Versión y capacidades por solicitud, con descubrimiento distinto | Probar detección y recuperación antes de declarar soporte. |

Fijar la biblioteca del protocolo. Ensayar cada cliente según el mecanismo que efectivamente use. Ante una revisión incompatible, devolver diagnóstico sin iniciar trabajo. Ejecutar la [prueba de primera conexión](conexion.md) con ambas herramientas. Los [ensayos iniciales](../producto/ensayos.md) cubren solo una parte de esta matriz.
