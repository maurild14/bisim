# Piloto de compra mayorista

La pregunta del equipo de ventas es concreta. Después de volver atrás y confirmar, ¿quedó **exactamente un pedido por 90**, con la moneda y los artículos acordados?

La unidad de migración es una ruta de compra y sus recorridos dependientes. El piloto aprovecha la [migración gradual de Next.js](https://nextjs.org/docs/app/guides/migrating/app-router-migration) de Pages Router a App Router. Los componentes, la estructura de la página y la cantidad de solicitudes HTTP pueden cambiar.

## Quién necesita decidir

| Rol | Decisión que debe facilitar Bisim |
| --- | --- |
| Desarrollo | Ubicar el primer paso distinto, reproducirlo y elegir qué repetir tras el cambio. |
| Responsable del proceso | Definir los efectos obligatorios y autorizar diferencias acotadas. |
| Revisión técnica | Identificar versiones y datos probados y decidir conociendo las lagunas de cobertura. |
| Plataforma y seguridad | Reconstruir qué proceso ejecutó código, qué información salió y quién autorizó cada operación. |

## Del acuerdo a la revisión

1. **Acordar el pedido.** Ventas y desarrollo eligen un cliente mayorista ficticio. Un subtotal de 100 con 10 % de descuento resulta en 90. Se fijan moneda, artículos y cantidad de pedidos. La evidencia decisiva será la lectura independiente de lo guardado.
2. **Estabilizar la referencia.** Elegir revisión conocida, datos sintéticos y entorno descartable. Ejecutar dos veces desde cero. Una referencia inestable o contraria al contrato queda pendiente de revisión humana.
3. **Migrar la candidata.** Recorrer en ambas versiones la compra, la revisión, la vuelta atrás y la confirmación. Ambas confirman 90. Si la candidata persiste 100, señalar «Guardar» como primera diferencia comprobada. Ver [reglas de comparación](../ingenieria/comparacion.md).
4. **Corregir y decidir.** Entregar al agente los pasos y el campo divergente. Cambiar solo la pantalla debe seguir fallando. Tras corregir el pedido, CI comprueba todos los casos obligatorios sobre la revisión exacta. La persona revisora decide si incorpora el parche.

**Límite de la garantía.** La conformidad se refiere a casos aprobados, reglas concretas y un entorno identificado. La equivalencia total de ambas aplicaciones queda fuera de esa garantía. Mostrar siempre las áreas sin comprobar.

## Entregas

| Prioridad | Compromiso |
| --- | --- |
| P0 · Piloto | Verificador local por CLI sin cuenta de IA. Chromium, datos sintéticos, lector de pedidos, habilidades de ambos clientes, MCP local, informe visual y verificación en CI. Pantalla y tráfico ayudan al diagnóstico. |
| P1 · Reparación | Sesiones gestionadas opcionales con Codex o Claude Code, parches revisables, historial, reducción de reproducciones y revisión humana. Se podrán pactar por ruta límites de JavaScript transferido, accesibilidad y metadatos de búsqueda. Una mejora de rendimiento nunca compensa un fallo funcional. |
| P2 · Expansión | Validar otros navegadores y frameworks, descubrimiento asistido de recorridos, conectores adicionales, sesiones remotas y ejecución compartida entre equipos. |

El piloto excluye datos de clientes reales, cobros, migración universal entre frameworks y despliegue automático a producción. Las prioridades se desglosan en [cinco fases](../implementacion.md).
