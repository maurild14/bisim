# Seguridad de Bisim

## Informar un problema en privado

Usá **Security → Report a vulnerability** en GitHub. Seguí la [guía de reporte privado](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately). Incluí la revisión afectada, el impacto, pasos mínimos con datos sintéticos y el resultado esperado. Si el formulario no está disponible, pedí un canal privado sin describir el incidente en público.

Evitá publicar detalles sensibles en issues, PR, comentarios o capturas. Si una credencial pudo quedar expuesta, revocala o rotala de inmediato y avisá por el canal privado. Quitarla del último archivo puede dejar copias en el historial, artefactos y registros. Coordiná su retirada con quienes mantienen el proyecto.

## Antes de compartir

- Usá un entorno de prueba con identidades, servicios y pedidos sintéticos. Conservá evidencia operativa y archivos de autenticación fuera del repositorio.
- Revisá `git status --short`, `git diff --cached --stat` y `git diff --cached` en privado. Inspeccioná también imágenes y metadatos, enlaces, nombres, rutas, mensajes, autores y confirmantes de todos los commits por enviar. Usá una identidad pública y [correo privado de GitHub](https://docs.github.com/en/account-and-profile/reference/email-addresses-reference).
- Excluí secretos, cuentas, sesiones, ubicaciones personales, rutas absolutas, documentos originales y código o datos de terceros sin autorización. Al compartir un fallo, reconstruí el ejemplo con datos ficticios. Si no podés verificar el contenido, bloqueá la publicación o el envío al modelo.
- Revisá también las salidas de scripts y automatizaciones. El archivo de exclusiones y la [protección de envíos de GitHub](https://docs.github.com/en/code-security/concepts/secret-security/push-protection) son capas adicionales. Ninguna detecta todos los datos privados.

Los [controles del producto](docs/seguridad.md) describen requisitos de implementación. Esta política rige desde la primera contribución.
