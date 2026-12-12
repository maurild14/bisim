# Design system

**Let the design speak for itself.** Give each screen one decision. Use position, scale, and contrast to make the decisive value easy to find. White marks the active option. Blue indicates keyboard focus.

![Geist Sans and Geist Mono, the core palette, a white Codex selection, and a blue focus ring on Open project.](figures/identity.png)

## Typography

| Element | Family and weight | Desktop | Mobile | Spacing |
| --- | --- | --- | --- | --- |
| Wordmark | Geist Sans 600 | 72/72 px | 56/60 px | −0.06 em |
| Flow title | Geist Sans 600 | 40/48 px | 32/40 px | −0.06 em |
| Button | Geist Sans 500 | 14/20 px | 14/20 px | Natural |
| Path or revision | Geist Mono 400 | 13/20 px | 13/20 px | Natural |

Use tabular figures in Geist Sans for monetary amounts. Reference A in the PRD shows 72 and 64 px headings from [Vercel's type scale](https://vercel.com/geist/typography). The desktop measurements came from Chrome at 1440 px. Mobile sizes are Bisim design choices. Bundle the [official fonts](https://vercel.com/font) for offline use and check the license in the [Geist repository](https://github.com/vercel/geist-font).

## Color

| Role | Values | Application |
| --- | --- | --- |
| Base and panel | `#000000` and `#0a0a0a` | Separate groups primarily with space. |
| Selector and line | `#171717` and `#242424` | Reserve the line color for decoration. |
| Text and secondary text | `#ffffff` and `#a1a1aa` | Use white with dark text for selected options. |
| Accent | `#3b82f6` | ASCII, keyboard focus, progress and underline at the first difference. Approximately 5.71 to 1 against black. |

## Two paths, one intersection

On the [opening screen](viewer.md#first-visit), draw two curves that cross in the center using Geist Mono characters with varying density and opacity. [ASCII Flow](https://21st.dev/@nikolas-sapa/components/background-ascii-flow) and [ASCII Nodal Lines](https://21st.dev/@nikolas-sapa/components/background-ascii-nodal-lines) provide motion and texture references.

Center the drawing above the brand. Limit it to 580 × 232 px and 93% of the available width. Preserve its aspect ratio on mobile. The [homepage animation](../../viewer/src/flow.ts) moves the full ribbon along a figure eight. Two equal circular arcs meet straight tangents at the crossing. Keep the width constant through both bends. All rows of characters circulate at a steady pace, taking 12 seconds per circuit. Taper sideways motion to zero at the edges so the tops and sides stay round. Mask the return strand beneath the front edge at the crossing. Keep the artwork hidden from assistive technology. The [browser tests](../../viewer/tests/review.spec.mjs) check both circular edges, motion across all four quadrants, pause and resume, and reduced motion.

Inside the viewer a single white loop marks the home button. Blue ASCII contours drift along the lower edge at up to 18 frames per second. The drawing is local canvas code. Keep controls white. A single pause button in the lower right controls both backgrounds and keeps its state when navigating within the app. Stop drawing frames when the tab is hidden, when the screen closes, or when reduced motion is requested. Keep CLI output and exported reports free of animation.

## Components

Reference B in the PRD shows the [21st.dev catalog](https://21st.dev/community/components). Preserve the selected tab's contrast, rounding, and padding. Center the selector and use Geist Sans. Use the catalog as a component guide and audit the public upstream code before adaptation.

| Use | Public shadcn components | Bisim specification |
| --- | --- | --- |
| Navigation | [Sidebar](https://21st.dev/@shadcn/components/sidebar) and [Separator](https://21st.dev/@shadcn/components/separator) | Open from the project menu on demand. Keep it closed while comparing. |
| Actions | [Button](https://21st.dev/@shadcn/components/button) and [Tooltip](https://21st.dev/@shadcn/components/tooltip) | Height of 44 px on entry and 40 px in the viewer. Radius of 10 px. One primary action per view. |
| Search | [Command](https://21st.dev/@shadcn/components/command) and [Input](https://21st.dev/@shadcn/components/input) | Open from the menu, Ctrl+K, or ⌘K. Only search authorized resources. |
| Tabs | [Tabs](https://21st.dev/@shadcn/components/tabs) | Group height of 40 px, 3 px padding, and 12 px radius. White selection at 34 px high with a 9 px radius. |
| Connection | [Dialog](https://21st.dev/@shadcn/components/dialog), [Checkbox](https://21st.dev/@shadcn/components/checkbox), and [Alert Dialog](https://21st.dev/@shadcn/components/alert-dialog) | Center a dialog up to 468 px wide. Separate agent selection from approval of changes. |
| Evidence | [Table](https://21st.dev/@shadcn/components/table) and [Dropdown Menu](https://21st.dev/@shadcn/components/dropdown-menu) | Open the table from View evidence. Group reruns and export under More options. |
| Waiting | [Progress](https://21st.dev/@shadcn/components/progress) and [Skeleton](https://21st.dev/@shadcn/components/skeleton) | Show the current stage when the total is unknown. Reserve space to avoid layout shifts. |

Use 16 px [Lucide icons](https://lucide.dev/icons/) with accessible names for icon-only actions. Allow 8–12 px within groups and 24–40 px between groups.

## Component sources

- The [shared controls](../../viewer/src/ui.tsx) and [form components](../../viewer/src/parts.tsx) adapt shadcn's [New York v4 registry](https://github.com/shadcn-ui/ui/tree/main/apps/v4/registry/new-york-v4/ui) under the [MIT license](../../viewer/LICENSE.shadcn). Use Radix UI 1.8.4, cmdk 1.1.1, Lucide React 1.91.0, class-variance-authority 0.7.1 and clsx 2.1.1 with local CSS. Native form and table elements cover simple cases. A searchable dialog replaces a permanent sidebar.
- The moving tab selection adapts [Elia Kuratli's tabs on 21st.dev](https://21st.dev/@kuratlielia/components/tabs) through the [Arc registry](https://github.com/kuratlielia/arc-library/blob/main/public/r/tabs.json), under [MIT](../../viewer/LICENSE.arc), with Motion 15.0.2. Radix handles selection and keyboard focus. The [contour drawing](../../viewer/src/identity.tsx) and homepage ribbon are original canvas implementations. The visual references include the two ASCII components above and [Le Thanh’s Animated Infinity Background](https://21st.dev/@minhxthanh/components/animated-infinity-background).
- Following the [Libraries.dev skill](https://libraries.dev/skill), use Jakub Antalik's MIT-licensed `thinking-orbs` 0.3.2 after two seconds of waiting. Limit `border-beam` 1.4.1 to a narrow blue line after 3.1 seconds of active comparison. Keep the current stage readable without either effect.
- [Pinned dependencies](../../viewer/package-lock.json) include React 19.3.1 and both Geist families via Fontsource 5.3.1 under the SIL Open Font License. The [build](../../viewer/build.mjs) collects bundled license notices. The HTML export includes font licenses. No view loads remote assets.

Review upstream changes and [catalog terms](https://21st.dev/terms) during upgrades. Check the [browser tests](../../CONTRIBUTING.md#test-the-viewer) before publishing.
