# Contrato de comportamiento

Un contrato define una intención de negocio, datos iniciales, pasos permitidos y los efectos que el cliente exige observar. Cada regla tiene responsable, versión, severidad y fuente de evidencia. Un agente puede sugerir reglas. Una persona autorizada las aprueba.

## Ejemplo de comprobación

En la [compra mayorista](../producto/piloto.md), el último punto de observación es «Guardar». Para una moneda de dos decimales, 90 equivalen a 9000 unidades menores. La moneda debe declararse en los datos de prueba. El símbolo mostrado por sí solo resulta insuficiente.

| Pantalla en ambos lados | Persistencia de referencia | Persistencia candidata | Lectura del caso |
| --- | --- | --- | --- |
| 90 | Un pedido de 90 | Un pedido de 100 | Regresión de importe, incluso tras un arreglo visual |
| 90 | Un pedido de 90 | Dos pedidos de 90 | Regresión de cantidad, incluso si cada importe es correcto |
| 90 | Un pedido de 90 | Lector ausente | Persistencia sin verificar. Inconclusa si no hay otro fallo confirmado |
| 90 | Un pedido de 90 | Un pedido de 90 | Comprobar todavía moneda, artículos y demás reglas obligatorias |

## Algoritmo

1. **Preparar.** Fijar revisiones, dependencias, navegador, idioma, zona horaria, reloj, semilla y servicios externos. Partir de dos copias independientes. Los [contextos de Playwright](https://playwright.dev/docs/browser-contexts) separan cookies y almacenamiento web. Aislar además bases de datos, colas y servicios. Validar dos ejecuciones limpias de la referencia.
2. **Reproducir.** Resolver cada acción por rol, nombre accesible o identificador acordado. Se permiten localizadores distintos para el mismo paso semántico. Detener el caso ante una correspondencia ambigua y registrar la cobertura pendiente.
3. **Observar.** Esperar una condición observable con límite de tiempo. Capturar estado visible, navegación y resultado del negocio en los puntos acordados. Para cada escritura, leer de una fuente independiente. Un simulador que siempre devuelve el valor esperado invalida la prueba de persistencia. Con imágenes solas, declarar cobertura visual parcial.
4. **Normalizar.** Enumerar campos variables y tolerancias aceptadas. Comparar importes en unidades menores con moneda explícita. Mantener identidad de las operaciones, cantidad y orden cuando sea significativo. Nunca normalizar un duplicado hasta hacerlo desaparecer.
5. **Decidir.** Contrastar con el contrato y la referencia aprobada. Informar el primer paso observable que diverge, la regla y los valores permitidos. La causa raíz requiere investigación aparte. Aplicar la [decisión de cobertura](estado.md) incluso si se confirmó un fallo.

## Cambios legítimos y referencias inestables

Si la referencia incumple la regla o varía entre ejecuciones, detener su aprobación. Corregir la referencia o revisar el contrato con su responsable. Nunca reescribir automáticamente la referencia después de un fallo.

Una excepción requiere regla afectada, aprobación, justificación, alcance, vencimiento y una nueva comparación. Mostrarla en el informe. Una excepción vencida o ajena al caso carece de efecto.

## Reducción de una reproducción en P1

Retirar acciones y repetir desde la misma semilla. Conservar la secuencia más corta encontrada que mantenga **el mismo incumplimiento en dos intentos**. Si la reducción falla, entregar el recorrido original. Esta heurística no garantiza un mínimo matemático.
