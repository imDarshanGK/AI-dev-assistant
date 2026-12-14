# Frontend Style Tokens and Responsive Breakpoints

This document describes the theme variables, typography, visual tokens, and responsive breakpoints used by the frontend.

The frontend currently has two styling sources that contributors should be aware of:

- `frontend/style.css` — the main application stylesheet.
- `frontend/index.html` — contains its own inline styles, theme variables, and responsive media queries.

These sources use related styling concepts, but their variable names and values are not identical. Do not assume that changing a variable in one file automatically changes the other.

## 1. Main Stylesheet: `frontend/style.css`

The main stylesheet defines the application's shared visual tokens in `:root`.

### Dark theme (default)

The default theme uses the following variables:

| Variable | Value | Purpose |
|---|---|---|
| `--bg` | `#09090b` | Main background |
| `--bg-2` | `#111113` | Secondary background |
| `--bg-3` | `#18181b` | Elevated background |
| `--bg-4` | `#27272a` | Additional background level |
| `--border` | `#27272a` | Standard border |
| `--border-2` | `#3f3f46` | Stronger border |
| `--text` | `#fafafa` | Primary text |
| `--text-2` | `#a1a1aa` | Secondary text |
| `--text-3` | `#71717a` | Muted text |
| `--accent-blue` | `#3b82f6` | Blue accent |
| `--accent-red` | `#ef4444` | Red accent |
| `--accent-green` | `#22c55e` | Green accent |
| `--accent-purple` | `#a855f7` | Purple accent |
| `--accent-yellow` | `#eab308` | Yellow accent |
| `--radius` | `8px` | Standard corner radius |
| `--radius-lg` | `12px` | Larger corner radius |
| `--font-mono` | `'Geist Mono', 'Fira Code', monospace` | Monospaced typography |
| `--font-serif` | `'Instrument Serif', Georgia, serif` | Serif typography |
| `--transition` | `0.18s ease` | Standard transition timing |

### Light theme

The light theme overrides the background, border, and text variables through the `[data-theme="light"]` selector.

| Variable | Value |
|---|---|
| `--bg` | `#fafafa` |
| `--bg-2` | `#f4f4f5` |
| `--bg-3` | `#e4e4e7` |
| `--bg-4` | `#d4d4d8` |
| `--border` | `#e4e4e7` |
| `--border-2` | `#d4d4d8` |
| `--text` | `#09090b` |
| `--text-2` | `#52525b` |
| `--text-3` | `#a1a1aa` |

The accent, typography, radius, and transition variables are not redefined in this light-theme override, so their default values remain in effect.

## 2. Theme Selection

The main stylesheet uses:

- `:root` for the default dark theme.
- `[data-theme="light"]` for light-theme overrides.

Example:

```css
:root {
  --bg: #09090b;
  --text: #fafafa;
}

[data-theme="light"] {
  --bg: #fafafa;
  --text: #09090b;
}

.panel {
  background: var(--bg);
  color: var(--text);
}
```

When adding styles, prefer existing CSS variables instead of repeating hardcoded colors.

Before introducing a new token, check whether an equivalent variable already exists.

## 3. Inline Theme Variables: `frontend/index.html`

The inline styles in `frontend/index.html` define a separate set of theme variables.

They should not be confused with the variables in `frontend/style.css`.

### Default theme variables

