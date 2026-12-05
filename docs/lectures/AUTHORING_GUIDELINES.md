# Lecture Authoring Guidelines

## 1. Semantic HTML & Heading Hierarchy

- Use one `<h1>` in the lecture header and sequential `<h2>` / `<h3>` headings inside `<section data-sst-section-id="...">`.
- Never skip heading levels for styling; use CSS classes instead.

## 2. Accessibility & Keyboard Interaction

- Every interactive control (`<button>`, `<input type="range">`, `<select>`) must be keyboard-focusable and have a visible `:focus-visible` ring and `<label>` or `aria-label`.
- Meaningful images and diagrams must provide descriptive `alt` text (or `aria-hidden="true"` when purely decorative).
- Respect `@media (prefers-reduced-motion: reduce)` by disabling non-essential transitions and animations.
- Maintain WCAG AA contrast (`>= 4.5:1` for body text) in both light and dark themes.

## 3. CSS & JavaScript Organization

- Put styles in `src/styles.css` using CSS custom properties for light (`html.light` / `:root`) and dark (`html.dark, html[data-theme="dark"]`).
- Put interactive logic in `src/main.ts` (and modular files under `src/`). Always clean up `addEventListener` / `IntersectionObserver` / timers on `beforeunload` or teardown.
- Do **not** pull in React or heavy frameworks unless the lecture genuinely requires complex stateful UI. Standard DOM + TypeScript + SVG/Canvas is faster and easier to maintain.

## 4. Assets & Dependencies

- Store images, SVGs, and data files under `public/assets/` and reference them with relative paths (`./assets/diagram.svg`).
- Do **not** reference unversioned external CDNs (`https://cdn...`, Google Fonts, etc.). The validator rejects external `http://` / `https://` URLs.
- Only add interactivity where it clarifies a concept—never add decorative controls without educational value.
