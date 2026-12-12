# Reparación supervisada

Capacidad optativa de P1, desactivada por defecto y configurable por proyecto. Cada intento tiene un solo responsable de dirigir el trabajo. Una petición entrante de un agente termina en verificación. No puede desencadenar una cadena de agentes.

## Ciclo de un intento

| ID | Acción | Condición para continuar |
| --- | --- | --- |
| R1 | Autorizar | La persona elige proveedor, flujo, revisiones, archivos editables, datos que saldrán y presupuesto. Vincular la autorización a ese alcance. Para cambios locales, crear solo la copia privada elegida. |
| R2 | Preparar | Aislar una copia descartable de la candidata, separada de referencia y pruebas. Entregar tarea aprobada y resumen depurado. Explicar antes de autorizar que el código y los archivos leídos también podrían llegar al proveedor. |
| R3 | Proponer | Registrar inicio, progreso, solicitudes de permiso, cambios, consumo disponible y cierre. Recibir un parche revisable. Rechazar archivos fuera del alcance, enlaces que escapen de la raíz o modificaciones a políticas y pruebas protegidas. |
| R4 | Comprobar | Calcular la huella del parche. Repetir primero el caso fallido y después la suite requerida. Devolver una diferencia concreta si falla. Si pasa, presentar parche, evidencia y costo para revisión humana. |
| R5 | Detener | Conservar la última comparación fiable al cancelar, perder permisos, recibir una salida incompleta o repetir dos veces el mismo parche con la misma diferencia. Permitir inspeccionar, descartar o autorizar otro intento. |

Antes de aplicar el parche autorizado, volver a verificar la huella del proyecto. Si hubo cambios concurrentes, detener la aplicación y ofrecer una copia separada para resolver el conflicto. Descartar la propuesta preserva todo cambio propio del usuario. La autorización para corregir jamás aprueba la integración.

## Límites iniciales propuestos

- Hasta **tres intentos y quince minutos por reparación**. El responsable fija el tope económico antes de comenzar. Si se necesita un tope estricto y ningún control externo puede imponerlo, desactivar la reparación desatendida.
- Al cancelar, detener el proceso y sus hijos, impedir solicitudes nuevas e indicar si falta confirmar consumo. Si fallan ambos proveedores, el verificador independiente sigue disponible.
- Conservar la asociación de cada intento con ejecución padre, sesión y revisión en el [registro privado](../ingenieria/estado.md). Aplicar las reglas propias de [Codex](codex.md) y [Claude Code](claude-code.md).

Para ampliar el acceso, superar A7 y medir el [valor de la reparación](../producto/aceptacion.md#valor-de-la-reparación) con casos reservados.
