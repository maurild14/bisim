# Estado, persistencia y recuperación

Al iniciar el piloto, cada proyecto admite **un par de entornos simultáneos**. Las solicitudes restantes esperan en una cola visible y cancelable. Guardar los metadatos locales de forma transaccional en SQLite y la evidencia fuera del repositorio con acceso restringido por usuario.

## Registro mínimo privado

| Entidad | Campos que se necesitan |
| --- | --- |
| Proyecto y contrato | Raíz canónica, propietario, política aprobada, conectores, versiones, flujos obligatorios y excepciones vigentes. |
| Ejecución | ID, origen, actor, revisiones efectivas, huella del entorno, plan, versión del motor y marca temporal. |
| Intento | Ejecución padre, proveedor, sesión, límites, huella del parche, tiempos, consumo disponible y razón de cierre. |
| Paso y evidencia | Flujo, posición semántica, observaciones A y B, regla, valores depurados, huella del archivo y fecha de eliminación. |
| Decisión | Veredicto, cobertura, motivos, identidad del verificador, aprobaciones humanas e historial de publicación. |

La exportación es una proyección filtrada de este registro. Aplicar [minimización y retención](../seguridad.md) también a identificadores y rutas.

## Dos preguntas independientes

**¿Qué ocurrió con la ejecución?** Registrada → preparada → en curso → en evaluación → terminada. Puede esperar aprobación. Registrar cancelación, interrupción o error de infraestructura aunque haya pasos correctos. El visor y los agentes muestran ese motivo por separado.

**¿Qué quedó comprobado?** Evaluar primero los incumplimientos confirmados y después la cobertura.

| Condición | Veredicto | Consecuencia |
| --- | --- | --- |
| Al menos un incumplimiento confirmado | Regresión | Mostrar también la cobertura parcial si la hay. |
| Sin fallo confirmado y falta evidencia obligatoria, hay inestabilidad o quedó trabajo incompleto | Inconclusa | Marcar pasos pendientes y explicar la causa. |
| Todas las reglas obligatorias pasaron con evidencia válida | Conforme | Solo habilita el control de CI si la ejecución es completa, confiable y vigente. |

## Reintentos seguros

- Validar identidad y pertenencia en cada acceso. La misma clave de solicitud para el mismo plan autorizado devuelve la ejecución original. Si la clave se reutiliza con otro plan, rechazarla. Una repetición explícita tiene clave propia y crea un intento enlazado.
- Numerar eventos. El visor guarda el último número confirmado y solicita los siguientes al reconectar. Marcar información desactualizada hasta recuperar el progreso.
- Renovar una reserva temporal por ejecutor. Si vence, invalidar al ejecutor anterior e impedir que confirme un resultado tardío. Reiniciar el caso con estado limpio. Nunca reanudar una escritura de resultado desconocido.
- Al reiniciar el coordinador, limpiar recursos abandonados, registrar la causa de interrupción y preservar evidencia válida. Cancelar dos veces tiene el mismo efecto que cancelar una vez.

La prueba [A5](../producto/aceptacion.md) interrumpe el guardado para distinguir una recuperación correcta de una duplicación silenciosa.
