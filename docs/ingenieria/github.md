# Verificación de una solicitud de cambios

El objetivo de P0 es publicar un resultado reproducible para el cambio exacto que se quiere integrar. Los controles de documentación de este repositorio solo revisan archivos del proyecto. El siguiente proceso describe el verificador que se construirá para las aplicaciones migradas.

## Cadena de confianza en GitHub

| ID | Obligación | Cómo verificarla |
| --- | --- | --- |
| CI1 | Al abrir o actualizar un PR, resolver los identificadores exactos de base y candidata. Obtener motor y política desde versiones protegidas. Registrar la revisión combinada cuando haya cola de integración. | El manifiesto identifica el cambio probado y todos los controles que decidieron el resultado. |
| CI2 | Ejecutar código del PR en entornos efímeros sin secretos de publicación. Separar el trabajo privilegiado. Contribuciones externas solo usan el perfil autorizado, sin modelos con credenciales del equipo. | Un cambio en la candidata no accede al publicador, ni puede reemplazar motor o reglas. Aplicar las [prácticas de GitHub Actions](https://docs.github.com/en/actions/reference/security/secure-use). |
| CI3 | Un trabajo requerido de GitHub Actions valida el resultado producido por el proceso confiable. El publicador nunca ejecuta código candidato. | Si se requiere una GitHub App, limitarla a lectura de repositorios autorizados y [escritura de comprobaciones](https://docs.github.com/en/rest/checks/runs) con [credenciales de instalación acotadas](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app). |
| CI4 | Validar revisión actual, política, identidad del verificador, huellas y cobertura antes de publicar. Invalidar ante cambios de revisión o política. | Un commit nuevo cancela o vuelve obsoleto el anterior. Un evento repetido no duplica trabajo. Nunca asociar éxito a otra revisión. |
| CI5 | Ejecutar un control final aun si fallaron pasos previos. Solo la conformidad completa y vigente puede producir éxito. | Forzar fallo, cancelación, omisión y falta de evidencia en la rama piloto. Exigir fallo explícito o control requerido pendiente ante ejecución obligatoria incompleta. |

Las [ramas protegidas de GitHub](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) pueden aceptar controles omitidos o neutrales. Probar el bloqueo en la configuración real, incluida la cola si se utiliza. Permitir abrir el caso preciso del informe depurado sin divulgar evidencia privada.

## Activación y recuperación

Empezar en modo informativo. Tras cumplir los [criterios del piloto](../producto/aceptacion.md), activar el control obligatorio en una rama piloto y verificar CI5. Si una actualización falla, restaurar la versión validada del motor y repetir. Una suspensión requiere decisión humana con motivo y vencimiento. Registrar la suspensión sin emitir una aprobación ficticia.

## Ejecución compartida en P2

Separar coordinador y ejecutores. Usar cola con reservas temporales, almacenamiento transaccional y objetos cifrados por organización. Limitar concurrencia y gasto por proyecto. Exigir inicio de sesión corporativo, autorización por recurso en cada consulta, identidad propia para cada ejecutor y enlaces de corta duración.

Un servidor MCP remoto requiere HTTPS, validación de audiencia y [controles de seguridad del protocolo](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices). Impedir el reenvío indiscriminado de credenciales entre servicios. Antes de abrir la operación remota, exigir revisión independiente del aislamiento entre organizaciones.
