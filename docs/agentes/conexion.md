# Primera conexión en una máquina limpia

Ejecutar este procedimiento por separado con [Codex](codex.md) y [Claude Code](claude-code.md) en un proyecto sintético. Guardar los dos diagnósticos depurados como evidencia privada de compatibilidad. Usar la misma revisión y el mismo caso para comparar los clientes.

## Quién inicia cada operación

| Modalidad | Cadena de llamadas | Qué debe poder comprobar la persona |
| --- | --- | --- |
| Terminal | Persona → CLI → coordinador nuevo o existente | Resultado sin sesión de IA ni clave de proveedor. |
| Agente con terminal | Agente → habilidad → CLI con salida estructurada | Resumen del fallo en la conversación y acceso local al mismo informe. |
| Agente con MCP | Cliente → servidor local → coordinador | Herramientas y alcance autorizados. Progreso y resultado iguales a los de la terminal. |
| Reparación gestionada en P1 | Coordinador → SDK con contexto nuevo → parche → nueva comparación | Proveedor, intento, permiso, presupuesto restante y diferencia respecto del intento anterior. |

## Secuencia de aceptación de P0

1. **Instalar.** Elegir un cliente y método. Inspeccionar cambios previstos con C3 y cancelar. Verificar que no hubo escrituras. Confirmar después e instalar dos veces. Comparar con el estado inicial para descartar registros duplicados, configuración global involuntaria y sobrescrituras de archivos ajenos.
2. **Verificar.** Abrir una nueva sesión si corresponde. Pedir «Compará la compra mayorista y explicá la primera diferencia». Verificar que se inicia una sola ejecución, que el agente recibe el importe guardado y que el informe abre «Guardar». Comprobar los estados de instalación, descubrimiento y llamada por separado. Repetir explícitamente el caso y comprobar el vínculo con el original.
3. **Recuperar.** Cerrar una sesión durante una prueba. Recuperar el ID desde el historial al iniciar otra sesión y retomar la inspección. Revocar el acceso al proyecto y comprobar que no se entrega evidencia. Ensayar también permiso rechazado y versión incompatible.
4. **Desconectar.** Retirar solo registros creados por Bisim. En una sesión nueva ya no deben ofrecerse esas herramientas. La CLI sigue verificando y los informes existentes conservan su política de retención.

Registrar por cliente las versiones, el método, alcance, resultado de cada paso y motivo de cualquier interrupción. La fase 2 comprueba [A2](../producto/aceptacion.md). La apertura del mismo paso en el visor completa A1 en la fase 3.
