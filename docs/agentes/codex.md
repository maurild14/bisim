# Codex

## P0 · Codex solicita una verificación

**CX1 · Habilidad del proyecto.** Instalar una [habilidad de Codex](https://developers.openai.com/codex/skills/) en `.agents/skills/bisim/SKILL.md` del proyecto elegido. Generar el contenido común desde la misma fuente que para [Claude Code](claude-code.md). Explicar selección del flujo, llamada a la [CLI](../ingenieria/cli.md), interpretación de errores y resumen de la primera diferencia. Permitir invocación explícita. CI debe funcionar aunque el modelo ignore la habilidad.

**CX2 · MCP local.** Registrar el [servidor](mcp.md) instalado con versión fijada y transporte `stdio`. Para un proyecto de confianza, mostrar el alcance y el cambio de [configuración MCP](https://developers.openai.com/codex/mcp/) en `.codex/config.toml`. Pedir confirmación antes de escribir. Comprobar el inventario y hacer una llamada de prueba. Si MCP está bloqueado, ofrecer la terminal únicamente cuando la política la autorice por separado.

**CX3 · Permisos.** Un servidor MCP del proyecto puede ejecutar comandos fuera del aislamiento del agente según la [guía no interactiva](https://developers.openai.com/codex/noninteractive/). El servidor valida identidad, raíz autorizada y operación declarada por su cuenta. Mantener activos los [controles de aprobación y aislamiento](https://developers.openai.com/codex/agent-approvals-security/).

## P1 · Bisim solicita un parche

| Interfaz | Cuándo utilizarla | Qué conservar |
| --- | --- | --- |
| [Codex SDK](https://developers.openai.com/codex/sdk/) | Opción preferida para iniciar un hilo en la copia candidata, enviar la tarea y recuperarlo por ID. | Asociación entre intento, proveedor, revisión e hilo. |
| [Ejecución no interactiva](https://developers.openai.com/codex/noninteractive/) | Tarea breve en proceso aislado. Leer eventos JSON por línea. | Cierre comprobado y parche para verificación independiente. |
| [App Server](https://developers.openai.com/codex/app-server/) | Cliente con conversación, aprobaciones e interrupciones interactivas. Usar transporte local y validar el esquema instalado. | Estado de la conversación, decisiones y motivo de cierre. |

La sesión asistida queda en el cliente del usuario. La automatización requiere [identidad autorizada](https://developers.openai.com/codex/auth/) y credenciales de servicio limitadas. No copiar sesiones personales. Bisim ofrece MCP a Codex. Para iniciar Codex, el coordinador usa la interfaz de automatización autorizada bajo el [ciclo de reparación](reparacion.md).

Si se corta el flujo de eventos sin confirmación, marcar el intento como interrumpido, conservar el identificador y revisar si existe un parche parcial. Al reabrir el informe debe persistir la evidencia. Si ya no existe el hilo, ofrecer uno nuevo sobre la revisión identificada con autorización renovada.
