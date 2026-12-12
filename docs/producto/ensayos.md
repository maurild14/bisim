# Qué se probó antes del piloto

El PRD registra dos ensayos independientes. Respaldan la viabilidad de conectar clientes y de detectar efectos invisibles en una captura. Queda por comprobar la precisión en repositorios reales, la estabilidad de una migración completa y el valor de la reparación asistida. Estos resultados históricos no equivalen a pruebas ejecutadas en este repositorio.

## Descubrimiento de herramientas

Un servidor MCP temporal por entrada y salida estándar expuso una herramienta de lectura con respuesta ficticia. Se aislaron las configuraciones de las cuentas personales y no se enviaron tareas a modelos.

| Entorno ensayado | Observación | Límite |
| --- | --- | --- |
| Codex CLI 0.166.0 mediante App Server | Enumeró e invocó explícitamente la herramienta en un hilo efímero. Recibió 90 y 100. | Queda por probar la elección espontánea de la herramienta por el modelo. |
| Claude Code 2.1.345 mediante Agent SDK 0.3.346 | Comunicó conexión activa y enumeró la misma herramienta. | No hubo invocación desde Claude ni generación de código. |

Las versiones describen el ensayo. El [contrato MCP](../agentes/mcp.md) diferencia las revisiones observadas de la compatibilidad que todavía debe medirse.

## Una diferencia que el PNG oculta

Dos servicios locales sirvieron formularios HTML sintéticos con bases SQLite independientes. Playwright 1.44.0 y Chrome 158 recorrieron pedido, revisión, vuelta atrás y guardado. Cada caso se comparó seis veces contra una referencia que persistía un único pedido de 90. Se contrastaron los PNG finales y los registros guardados.

| Caso | PNG idénticos | Incumplimientos detectados |
| --- | ---: | ---: |
| Referencia contra sí misma | 6/6 | 0/6 |
| Muestra 90 y guarda 100 | 6/6 | 6/6 |
| Guarda dos pedidos de 90 | 6/6 | 6/6 |
| Corrección que guarda un pedido de 90 | 6/6 | 0/6 |

## Pregunta abierta

El [ejemplo de modernización de Google](https://codelabs.developers.google.com/automating-modernization-with-antigravity) y los [controles personalizados de Meticulous](https://app.meticulous.ai/docs/custom-checks) son antecedentes. El [experimento de P1](aceptacion.md#valor-de-la-reparación) medirá el aporte de combinar reglas de negocio aprobadas, evidencia persistida y reparación supervisada con distintos agentes.
