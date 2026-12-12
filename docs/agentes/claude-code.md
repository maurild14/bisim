# Claude Code

## P0 · Claude Code solicita una verificación

**CL1 · Habilidad del proyecto.** Generar `.claude/skills/bisim/SKILL.md` desde el contenido común con [Codex](codex.md). Conservar el [mecanismo de activación de Claude Code](https://code.claude.com/docs/en/skills) y comprobar la invocación explícita en una sesión nueva. La habilidad enseña a verificar. Abrir una carpeta jamás activa una reparación.

**CL2 · Servidor local.** Registrar el mismo [servidor MCP](mcp.md) por `stdio` con alcance local para el proyecto. Si se elige compartir la [configuración MCP](https://code.claude.com/docs/en/mcp) mediante `.mcp.json`, presentar la ruta resuelta, argumentos, diferencia y cambio de alcance. Exigir elección explícita y excluir credenciales y rutas personales. El repositorio de Bisim ignora esa configuración local por defecto.

**CL3 · Diagnóstico.** Distinguir servidor ausente, pendiente de aprobación, conectado sin herramientas y operativo. Consultar el [estado MCP y el inventario](https://code.claude.com/docs/en/agent-sdk/mcp). Registrar una llamada comprobada por separado. Si se rechaza un permiso, terminar con una explicación y respetar ese límite en todas las vías.

## P1 · Bisim solicita un parche

- **Sesión.** Usar [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) en TypeScript o Python para iniciar una consulta en la copia candidata. Cargar solo ajustes, servidores y herramientas autorizados. Registrar eventos, ID y resultado. Para [reanudar una sesión](https://code.claude.com/docs/en/agent-sdk/sessions), revalidar el contexto si cambió el proyecto o la revisión. Reconciliar archivos y estado si falta el evento final antes de reintentar.
- **Permisos.** Combinar [reglas y callbacks](https://code.claude.com/docs/en/agent-sdk/permissions) con límites externos de proceso, archivos y red. Una herramienta preautorizada puede resolverse sin llamar al callback. En modo desatendido, rechazar las acciones que requieren decisión humana y guardar el motivo.
- **Alternativa.** El [modo no interactivo](https://code.claude.com/docs/en/headless) ofrece salida estructurada. Puede cargar ajustes del directorio y omitir diálogos habituales de confianza. Empezar en un entorno limpio, declarar las fuentes permitidas y revisar las [precauciones de seguridad](https://code.claude.com/docs/en/security).
- **Identidad y costo.** La sesión interactiva permanece en el cliente. La [política del SDK](https://code.claude.com/docs/en/agent-sdk/overview) exige autorización previa para ofrecer a terceros acceso con cuentas o límites de claude.ai. La ejecución gestionada usa credenciales de API autorizadas. Al agotarse la cuota, detener el [intento](reparacion.md) y conservar los resultados.
