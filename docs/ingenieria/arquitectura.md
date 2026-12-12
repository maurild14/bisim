# Arquitectura y límites de confianza

La CLI, MCP, el visor y CI deben devolver la misma decisión para una ejecución. Un solo comparador aplica las reglas versionadas. El entorno que dirige al agente administra su sesión, herramientas y permisos. Cambiar de proveedor mantiene intacta la definición de éxito.

## Componentes

| Componente | Responsabilidad y autoridad |
| --- | --- |
| CLI, MCP y visor | Identifican proyecto, ejecución y operación y adaptan el contrato común. El navegador del revisor solo recibe evidencia preparada. |
| Coordinador local | Valida permisos, fija revisiones, registra el plan y asigna trabajo. Expone un socket local o una tubería restringida al usuario. |
| Ejecutores A y B | Compilan y sirven referencia y candidata en entornos efímeros separados. Cada uno tiene su propia copia del estado inicial. Sin credenciales ni escritura compartidas. |
| Controlador de pruebas | Desde un entorno independiente, usa Playwright para realizar acciones y observar puntos de control. Un lector autorizado consulta el estado final. |
| Comparador | Evalúa observaciones normalizadas contra reglas aprobadas. Produce veredicto, cobertura y referencias de evidencia sin depender de IA. |
| Adaptadores de agentes | Entregan contexto mínimo, transmiten el progreso y proponen cambios en la candidata. Carecen de escritura sobre los controles. |
| Registro y publicador | El registro guarda manifiestos y evidencia depurada. Solo un proceso autorizado publica la decisión para la revisión comprobada. |

## Recorrido de una solicitud

1. El coordinador verifica identidad y permisos, resuelve las revisiones efectivas, fija entorno y contrato, registra el plan y devuelve un identificador. La [clave de solicitud](estado.md) evita trabajos duplicados.
2. Prepara el par de entornos con datos limpios. Cada ejecutor obtiene únicamente lo permitido por el [perfil de aislamiento](../seguridad.md).
3. El controlador resuelve pasos equivalentes en ambos lados. Recoge observaciones y la lectura independiente. El [comparador](comparacion.md) señala la primera diferencia comprobable y la cobertura pendiente.
4. El registro confirma la decisión antes de notificar a terminal, visor o CI. La consulta posterior recupera el mismo resultado. Un parche abre un [intento vinculado](../agentes/reparacion.md) y una nueva comparación.

## Dos superficies de revisión

**En la máquina local**, el coordinador sirve el visor en bucle local. Las acciones requieren solicitudes autenticadas. El progreso llega por eventos enviados por el servidor, numerados para poder reconectar. Cerrar una pestaña o conversación deja el trabajo en curso.

**En CI**, el equipo obtiene un informe consultable sin servicio permanente. Un agente con los permisos del usuario podría alterar el entorno local. La [decisión que habilita la integración](github.md) se reconstruye con motor y reglas protegidos fuera del alcance de la candidata. El informe local sirve para investigar.
