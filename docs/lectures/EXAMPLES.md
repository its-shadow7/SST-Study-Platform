# Lecture Authoring Examples

## Example 1: Basic Lecture (`content/templates/basic/`)

Use `basic` for conceptual reading with crisp typography, tables, equations, and static SVG diagrams:

```bash
npm run lecture:new -- --id cn-t5-l90 --template basic --title "DNS Resolution" --subject CN --term "Term 5"
```

## Example 2: Interactive Lecture (`content/templates/interactive/`)

Use `interactive` when students benefit from manipulating parameters and observing live state transitions:

```bash
npm run lecture:new -- --id cn-t5-l91 --template interactive --title "Transmission Delay Lab" --subject CN --term "Term 5"
```

Key pattern in `src/main.ts`:
- Read DOM inputs (`input` / `click` listeners).
- Update SVG attributes or DOM readouts directly.
- Emit `bridge.emitInteraction(componentId, eventName, detail)`.
- Remove listeners and call `bridge.destroy()` on `beforeunload`.
