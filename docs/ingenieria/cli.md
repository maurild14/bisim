# CLI y automatización

La terminal debe funcionar sin proveedor de IA ni integraciones globales. Personas, agentes y CI usan el mismo contrato. El nombre propuesto del ejecutable es `bisim`. La disponibilidad y la sintaxis se validarán en el piloto. Los identificadores de esta tabla describen operaciones, sin fijar comandos.

| ID | Operación | Resultado observable |
| --- | --- | --- |
| C1 | Diagnosticar | Informar versiones, permisos, navegador, aislamiento, espacio disponible, conectores y política de red. Explicar qué falta y cómo resolverlo sin exponer secretos. |
| C2 | Inicializar | Detectar la raíz sin ejecutar instrucciones del repositorio. Proponer preparación, prueba de disponibilidad y reinicio de datos para cada versión. Mostrar los cambios antes de guardar. |
| C3 | Conectar | Detectar clientes, instalar o retirar por separado habilidad y MCP por proyecto. Mostrar archivos afectados, preservar configuraciones previas y [comprobar la conexión](../agentes/conexion.md). |
| C4 | Capturar | Guiar un recorrido o importar una prueba compatible. Proponer puntos de observación. Medir estabilidad de la referencia y solicitar aprobación independiente. |
| C5 | Comparar | Aceptar revisiones y selección de flujos en modo síncrono o diferido. En local, incluir trabajo sin confirmar solo mediante copia privada explícita con huella propia. |
| C6 | Inspeccionar | Consultar estado e informe, abrir el visor, exportar una reproducción depurada y repetir sobre la misma revisión o una candidata nueva. |
| C7 | Interrumpir | Cancelar trabajo propio, liberar recursos y registrar pasos incompletos. Permitir borrar evidencia local según la política de conservación. |

## Canales de salida

- **Terminal.** Mostrar avance, primera diferencia y próxima acción. Permitir salida sin color. Por ejemplo, «Guardar · esperado 90 · guardado 100 · Ver evidencia».
- **Modo máquina.** Reservar la salida estándar para un resultado JSON versionado o, solo a pedido, una secuencia de eventos. Separar diagnósticos por la salida de errores. Sin adornos. Incluir versión de contrato, identificador, revisiones efectivas, estado operativo, veredicto, cobertura, motivo, primera diferencia y referencias autorizadas a evidencia.
- **Modo diferido.** Confirmar únicamente el registro y devolver el identificador que permite consultar el resultado. Aceptar la solicitud no anticipa el veredicto.

## Códigos propuestos para comparación síncrona

| Código | Significado |
| ---: | --- |
| 0 | Conformidad completa |
| 1 | Regresión comprobada |
| 2 | Resultado inconcluso |
| 3 | Configuración insuficiente o permiso denegado |
| 4 | Error interno |
| 5 | Cancelación |

Conservar por separado el [estado operativo y el veredicto](estado.md). Cuando se elige un subconjunto, informar qué quedó fuera del plan ejecutado. La [comprobación de CI](github.md) exige el conjunto obligatorio completo.
