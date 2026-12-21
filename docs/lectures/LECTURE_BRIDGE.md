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
2. The parent (`IsolatedLectureFrame`) enforces a 15-second ready timeout and verifies `event.source === iframe.contentWindow` and `event.origin === 'null'`, creates a `MessageChannel`, and transfers `port2` via `sst:bridge:init` (including initial `theme` and `settings`). Only one `sst:bridge:ready` handshake is accepted per content session, and post-handshake `window.message` payloads are ignored.
3. All subsequent messages travel exclusively over the private `MessageChannel` port and are validated for `protocolVersion === 1`, allowed `type`, and payload size (`<= 32 KB`). Large highlight restoration payloads are chunked by the parent into `<= 24 KB` batches (`append: false` for batch 0, `append: true` for subsequent batches) and aggregated before reporting `onHighlightsRestored`.
4. `<mark class="sst-highlight">` anchors are keyboard-accessible (`tabIndex="0"`, `role="button"`, `aria-label`, `Enter`/`Space` activation), and `navigate_section` / `jump_annotation` respect `settings.reducedMotion`, `data-reduced-motion="true"`, and `prefers-reduced-motion: reduce`.
5. The bridge is strictly for UI coordination—it never carries cookies, JWTs, or backend mutation authority.

## Supported Message Types

- **Lecture -> Parent:** `sst:bridge:ready`, `sst:bridge:toc`, `sst:bridge:selection`, `sst:bridge:highlight_click`, `sst:bridge:highlight_hover`, `sst:bridge:highlight_hover_end`, `sst:bridge:reading_position`, `sst:bridge:scroll_request`, `sst:bridge:interaction`, `sst:bridge:highlights_restored`, `sst:bridge:error`, `sst:bridge:resize`.
- **Parent -> Lecture:** `sst:bridge:init` (`theme`, optional `settings`), `sst:bridge:restore_highlights` (`highlights`, optional `append`), `sst:bridge:navigate_section`, `sst:bridge:jump_annotation`, `sst:bridge:request_outline`, `sst:bridge:set_theme`, `sst:bridge:set_reader_settings` (`fontScale`, `reducedMotion`).
