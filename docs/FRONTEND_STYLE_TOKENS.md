# Frontend Style Tokens and Responsive Breakpoints

This document describes the theme variables, typography, visual tokens, and responsive breakpoints used by the frontend.

The frontend has two styling sources that contributors should be aware of:

- `frontend/index.html` — active application entry point with inline styles, theme variables, and responsive media queries.
- `frontend/style.css` — modular stylesheet not currently linked by `index.html`; its token system is kept separate.

These sources use related styling concepts, but their variable names and values are not identical. Changes to the active application should be made in `index.html`; do not assume that changing a variable in one file automatically changes the other.

## 1. Modular Stylesheet: `frontend/style.css`

The modular stylesheet defines its own tokens in `:root`; it is not loaded by the current application entry point.

### Dark theme tokens

The default theme uses the following variables:

| Variable | Value | Purpose |
|---|---|---|
| `--bg` | `#0b1115` | Main background |
| `--bg-2` | `#111a20` | Secondary background |
| `--bg-3` | `#18242c` | Elevated background |
| `--bg-4` | `#22323b` | Additional background level |
| `--border` | `#26363c` | Standard border |
| `--border-2` | `#3b5057` | Stronger border |
| `--text` | `#edf5f5` | Primary text |
| `--text-2` | `#a5b7bc` | Secondary text |
| `--text-3` | `#82969c` | Muted text |
| `--accent-blue` | `#73dec4` | Teal accent |
| `--accent-red` | `#ff8585` | Error status |
| `--accent-green` | `#6bd5a5` | Success status |
| `--accent-purple` | `#91a7ff` | Secondary accent |
| `--accent-yellow` | `#f1c777` | Warning status |
| `--radius` | `8px` | Standard corner radius |
| `--radius-lg` | `12px` | Larger corner radius |
| `--font-mono` | `'Geist Mono', 'Fira Code', monospace` | Monospaced typography |
| `--font-serif` | `'Instrument Serif', Georgia, serif` | Serif typography |
| `--transition` | `0.18s ease` | Standard transition timing |

### Light theme

The light theme overrides background, border, text, and semantic accent variables through the `[data-theme="light"]` selector.

| Variable | Value |
|---|---|
| `--bg` | `#f3f8f7` |
| `--bg-2` | `#ffffff` |
| `--bg-3` | `#eaf2f1` |
| `--bg-4` | `#dce9e7` |
| `--border` | `#d5e0df` |
| `--border-2` | `#bacdc9` |
| `--text` | `#17292e` |
| `--text-2` | `#486168` |
| `--text-3` | `#4c6368` |
| `--accent-blue` | `#076b62` |

The light theme also switches the accent and semantic status colors to values intended for light surfaces.

## 2. Theme Selection

The active app theme selection uses:

- `:root` for the default dark theme.
- `[data-theme="light"]` for light-theme overrides.
- `data-theme-preference="system"` to follow the operating-system color scheme; explicit `light` and `dark` preferences override it.

The theme control cycles between System, Light, and Dark. When System is active,
the effective `data-theme` is updated when the operating-system preference
changes. Keep reduced-motion behavior intact when changing theme transitions.

Example:

```css
:root {
  --bg: #0b1115;
  --text: #edf5f5;
}

[data-theme="light"] {
  --bg: #f3f8f7;
  --text: #17292e;
}

.panel {
  background: var(--bg);
  color: var(--text);
}
```

When adding styles, prefer existing CSS variables instead of repeating hardcoded colors.

Before introducing a new token, check whether an equivalent variable already exists.

## 3. Active Inline Theme Variables: `frontend/index.html`

The active app defines its own token names in `frontend/index.html`; its System/Light/Dark selector applies the effective theme to every page component.

### Default theme variables

| Variable | Value | Purpose |
|---|---|---|
| `--bg` | `#0b1115` | Main background |
| `--bg2` | `#111a20` | Secondary background |
| `--bg3` | `#18242c` | Elevated background |
| `--border` | `rgba(207, 226, 232, 0.1)` | Standard border |
| `--border2` | `rgba(207, 226, 232, 0.17)` | Stronger border |
| `--text` | `#edf5f5` | Primary text |
| `--text2` | `#a5b7bc` | Secondary text |
| `--text3` | `#82969c` | Muted text |
| `--accent` | `#73dec4` | Primary teal accent |
| `--accent2` | `#91a7ff` | Secondary periwinkle accent |
| `--green` | `#6bd5a5` | Green status color |
| `--yellow` | `#f1c777` | Yellow status color |
| `--red` | `#ff8585` | Red status color |
| `--orange` | `#f2a66f` | Orange status color |
| `--r` | `12px` | Standard radius |
| `--r2` | `8px` | Smaller radius |
| `--shadow` | `0 8px 32px rgba(0, 0, 0, 0.4)` | Larger shadow |
| `--shadow2` | `0 2px 8px rgba(0, 0, 0, 0.3)` | Smaller shadow |
| `--font-ui` | `'Inter', sans-serif` | UI typography |
| `--font-disp` | `'Manrope', sans-serif` | Display typography |
| `--font-mono` | `'JetBrains Mono', monospace` | Monospaced typography |
| `--transition` | `0.22s cubic-bezier(0.4, 0, 0.2, 1)` | Transition timing |

