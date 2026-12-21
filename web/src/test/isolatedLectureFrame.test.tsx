import React, { useRef } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, act } from '@testing-library/react';
import {
  IsolatedLectureFrame,
  IsolatedLectureFrameHandle,
} from '@/features/lecture-bridge/IsolatedLectureFrame';
import { BRIDGE_PROTOCOL_VERSION } from '@sst/lecture-bridge';
import { api } from '@/services/apiClient';

vi.mock('@/context/ThemeContext', () => ({
  useTheme: () => ({
    theme: 'dark',
    resolvedTheme: 'dark',
    setTheme: vi.fn(),
    toggleTheme: vi.fn(),
  }),
}));

describe('IsolatedLectureFrame Sandbox & Bridge Security', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('renders iframe with strict sandbox="allow-scripts" and no-referrer policy', async () => {
    vi.spyOn(api, 'post').mockResolvedValue({
      note_id: 'cn-t5-l06',
      version: 1,
      entry_url: 'http://127.0.0.1:8001/c/tok/lectures/cn-t5-l06/versions/1/index.html',
      expires_at: '2026-12-03T22:00:00Z',
      bridge_protocol_version: 1,
      content_checksum: 'abc123',
    });

    render(<IsolatedLectureFrame noteId="cn-t5-l06" title="Shortest Path Routing" />);

    const iframe = await screen.findByTitle('Shortest Path Routing');
    expect(iframe.getAttribute('sandbox')).toBe('allow-scripts');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-same-origin');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-top-navigation');
    expect(iframe.getAttribute('referrerpolicy')).toBe('no-referrer');
  });

  it('ignores untrusted window messages from non-iframe sources', async () => {
    const onOutlineChange = vi.fn();
    vi.spyOn(api, 'post').mockResolvedValue({
      note_id: 'cn-t5-l06',
      version: 1,
      entry_url: 'http://127.0.0.1:8001/c/tok/lectures/cn-t5-l06/versions/1/index.html',
      expires_at: '2026-12-03T22:00:00Z',
      bridge_protocol_version: 1,
      content_checksum: 'abc123',
    });

    render(
      <IsolatedLectureFrame
        noteId="cn-t5-l06"
        title="Shortest Path Routing"
        onOutlineChange={onOutlineChange}
      />
    );
    await screen.findByTitle('Shortest Path Routing');

    window.dispatchEvent(
      new MessageEvent('message', {
        data: {
          type: 'sst:bridge:toc',
          protocolVersion: 1,
          sections: [{ sectionId: 'evil', title: 'Spoofed', level: 2 }],
        },
        source: window,
      })
    );

    expect(onOutlineChange).not.toHaveBeenCalled();
  });

  it('shows graceful error state and retries capability session on failure', async () => {
    const postSpy = vi
      .spyOn(api, 'post')
      .mockRejectedValueOnce(new Error('Session failed'))
      .mockResolvedValueOnce({
        note_id: 'cn-t5-l06',
        version: 1,
        entry_url: 'http://127.0.0.1:8001/c/tok/lectures/cn-t5-l06/versions/1/index.html',
        expires_at: '2026-12-03T22:00:00Z',
        bridge_protocol_version: 1,
        content_checksum: 'abc123',
      });

    render(<IsolatedLectureFrame noteId="cn-t5-l06" title="Shortest Path Routing" />);

    expect(await screen.findByText(/Unable to Load Interactive Lecture/i)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Retry Lecture/i }));

    await waitFor(() => expect(postSpy).toHaveBeenCalledTimes(2));
    expect(await screen.findByTitle('Shortest Path Routing')).toBeTruthy();
  });

  it('queues jumpToAnnotation until highlights_restored completes, scrolls parent on scroll_request, and detects foreground expiry', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.spyOn(api, 'post').mockResolvedValue({
      note_id: 'cn-t5-l06',
      version: 1,
      entry_url: 'http://127.0.0.1:8001/c/tok/lectures/cn-t5-l06/versions/1/index.html',
      expires_at: new Date(Date.now() + 8_000).toISOString(),
      bridge_protocol_version: 1,
      content_checksum: 'abc123',
    });
    const scrollSpy = vi.spyOn(window, 'scrollTo').mockImplementation(() => {});

    let handle: IsolatedLectureFrameHandle | null = null;
    const Host: React.FC = () => {
      const ref = useRef<IsolatedLectureFrameHandle | null>(null);
      return (
        <IsolatedLectureFrame
          ref={(el) => {
            ref.current = el;
            handle = el;
          }}
          noteId="cn-t5-l06"
          title="Jump Queue Frame"
        />
      );
    };

    render(<Host />);
    const iframe = await screen.findByTitle('Jump Queue Frame');

    // Queued BEFORE sst:bridge:ready
    act(() => {
      handle!.restoreHighlights([
        {
          annotationId: 'ann-deep-link',
          sectionId: 'sec-1',
          blockId: 'blk-1',
          selectedText: 'deep link text',
          prefix: '',
          suffix: '',
          startOffset: 0,
          endOffset: 14,
          color: 'yellow',
        },
      ]);
      handle!.jumpToAnnotation('ann-deep-link');
    });

    const sentMsgs: any[] = [];
    let port: MessagePort | null = null;
    const fakeWin = {
      postMessage: (_msg: any, _origin: string, transfer?: Transferable[]) => {
        if (transfer && transfer[0]) {
          port = transfer[0] as MessagePort;
          port.onmessage = (ev) => sentMsgs.push(ev.data);
          port.start();
        }
      },
    } as unknown as Window;
    Object.defineProperty(iframe, 'contentWindow', { value: fakeWin, configurable: true });

    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: 'null',
          source: fakeWin,
          data: { type: 'sst:bridge:ready', protocolVersion: BRIDGE_PROTOCOL_VERSION },
        })
      );
    });

    await waitFor(() =>
      expect(sentMsgs.some((m) => m.type === 'sst:bridge:restore_highlights')).toBe(true)
    );
    // jump_annotation must wait until highlights_restored arrives
    expect(sentMsgs.some((m) => m.type === 'sst:bridge:jump_annotation')).toBe(false);

    await act(async () => {
      port!.postMessage({
        type: 'sst:bridge:highlights_restored',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        anchoredIds: ['ann-deep-link'],
        detachedIds: [],
      });
    });

    await waitFor(() =>
      expect(sentMsgs.some((m) => m.type === 'sst:bridge:jump_annotation')).toBe(true)
    );
    expect(
      sentMsgs.find((m) => m.type === 'sst:bridge:jump_annotation')?.annotationId
    ).toBe('ann-deep-link');

    // scroll_request drives parent window.scrollTo
    await act(async () => {
      port!.postMessage({
        type: 'sst:bridge:scroll_request',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        top: 640,
        behavior: 'smooth',
      });
    });
    expect(scrollSpy).toHaveBeenCalledWith(expect.objectContaining({ top: expect.any(Number), behavior: 'smooth' }));

    // Foreground capability expiration triggers banner without visibilitychange
    await act(async () => {
      vi.advanceTimersByTime(9_000);
    });
    expect(screen.getByRole('button', { name: /Reload Session/i })).toBeTruthy();
  });

  it('supports legacy post-handshake window resize once, requests outline on init, and disables window resize after port resize', async () => {
    vi.spyOn(api, 'post').mockResolvedValue({
      note_id: 'aml-t6-l01',
      version: 1,
      entry_url: 'http://127.0.0.1:8001/c/tok/lectures/aml-t6-l01/versions/1/index.html',
      expires_at: new Date(Date.now() + 60_000).toISOString(),
      bridge_protocol_version: BRIDGE_PROTOCOL_VERSION,
      content_checksum: 'chk-legacy',
    });

    render(<IsolatedLectureFrame noteId="aml-t6-l01" title="Legacy Resize Lecture" />);
    const iframe = await screen.findByTitle('Legacy Resize Lecture');

    const sentMsgs: any[] = [];
    let port: MessagePort | null = null;
    const fakeWin = {
      postMessage: (_msg: any, _origin: string, transfer?: Transferable[]) => {
        if (transfer && transfer[0]) {
          port = transfer[0] as MessagePort;
          port.onmessage = (ev) => sentMsgs.push(ev.data);
          port.start();
        }
      },
    } as unknown as Window;
    const otherWin = { postMessage: vi.fn() } as unknown as Window;
    Object.defineProperty(iframe, 'contentWindow', { value: fakeWin, configurable: true });

    // Pre-handshake window resize must be ignored
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: 'null',
          source: fakeWin,
          data: { type: 'sst:bridge:resize', protocolVersion: BRIDGE_PROTOCOL_VERSION, height: 3200 },
        })
      );
    });
    expect(iframe.style.height).toBe('80vh');

    // Handshake via sst:bridge:ready sends request_outline over MessagePort
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: 'null',
          source: fakeWin,
          data: { type: 'sst:bridge:ready', protocolVersion: BRIDGE_PROTOCOL_VERSION },
        })
      );
    });
    await waitFor(() =>
      expect(sentMsgs.some((m) => m.type === 'sst:bridge:request_outline')).toBe(true)
    );

    // Wrong origin or wrong source post-handshake resize must be ignored
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: 'https://evil.example',
          source: fakeWin,
          data: { type: 'sst:bridge:resize', protocolVersion: BRIDGE_PROTOCOL_VERSION, height: 3300 },
        })
      );
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: 'null',
          source: otherWin,
          data: { type: 'sst:bridge:resize', protocolVersion: BRIDGE_PROTOCOL_VERSION, height: 3400 },
        })
      );
    });
    expect(iframe.style.height).toBe('80vh');

    // Valid post-handshake window resize updates height before first MessagePort resize
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: 'null',
          source: fakeWin,
          data: { type: 'sst:bridge:resize', protocolVersion: BRIDGE_PROTOCOL_VERSION, height: 4321 },
        })
      );
    });
    expect(iframe.style.height).toBe('4321px');

    // Once a resize arrives over MessagePort, it takes over and disables window-level fallback
    await act(async () => {
      port!.postMessage({
        type: 'sst:bridge:resize',
        protocolVersion: BRIDGE_PROTOCOL_VERSION,
        height: 5555,
      });
    });
    await waitFor(() => expect(iframe.style.height).toBe('5555px'));

    await act(async () => {
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: 'null',
          source: fakeWin,
          data: { type: 'sst:bridge:resize', protocolVersion: BRIDGE_PROTOCOL_VERSION, height: 9999 },
        })
      );
    });
    expect(iframe.style.height).toBe('5555px');
  });
});
