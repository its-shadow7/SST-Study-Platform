import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { IsolatedLectureFrame } from '@/features/lecture-bridge/IsolatedLectureFrame';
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
});
