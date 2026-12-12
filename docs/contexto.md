# Cómo mantener el contexto del proyecto

El entorno del agente administra sesiones, herramientas y permisos. El repositorio conserva lo que debe poder recuperar otra persona o sesión sin leer el historial de una conversación.

## Cómo elegir contexto

1. Entrá por [AGENTS.md](../AGENTS.md) o [CLAUDE.md](../CLAUDE.md). Elegí una condición de salida del [plan](implementacion.md) y revisá el estado de Git. No cargues toda la carpeta por defecto.
2. Abrí el contrato que gobierna ese cambio y su [prueba de aceptación](producto/aceptacion.md). Por ejemplo, para evitar un pedido duplicado después de una interrupción, leé [estado y recuperación](ingenieria/estado.md) y A5. Si cambia el acceso a datos, sumá [seguridad](seguridad.md).
3. Comprobá el caso con datos sintéticos y revisá el cambio preparado. Dejá una referencia al cambio, resultado, limitaciones y próximo paso en el elemento del plan que corresponda. Actualizá la entrada existente. Usá el historial de Git para la cronología.
4. Si una decisión sigue abierta, conservá su condición pendiente. Al resolverla, actualizá el documento responsable y enlazalo desde el plan. Reservá las entradas de raíz para límites universales y rutas de lectura.

## Una fuente por decisión

| Si cambia… | Editá |
| --- | --- |
| El comportamiento esperado | El documento temático del [índice](README.md). Enlazalo desde otros documentos que lo necesiten. |
| El criterio que demuestra ese comportamiento | La fila correspondiente en [aceptación](producto/aceptacion.md). Conservá el identificador. |
| El avance o una decisión pendiente | La fase o fila correspondiente en [implementación](implementacion.md). No marques una fase por completar solo su documentación. |
| Una instrucción común a ambos clientes | Solo [AGENTS.md](../AGENTS.md). Sincronizá la copia para Claude y revisá el diff. |
| Estado temporal, trazas, sesiones o evidencias privadas | Conservá esos datos fuera del árbol versionado, con permisos y retención limitados. |

Los nombres de los archivos de entrada siguen las convenciones de [Codex](https://developers.openai.com/codex/guides/agents-md) y [Claude Code](https://code.claude.com/docs/en/memory). Ambos reciben la misma guía completa. Usar archivos idénticos mantiene visibles los límites de privacidad y diseño al abrir cualquiera de ellos, aun sin resolver importaciones ni enlaces simbólicos.

## Verificación local

Desde la raíz, con Python 3.10 o posterior y sin dependencias adicionales, ejecutá lo siguiente al editar la guía común.

```sh
python scripts/contexto.py --sync
python scripts/contexto.py
git diff --check
```

El primer comando actualiza la copia de Claude solo si falta o sus bytes difieren. Revisá cualquier edición directa antes de sincronizar. La comprobación sin argumentos es de solo lectura y también corre en [GitHub Actions](../.github/workflows/contexto.yml). Comprueba la presencia de las frases de privacidad y diseño al inicio, la igualdad de las guías, los enlaces locales, la navegación desde el índice y las cinco fases. Usá enlaces Markdown en línea con rutas relativas a archivos y títulos únicos para los destinos internos. La comprobación local no requiere red.

Revisá manualmente la vigencia de enlaces externos, el contenido privado y la correspondencia entre cambios y reglas. El verificador de documentación no evalúa el producto ni reemplaza la [revisión de seguridad](../SECURITY.md).

## Fundamento

- La [experiencia de OpenAI con harness engineering](https://openai.com/index/harness-engineering/) orienta el índice corto, el conocimiento versionado en `docs/` y las comprobaciones mecánicas.
- La [ingeniería de contexto de Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) fundamenta la lectura por tarea mediante rutas y nombres descriptivos.
- Las [prácticas para sesiones largas](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) motivan las entregas pequeñas, los criterios observables y la continuidad mediante el plan y Git.
