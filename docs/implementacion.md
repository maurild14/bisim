# Implementación en cinco fases

P0 entrega un verificador local y un control de integración. P1 añade reparación supervisada. P2 evalúa la expansión. Las casillas registran trabajo comprobado. Antes de marcar una, vinculá el cambio y su evidencia reproducible y depurada. Conservá los informes privados fuera del repositorio.

| Fase | Entrega | Condición para avanzar |
| --- | --- | --- |
| [1 · Integración vertical](#fase-1) | P0 · CLI y lectura de pedidos | Reproducir los dos defectos ocultos en revisiones reales. |
| [2 · Conexión de agentes](#fase-2) | P0 · Codex, Claude Code y MCP | Superar A2 en entornos limpios con ambos clientes. |
| [3 · Revisión y CI](#fase-3) | P0 · Visor, recuperación y GitHub | Superar A1–A6, D1–D5 y las metas del piloto. |
| [4 · Reparación supervisada](#fase-4) | P1 · Propuestas de parche | Superar A7 y demostrar una mejora medible. |
| [5 · Expansión](#fase-5) | P2 · Nuevos casos y operación compartida | Justificar demanda y revisar el aislamiento entre organizaciones. |

## Fase 1

### Integración vertical · Plataforma y calidad

**Primera tarea.** Elegir dos revisiones de una tienda y escribir el [contrato de compra](ingenieria/comparacion.md) con el responsable de las reglas. El primer ejemplo debe detectar «Guardar · 90 → 100» aunque las capturas coincidan.

- [ ] Resolver las decisiones del piloto de la tabla final. Fijar los datos sintéticos, el control minorista y el lector independiente. Comprobar el [aislamiento](seguridad.md) antes de ejecutar código externo.
- [ ] Conectar [coordinador, dos ejecutores y controlador](ingenieria/arquitectura.md) con Chromium y Playwright. Reiniciar ambos lados y verificar dos veces la estabilidad de la referencia.
- [ ] Construir el recorrido inicial de [CLI](ingenieria/cli.md) con C1, C2 y C4–C7. Guardar plan, resultado y evidencia depurada. Separar [cobertura, veredicto y estado](ingenieria/estado.md).
- [ ] Reproducir importe incorrecto y pedido duplicado. Ensayar corrección visual, arreglo real, control minorista, cambio de DOM y lectura ausente.

**Salida.** Mostrar desde la terminal, sin proveedor de IA, las dos regresiones persistidas en revisiones reales de la tienda. Adjuntar las pruebas de A3 y A4 y qué sigue sin verificar.

## Fase 2

### Conexión de agentes · Herramientas de desarrollo

**Entrada.** El caso de la fase 1 es reproducible por terminal y se puede recuperar por identificador.

- [ ] Implementar C3 con vista previa, confirmación, instalación repetible y retirada selectiva. Generar ambas habilidades desde una fuente común con activación propia de [Codex](agentes/codex.md) y [Claude Code](agentes/claude-code.md).
- [ ] Exponer las operaciones de [MCP local](agentes/mcp.md) con autorización independiente, diagnóstico, compatibilidad probada y respuestas acotadas. Mantener disponible la CLI autónoma.
- [ ] Completar la [primera conexión](agentes/conexion.md) por cliente, incluidos los casos negativos. Verificar una única ejecución por solicitud y recuperación desde otra sesión.

**Salida.** Superar A2 con ambos diagnósticos depurados en máquinas limpias. Reservar la equivalencia completa con el visor para A1 en la fase 3.

## Fase 3

### Revisión y CI · Frontend, plataforma y seguridad

**Entrada.** Los dos clientes pueden descubrir, solicitar y recuperar la comparación sin ampliar permisos.

- [ ] Construir [portada, V1–V4 y V6](diseno/visor.md) con el [sistema visual](diseno/sistema.md), acceso directo a la primera diferencia, teclado, móvil y exportación sin conexión. Mantener V5 desactivada.
- [ ] Completar cola, reservas, eventos, recuperación tras interrupción, filtrado de datos sensibles, vencimientos y auditoría. Ensayar escritura incierta y fallo de filtrado.
- [ ] Ejecutar [CI1–CI5](ingenieria/github.md) en modo informativo con motor protegido y publicación separada. Probar cambios de revisión, omisiones, cancelación y restauración del motor.
- [ ] Medir [A1–A6, D1–D5 y los umbrales del piloto](producto/aceptacion.md). Tras alcanzarlos, activar el control obligatorio en una rama piloto y comprobar el bloqueo real de resultados incompletos.

**Salida.** Antes de ampliar el acceso, entregar mediciones reproducibles y evidencia de que solo una comparación completa, vigente y confiable habilita el control del PR.

## Fase 4

### Reparación supervisada · Integraciones

**Entrada.** Piloto aprobado y decisiones de P1 resueltas. Mantener la reparación desactivada por defecto.

- [ ] Habilitar V5 por elección explícita. Implementar [R1–R5](agentes/reparacion.md) en copias descartables, con adaptadores de ambos proveedores, límites, historial y revisión humana.
- [ ] Comprobar cada parche con caso fallido y suite completa. Ensayar revocación, interrupción, cambios concurrentes, cuota agotada y repetición sin progreso.
- [ ] Reducir reproducciones conservando el mismo fallo en dos intentos. Evaluar el modo interactivo y límites opcionales por ruta solo con reglas acordadas.
- [ ] Ejecutar A7 y el [experimento de reparación](producto/aceptacion.md#valor-de-la-reparación) con evaluación independiente.

**Salida.** Ampliar acceso solo si ambos proveedores superan A7 y se reduce la intervención humana sin aumentar regresiones críticas ni exceder el presupuesto.

## Fase 5

### Expansión · Producto, plataforma y seguridad

**Entrada.** Resultados del piloto y de P1 disponibles para decidir qué ampliar.

- [ ] Validar demanda de navegadores, frameworks, conectores, descubrimiento asistido y sesiones remotas. Priorizar con casos reales autorizados y datos de prueba.
- [ ] Para [operación compartida](ingenieria/github.md#ejecución-compartida-en-p2), separar coordinador, cola y ejecutores. Probar cuotas, identidad, autorización por recurso, retención y objetos cifrados por organización.
- [ ] Obtener una revisión independiente del aislamiento entre organizaciones antes de habilitar operación remota. Verificar que ni evidencia ni credenciales crucen organizaciones.

**Salida.** Documentar qué capacidades justifican su adopción y cuáles siguen pendientes. Mantener cerrada la operación remota si falta la revisión independiente.

## Decisiones pendientes

| Momento | Decisión | Si sigue pendiente |
| --- | --- | --- |
| Antes del piloto | Seleccionar la tienda y revisiones, responsable de reglas, conector de lectura, sistemas operativos y perfil de aislamiento. | Sin aislamiento, bloquear código desconocido. Sin lector, reducir cobertura y dejar pendiente la persistencia. |
| Al medir | Fijar máquina, navegador, versiones y conjunto de pruebas. | No atribuir al piloto resultados de ensayos previos. |
| Durante P0 | Validar disponibilidad del nombre del ejecutable y sintaxis de la CLI. | Usar identificadores C1–C7 para describir el contrato. La marca Bisim y la dirección visual están definidas. |
| Antes de P1 | Acordar proveedores autorizados, retención, límites de gasto y archivos editables. | Mantener desactivada la reparación gestionada. |
