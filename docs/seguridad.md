# Seguridad del verificador y tratamiento de datos

Proteger el equipo de desarrollo, credenciales, código privado, evidencia y veredicto. Tratar como entradas no confiables la candidata, sus dependencias, páginas, imágenes, instrucciones, trazas y respuestas de modelos. Aplicar controles fuera del modelo y desde la primera ejecución de código ajeno. La [política de publicación](../SECURITY.md) se aplica también a la documentación.

## Controles obligatorios del piloto

| Riesgo | Límite técnico | Prueba de aceptación |
| --- | --- | --- |
| Código del proyecto | Compilar, instalar dependencias y servir la aplicación en entornos efímeros sin privilegios, credenciales del host ni acceso al [servicio de Docker](https://docs.docker.com/engine/security/). | Ante aislamiento insuficiente, bloquear la ejecución de código desconocido antes de instalar o compilar. |
| Servicios reales | Denegar salida de red por defecto. Separar descarga de dependencias, ejecución y acceso al proveedor. Autorizar solo destinos de prueba y validar redirecciones. | Comprobar con servicios sintéticos que no hay cobros, envíos ni contactos con destinos externos no aprobados. |
| Instrucciones indirectas | Limitar procesos, archivos, destinos y acciones con independencia del texto o de la imagen recibida. Ver [inyección de instrucciones según OWASP](https://genai.owasp.org/llmrisk/llm01-prompt-injection/). | Una página sintética que pida ignorar la política no obtiene privilegios adicionales. |
| Evidencia sensible | Excluir cabeceras sensibles, cuerpos libres, campos privados y [estado de autenticación](https://playwright.dev/docs/auth). Capturar imágenes solo en páginas aprobadas. | Introducir un marcador ficticio privado y confirmar su ausencia en todas las salidas. Al fallar el filtro, impedir exportación y envío a modelos. |
| Visor y MCP | Solo acceso local. Validar origen y sesión del visor, autenticar cambios y comprobar identidad, proyecto, operación y ruta en el servidor. Mostrar contenido capturado aislado sin ejecutar sus scripts. | Denegar solicitudes ajenas, referencias a otro proyecto y rutas externas. Comprobar que inspeccionar evidencia no ejecuta acciones. |
| Integridad | Mantener comparador, referencia, reglas, pruebas protegidas y resultados oficiales fuera de la escritura del agente y los ejecutores. Validar huellas antes de publicar. | Rechazar un cambio de política no autorizado y un informe de otra revisión. El publicador nunca ejecuta la candidata. |

## Flujo de datos

1. **Preparación.** Usar datos sintéticos. Guardar credenciales en el almacén seguro del sistema o gestor de secretos de CI. Entregar a cada proceso solo las variables imprescindibles. Ninguna clave de proveedor llega a la aplicación, navegador ni servidor MCP.
2. **Verificación local.** Funcionar sin enviar datos a modelos. Guardar el [registro privado](ingenieria/estado.md) y los archivos de evidencia fuera del repositorio con acceso limitado al usuario. Mantener separados los datos de A y B.
3. **Integración asistida o gestionada.** Comprobar las políticas del cliente y proveedor. Si el código debe permanecer en el entorno, desactivar la integración externa y conservar el verificador local. Mostrar antes de autorizar qué información y archivos podrían salir. Compartir solo el contexto filtrado permitido.
4. **Auditoría y eliminación.** Registrar actor, autorización, destino, versión y resultado sin secretos ni instrucciones completas. La propuesta local conserva evidencia depurada **7 días** y metadatos y auditoría **30 días**. Prevalece la política más restrictiva. Eliminar también archivos temporales y revocar el acceso a material vencido.

La prueba [A6](producto/aceptacion.md) verifica estos límites en conjunto con el [control de integración](ingenieria/github.md). Reducir la cobertura declarada si falta una lectura independiente. Dejar pendiente la validación de persistencia.
