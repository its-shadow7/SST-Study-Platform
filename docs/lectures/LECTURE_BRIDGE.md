# SST Lecture Bridge (`@sst/lecture-bridge`, Protocol v1)

Lectures run inside a sandboxed `<iframe sandbox="allow-scripts">` on a separate origin. They communicate with the parent SST Reader solely through `@sst/lecture-bridge`.

## Setup in `src/main.ts`

```ts
import { initLectureBridge } from '@sst/lecture-bridge';

const bridge = initLectureBridge();

// Optional: report meaningful interactive events
bridge.emitInteraction('dijkstra-lab', 'step', { stepIndex: 3 });

window.addEventListener('beforeunload', () => {
  bridge.destroy();
});
```

## Handshake & Security

1. The lecture posts `{ type: 'sst:bridge:ready', protocolVersion: 1 }` to `window.parent`.
2. The parent verifies `event.source === iframe.contentWindow`, creates a `MessageChannel`, and transfers `port2` via `sst:bridge:init`.
3. All subsequent messages travel exclusively over the private `MessageChannel` port and are validated for `protocolVersion === 1`, allowed `type`, and payload size (`<= 32 KB`).
4. The bridge is strictly for UI coordination—it never carries cookies, JWTs, or backend mutation authority.

## Supported Message Types

- **Lecture -> Parent:** `sst:bridge:ready`, `sst:bridge:toc`, `sst:bridge:selection`, `sst:bridge:highlight_click`, `sst:bridge:reading_position`, `sst:bridge:interaction`, `sst:bridge:highlights_restored`, `sst:bridge:error`.
- **Parent -> Lecture:** `sst:bridge:init`, `sst:bridge:restore_highlights`, `sst:bridge:navigate_section`, `sst:bridge:jump_annotation`, `sst:bridge:request_outline`, `sst:bridge:set_theme`, `sst:bridge:set_reader_settings`.