### Inline light theme

The inline light-theme selector overrides the following variables:

| Variable | Value |
|---|---|
| `--bg` | `#f3f8f7` |
| `--bg2` | `#ffffff` |
| `--bg3` | `#eaf2f1` |
| `--border` | `rgba(27, 55, 62, 0.1)` |
| `--border2` | `rgba(27, 55, 62, 0.17)` |
| `--text` | `#17292e` |
| `--text2` | `#486168` |
| `--text3` | `#4c6368` |
| `--accent` | `#076b62` |
| `--accent2` | `#4b62c4` |
| `--green` | `#16764d` |
| `--yellow` | `#86590c` |
| `--red` | `#a12c3c` |
| `--orange` | `#94511d` |
| `--shadow` | `0 8px 32px rgba(18, 46, 52, 0.1)` |
| `--shadow2` | `0 2px 8px rgba(18, 46, 52, 0.07)` |

The inline light-theme override also sets `--accent2`, `--orange`, focus/selection colors, and contrast-safe foregrounds for accent controls. Radius and typography variables retain their default declarations.

## 4. Responsive Breakpoints

The project uses CSS media queries to adapt layouts to different viewport sizes.

### `frontend/style.css`

The modular stylesheet contains these responsive conditions:

| Media query | Intended scope |
|---|---|
| `(min-width: 1024px) and (pointer: fine)` | Larger screens with a fine pointer |
| `(max-width: 1024px)` | Screens up to 1024px |
| `(max-width: 640px)` | Smaller screens and mobile layouts |
| `(max-width: 480px)` | Narrow mobile layouts |

The desktop pointer query is not simply a width breakpoint: it also checks the pointer capability.

### `frontend/index.html`

The inline styles contain additional responsive conditions:

| Media query | Observed layout adjustments |
|---|---|
| `max-width: 900px` | Workspace changes to a single-column layout |
| `max-width: 820px` | Community cards change to a single-column layout |
| `max-width: 700px` | Bottom grid changes to one column |
| `max-width: 640px` | Diff view becomes one column |
| `max-width: 600px` | Navigation, hero, workspace, panels, community layout, and feature layouts are adjusted for mobile |
| `max-width: 480px` | Summary statistics spacing is reduced |
| `max-width: 400px` | App padding and selected text/tab sizes are reduced |

These breakpoints are defined in the inline styles and should be considered separately from the modular stylesheet's media queries.

## 5. Spacing, Radius, and Transitions

The modular stylesheet explicitly defines these reusable shape and transition tokens:

```css
--radius: 8px;
--radius-lg: 12px;
--transition: 0.18s ease;
```

The inline styles in `frontend/index.html` define their own equivalents:

```css
--r: 12px;
--r2: 8px;
--transition: 0.22s cubic-bezier(0.4, 0, 0.2, 1);
```

Not every spacing value is represented by a global token. Some layouts define their own `gap`, `padding`, and `margin` values in component rules and media queries.

Contributors should inspect the relevant component styles before assuming a spacing token exists.

## 6. Typography

The two styling sources use different font-variable names.

In `frontend/style.css`:

- `--font-mono` provides monospaced typography.
- `--font-serif` provides serif typography.

In `frontend/index.html`:

- `--font-ui` provides interface typography.
- `--font-disp` provides display typography.
- `--font-mono` provides monospaced typography.

Use the variables appropriate to the stylesheet being edited. Do not assume that a variable defined in one source is available in the other.

## 7. Contributor Guidelines

When changing frontend styles:

1. Inspect the existing stylesheet before adding new variables.
2. Reuse existing theme tokens where possible.
3. Keep dark and light theme behavior in mind when changing colors.
4. Change the active app in `frontend/index.html`; update `frontend/style.css` only when intentionally changing the currently unlinked modular stylesheet.
5. Test responsive layouts at the breakpoints relevant to the component.
6. Avoid duplicating media queries or introducing conflicting overrides unnecessarily.
7. Do not rename existing CSS variables without checking their usage.
8. Keep inline theme variables and modular stylesheet variables distinct unless intentionally refactoring them together.

## 8. Important Caveats

- The active inline styles and modular stylesheet are separate sources of styling configuration.
- Similar variable names do not guarantee identical values or behavior.
- The light-theme selectors override only the variables explicitly declared inside them.
- Breakpoints are not necessarily shared between the two styling sources.
- The presence of a media query does not mean every component changes at that width.
- Spacing is not fully centralized into global CSS tokens.
- The active palette uses dark ink/teal and light mist/teal tokens; use the shared variables for foregrounds, focus rings, and interactive controls.

## 9. Keeping This Document Updated

When theme variables or responsive rules are changed:

- Update the corresponding section in this document.
- Verify values against the actual source stylesheet.
- Document new breakpoints and their relevant layout changes.
- Keep the distinction between active `frontend/index.html` styles and unlinked `frontend/style.css` clear.

This helps contributors make consistent frontend changes without accidentally breaking theme behavior or responsive layouts.
