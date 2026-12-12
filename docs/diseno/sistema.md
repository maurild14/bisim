# Sistema visual de Bisim

**Let the design speak for itself.** Una decisión por pantalla. La ubicación, el contraste y la escala distinguen el dato principal. El blanco identifica la opción seleccionada. El azul señala el foco del teclado.

![Geist Sans y Geist Mono, paleta, selección blanca de Codex y foco azul en el botón Abrir proyecto.](figuras/identidad.png)

## Tipografía

| Elemento | Familia y peso | Escritorio | Móvil | Ajuste |
| --- | --- | --- | --- | --- |
| Marca | Geist Sans 600 | 72/72 px | 56/60 px | −0,06 em |
| Título del flujo | Geist Sans 600 | 40/48 px | 32/40 px | −0,06 em |
| Botón | Geist Sans 500 | 14/20 px | 14/20 px | Espaciado natural |
| Ruta o revisión | Geist Mono 400 | 13/20 px | 13/20 px | Cifras tabulares en Geist Sans para importes |

La referencia A del PRD es la [escala de Vercel](https://vercel.com/geist/typography), con muestras de encabezados de 72 y 64 px. El PRD documenta mediciones de escritorio en Chrome a 1440 px. Los tamaños móviles son decisiones de Bisim. Empaquetar las [fuentes oficiales](https://vercel.com/font) para funcionar sin conexión y comprobar la licencia en el [repositorio de Geist](https://github.com/vercel/geist-font).

## Paleta

| Función | Valor | Uso |
| --- | --- | --- |
| Fondo y panel | `#000000` y `#0a0a0a` | Separar grupos principalmente con espacio. |
| Selector y líneas | `#171717` y `#242424` | Reservar las líneas para decoración. |
| Texto y apoyo | `#ffffff` y `#a1a1aa` | Usar blanco también para la selección activa, con texto oscuro. |
| Acento | `#3b82f6` | ASCII, foco, indicador de estado y subrayado de la primera diferencia. Contraste aproximado de 5,71 a 1 sobre negro. |

## Dos recorridos que se cruzan

Solo en la [portada](visor.md#primera-visita), trazar dos curvas que se cruzan en el centro con caracteres de Geist Mono. Variar densidad y opacidad. Inspiración de textura y movimiento en [ASCII Flow](https://21st.dev/@nikolas-sapa/components/background-ascii-flow) y [ASCII Nodal Lines](https://21st.dev/@nikolas-sapa/components/background-ascii-nodal-lines).

Centrar el dibujo sobre la marca. Máximo de 580 × 232 px y 93 % del ancho disponible, conservando la proporción en móvil. Partir de una composición estática y excluirla de la lectura asistida. Si se anima, limitar la entrada a cuatro segundos a 24 cuadros por segundo. Con movimiento reducido, mostrar el dibujo fijo. Detener la animación al salir. Mantener visor y terminal libres de arte decorativo.

## Componentes y medidas

La referencia B es el [catálogo de 21st.dev](https://21st.dev/community/components). Su selector muestra la opción activa en blanco sobre negro. Conservar contraste, radios y relleno, con el selector centrado en Geist Sans. El PRD tomó referencias visuales externas y no verificó el código interno del catálogo.

| Uso | Piezas públicas de shadcn | Aplicación |
| --- | --- | --- |
| Navegación | [Sidebar](https://21st.dev/@shadcn/components/sidebar) y [Separator](https://21st.dev/@shadcn/components/separator) | Abrir desde el menú del proyecto. Mantener cerrada en comparación. |
| Acciones | [Button](https://21st.dev/@shadcn/components/button) y [Tooltip](https://21st.dev/@shadcn/components/tooltip) | Altura de 44 px en portada y 40 px en visor. Radio de 10 px. Una acción principal por vista. |
| Búsqueda | [Command](https://21st.dev/@shadcn/components/command) e [Input](https://21st.dev/@shadcn/components/input) | Menú, Ctrl+K o ⌘K. Buscar solo entre recursos autorizados. |
| Pestañas | [Tabs](https://21st.dev/@shadcn/components/tabs) | Grupo de 40 px, relleno de 3 px y radio de 12 px. Selección blanca de 34 px y radio de 9 px. |
| Conexión | [Dialog](https://21st.dev/@shadcn/components/dialog), [Checkbox](https://21st.dev/@shadcn/components/checkbox) y [Alert Dialog](https://21st.dev/@shadcn/components/alert-dialog) | Diálogo centrado de hasta 468 px. Elegir agente y aprobar cambios en pasos distintos. |
| Evidencia | [Table](https://21st.dev/@shadcn/components/table) y [Dropdown Menu](https://21st.dev/@shadcn/components/dropdown-menu) | Tabla en «Ver evidencia». Repetir y exportar en «Más opciones». |
| Espera | [Progress](https://21st.dev/@shadcn/components/progress) y [Skeleton](https://21st.dev/@shadcn/components/skeleton) | Mostrar fase si se desconoce el total. Reservar espacio para evitar saltos. |

Usar [Lucide](https://lucide.dev/icons/) de 16 px y dar nombre accesible a cada acción sin texto. Dejar 8–12 px dentro de cada grupo y 24–40 px entre grupos.

Al incorporar una pieza, registrar autor, versión, licencia y dependencias. Revisar el código y los [términos del catálogo](https://21st.dev/terms). Documentar sustituciones. Los informes deben abrirse sin descargar componentes externos.