| Variable | Value | Purpose |
|---|---|---|
| `--bg` | `#0a0c10` | Main background |
| `--bg2` | `#0f1117` | Secondary background |
| `--bg3` | `#161b24` | Elevated background |
| `--border` | `rgba(255, 255, 255, 0.07)` | Standard border |
| `--border2` | `rgba(255, 255, 255, 0.12)` | Stronger border |
| `--text` | `#e8eaf0` | Primary text |
| `--text2` | `#8892a4` | Secondary text |
| `--text3` | `#94a3b8` | Muted text |
| `--accent` | `#5b9cf6` | Primary accent |
| `--accent2` | `#7c3aed` | Secondary accent |
| `--green` | `#22d47b` | Green status color |
| `--yellow` | `#f5c842` | Yellow status color |
| `--red` | `#f25757` | Red status color |
| `--orange` | `#f5923e` | Orange status color |
| `--r` | `12px` | Standard radius |
| `--r2` | `8px` | Smaller radius |
| `--shadow` | `0 8px 32px rgba(0, 0, 0, 0.4)` | Larger shadow |
| `--shadow2` | `0 2px 8px rgba(0, 0, 0, 0.3)` | Smaller shadow |
| `--font-ui` | `'Inter', sans-serif` | UI typography |
| `--font-disp` | `'Syne', sans-serif` | Display typography |
| `--font-mono` | `'JetBrains Mono', monospace` | Monospaced typography |
| `--transition` | `0.22s cubic-bezier(0.4, 0, 0.2, 1)` | Transition timing |

### Inline light theme

The inline light-theme selector overrides the following variables:

| Variable | Value |
|---|---|
| `--bg` | `#f4f6fb` |
| `--bg2` | `#ffffff` |
| `--bg3` | `#eef1f7` |
| `--border` | `rgba(0, 0, 0, 0.07)` |
| `--border2` | `rgba(0, 0, 0, 0.13)` |
| `--text` | `#111827` |
| `--text2` | `#4b5563` |
| `--text3` | `#5f6b7a` |
| `--accent` | `#1d4ed8` |
| `--green` | `#166534` |
| `--yellow` | `#92400e` |
| `--red` | `#991b1b` |
| `--shadow` | `0 8px 32px rgba(0, 0, 0, 0.12)` |
| `--shadow2` | `0 2px 8px rgba(0, 0, 0, 0.08)` |

The inline light-theme override does not redefine every default variable. For example, `--accent2`, `--orange`, the radius variables, and typography variables retain their default declarations unless overridden elsewhere.

## 4. Responsive Breakpoints

The project uses CSS media queries to adapt layouts to different viewport sizes.

### `frontend/style.css`

The main stylesheet contains these responsive conditions:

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
| `max-width: 700px` | Bottom grid changes to one column |
| `max-width: 640px` | Diff view becomes one column |
| `max-width: 600px` | Navigation, hero, workspace, panels, and feature layouts are adjusted for mobile |
| `max-width: 480px` | Summary statistics spacing is reduced |
| `max-width: 400px` | App padding and selected text/tab sizes are reduced |

These breakpoints are defined in the inline styles and should be considered separately from the main stylesheet's media queries.

## 5. Spacing, Radius, and Transitions

The main stylesheet explicitly defines these reusable shape and transition tokens:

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
4. Check both `frontend/style.css` and `frontend/index.html` when a change affects shared visual behavior.
5. Test responsive layouts at the breakpoints relevant to the component.
6. Avoid duplicating media queries or introducing conflicting overrides unnecessarily.
7. Do not rename existing CSS variables without checking their usage.
8. Keep inline theme variables and main stylesheet variables distinct unless intentionally refactoring them together.

## 8. Important Caveats

- The main stylesheet and inline styles are separate sources of styling configuration.
- Similar variable names do not guarantee identical values or behavior.
- The light-theme selectors override only the variables explicitly declared inside them.
- Breakpoints are not necessarily shared between the two styling sources.
- The presence of a media query does not mean every component changes at that width.
- Spacing is not fully centralized into global CSS tokens.
- This document describes the existing styling configuration; it does not introduce new CSS behavior or change the appearance of the application.

## 9. Keeping This Document Updated

When theme variables or responsive rules are changed:

- Update the corresponding section in this document.
- Verify values against the actual source stylesheet.
- Document new breakpoints and their relevant layout changes.
- Keep the distinction between `frontend/style.css` and `frontend/index.html` clear.

This helps contributors make consistent frontend changes without accidentally breaking theme behavior or responsive layouts.
