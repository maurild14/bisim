# Interfaz de revisión

**Let the design speak for itself.** La primera diferencia comprobada ocupa el primer plano. Mostrá el paso, las dos cifras y la acción que permite investigarlas. Reservá el detalle para quien lo pida. Conservá las advertencias necesarias para decidir y los nombres accesibles.

## Primera visita

![Portada de Bisim con dos curvas ASCII azules que se cruzan, una acción principal y un enlace al ejemplo.](figuras/portada.png)

Centrar el conjunto en ambos ejes, sin barra de navegación. Mostrar la marca una sola vez y una frase de hasta ocho palabras. «Abrir proyecto» inicia la selección local. «Ver ejemplo» abre la compra sintética sin cuenta ni acceso al repositorio. Al volver, abrir la última ejecución del proyecto. Desde CLI, agente o PR, ir directamente a la evidencia solicitada.

## Vistas y decisiones

| ID | Vista | Qué debe poder hacer la persona |
| --- | --- | --- |
| V1 | Proyecto | Elegir referencia y candidata, confirmar su origen, revisar estabilidad de datos, seleccionar flujos obligatorios y ver qué controles dependen de conectores ausentes. |
| V2 | Integraciones | Identificar cliente, versión, modo, alcance y último diagnóstico. Conectar, verificar o desconectar conservando el historial. |
| V3 | Ejecución | Ver fase, casos completos, fallos y omisiones. Cancelar. Ante desconexión, marcar los datos desactualizados y [recuperar el progreso por ID](../ingenieria/estado.md). |
| V4 | Comparación | Saltar al primer desacuerdo, recorrer ambas versiones por acción y examinar pantalla, red depurada, pedido, regla y momento de observación. |
| V5 | Reparación | En P1, elegir proveedor y alcance, revisar contexto a compartir, permisos y presupuesto. Comparar intentos y revisar el parche. Separar autorización de reparación y decisión de integrar. |
| V6 | Informe | Ver revisiones, cobertura, excepciones, resultados y pasos de reproducción. Exportar un informe depurado y entrar a un caso concreto desde el PR. |

## Conectar un agente

![Diálogo de conexión de un proyecto de ejemplo con selector de agente, dos opciones independientes y Revisar cambios.](figuras/conexion.png)

1. **Elegir.** Recordar opciones por cliente. La guía del agente y el servidor MCP se eligen por separado. Para Claude Code, ofrecer alcance local por defecto y compartir solo por elección explícita.
2. **Revisar.** «Revisar cambios» abre una vista previa sin escrituras. Mostrar rutas, diferencias, conflictos y permisos efectivos. En Codex, si se eligen ambas opciones, incluir la habilidad y `.codex/config.toml`. Permitir volver o cancelar. Guardar únicamente tras confirmación.
3. **Comprobar.** Separar «Instalado», «Herramientas detectadas» y «Prueba completada». El último estado exige una llamada verificada en la [prueba de conexión](../agentes/conexion.md). La [reparación](../agentes/reparacion.md) requiere otra autorización.

## Leer una regresión

![Las dos confirmaciones indican 90. En Guardar, el importe persistido de la candidata es 100 y aparece subrayado.](figuras/comparacion.png)

Centrar V4 en un ancho máximo de **840 px**. Dos columnas iguales con **16 px** de separación. Referencia a la izquierda y candidata a la derecha. Las flechas avanzan ambas por identificador semántico, aunque duren tiempos distintos. Señalar pasos ausentes. El acceso desde el PR empieza en la primera diferencia.

**Ver evidencia** abre revisiones exactas, regla, pedido, tráfico depurado y [traza del paso](https://playwright.dev/docs/trace-viewer). Conservar la posición al cerrar. Si falta el lector, mostrar «Total sin verificar» y aplicar el [criterio de cobertura](../ingenieria/estado.md).

**Más opciones** permite repetir en entornos nuevos o exportar un informe depurado. Mostrar la reparación por separado cuando esté autorizada.

La reproducción de P0 es de lectura. Moverse por la grabación jamás vuelve a enviar un pedido. En P1 se podrá traducir una acción interactiva a una intención y ejecutarla en dos entornos descartables. Detenerse antes de una acción ambigua o fuera del plan.

## Móvil y acceso

![Dos vistas a 390 px. La portada conserva el eje central. El selector alterna capturas mientras ambos importes guardados siguen visibles.](figuras/movil.png)

Hasta **760 px** inclusive, alternar las capturas, mantener ambos importes, paso y veredicto visibles y dejar **16 px** de margen lateral. Preservar los colores de la aplicación capturada.

Ofrecer todas las operaciones por teclado, anunciar cambios de estado y expresar diferencias con valores en texto. Para un enlace ajeno o vencido, explicar que el contenido no está disponible sin revelarlo. Aplicar el [sistema visual](sistema.md) y comprobar [D1–D5](../producto/aceptacion.md#pruebas-de-diseño).
