# Aceptación y medición

Estos criterios son **metas propuestas**. Los únicos resultados previos son los [ensayos del PRD](ensayos.md). Antes de medir, fijar máquina de referencia, versiones del navegador, datos, revisiones y conjunto de pruebas. Registrar la configuración y los resultados depurados para que otro equipo pueda repetirlos.

## Pruebas de entrega

| ID | Escenario | Condición de aprobación |
| --- | --- | --- |
| A1 | Cliente independiente | Ejecutar la [CLI](../ingenieria/cli.md) sin proveedor de IA. Para la misma ejecución, CLI, MCP y visor muestran idéntico veredicto, cobertura y primera diferencia. |
| A2 | Ambos agentes | Con cada cliente autorizado en un entorno limpio, descubrir, iniciar, consultar y repetir un caso. Ensayar denegación, desconexión y versión incompatible sin registro global involuntario. Completar la [prueba de conexión](../agentes/conexion.md). |
| A3 | Diferencias ocultas | Con capturas idénticas, detectar importe incorrecto y pedido duplicado. Mantener el fallo ante corrección visual. Aprobar el arreglo real junto al control minorista. |
| A4 | Falsos positivos | Un cambio admitido de estructura DOM conserva el resultado. Un localizador ambiguo o lector ausente deja el caso inconcluso si no hay otra infracción confirmada. |
| A5 | Recuperación | Interrumpir el ejecutor durante el guardado y reiniciar desde datos limpios. No duplicar el pedido ni certificar el paso incompleto. |
| A6 | Confianza y CI | Impedir que la candidata modifique una regla aprobada, publique su propio éxito, exponga información sensible o reutilice el resultado de otra revisión. Probar [controles de datos](../seguridad.md) y [CI1–CI5](../ingenieria/github.md). |
| A7 | Reparación en P1 | Por proveedor, ensayar parche correcto, parche insuficiente y presupuesto agotado. Conservar intentos y exigir revisión antes de incorporar cambios. |

## Pruebas de diseño

| ID | Prueba sobre el [visor](../diseno/visor.md) | Condición de aprobación |
| --- | --- | --- |
| D1 | Claridad | Al menos cuatro de cinco personas identifican sin ayuda el dato divergente y el paso en diez segundos. |
| D2 | Teclado | Foco visible de 2 px. Seguir el [patrón de pestañas de WAI-ARIA](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/). Escape cierra el diálogo y devuelve el foco. Todas las acciones son accesibles por teclado. |
| D3 | Contraste | Mínimo 4,5 a 1 para [texto normal](https://www.w3.org/TR/WCAG22/#contrast-minimum) y 3 a 1 para [señales esenciales](https://www.w3.org/TR/WCAG22/#non-text-contrast). Los estados se distinguen en escala de grises. |
| D4 | Composición | Probar 360, 768, 1024 y 1440 px, zoom al 200 % y nombres largos. Conservar el eje central sin recortes ni superposiciones. |
| D5 | Sin red | Revisar y exportar sin conexión externa. Desactivar color en la CLI a pedido. JSON, trazas y CI sin decoración. |

## Umbrales del piloto

| Medición | Muestra | Meta |
| --- | --- | --- |
| Detección | Al menos 20 fallos sembrados con criticidad fijada antes de ejecutar | 100 % de los críticos y al menos 90 % del total. Contar inconclusos como fallos no detectados. |
| Estabilidad | 100 comparaciones estables de control | A lo sumo una regresión falsa y dos resultados inconclusos. |
| Duración | 30 ejecuciones de 10 flujos definidos con servicios preparados | Percentil 95 de comparación de hasta 5 minutos. |

Informar por separado preparación, comparación, volumen de evidencia y tiempo hasta la primera diferencia. Conservar numeradores y denominadores. Un ensayo aislado no acredita estos umbrales.

## Valor de la reparación

Comparar el mismo agente con pruebas habituales y con Bisim. Mantener constantes cambios, datos, modelos, límites y casos reservados de evaluación. Repetir cada tarea tres veces por proveedor y alternar el orden. Una persona revisora que desconozca la condición valida los resultados.

Medir parches que superan los casos reservados, errores aceptados como correctos, minutos de intervención humana y costo por corrección válida. Informar también intentos fallidos y tamaño de la muestra. Para ampliar P1 se propone reducir el tiempo humano sin aumentar regresiones críticas ni exceder el presupuesto acordado.
