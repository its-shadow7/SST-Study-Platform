import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { SelectionToolbar } from '@/features/annotations/SelectionToolbar';
import { HighlightsPanel } from '@/features/annotations/HighlightsPanel';
import { AnnotationItem } from '@/features/annotations/annotationsService';
import { IsolatedLectureFrame } from '@/features/lecture-bridge/IsolatedLectureFrame';
import { BRIDGE_PROTOCOL_VERSION } from '@sst/lecture-bridge';
import { api } from '@/services/apiClient';

vi.mock('@/context/ThemeContext', () => ({
  useTheme: () => ({ resolvedTheme: 'light' }),
}));

const sampleAnn: AnnotationItem = {
  id: 'ann-1',
  user_id: 'user-1',
  lecture_id: 'cn-t5-l06',
  source_type: 'html_package',
  section_id: 'sec-1',
  block_id: 'blk-1',
  selected_text: 'greedy invariant',
  prefix: 'operates on a ',
  suffix: ': whenever',
  start_offset: 10,
  end_offset: 26,
  content_version: 1,
  color: 'yellow',
  note: 'Important exam point',
  tags: ['dijkstra'],
  collection_id: null,
  status: 'anchored',
  created_at: '2026-12-03T00:00:00Z',
  updated_at: '2026-12-03T00:00:00Z',
};

describe('Annotations UI (SelectionToolbar & HighlightsPanel)', () => {
  it('renders 4 highlight colors + Add note with zero AI buttons in create mode', () => {
    const onCreate = vi.fn();
    const { container } = render(
      <SelectionToolbar
        mode="create"
        selectedText="Bellman-Ford algorithm"
        onCreate={onCreate}
        onClose={vi.fn()}
      />
    );

    expect(screen.getByRole('button', { name: /Highlight Yellow/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Highlight Blue/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Highlight Green/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Highlight Pink/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Add note/i })).toBeTruthy();
    expect(container.textContent).not.toMatch(/Ask AI|AI/i);

    fireEvent.click(screen.getByRole('button', { name: /Highlight Blue/i }));
    expect(onCreate).toHaveBeenCalledWith('blue', '');
  });

  it('supports editing color/note/tags and deleting in edit mode', () => {
    const onUpdate = vi.fn();
    const onDelete = vi.fn();
    render(
      <SelectionToolbar
        mode="edit"
        selectedText={sampleAnn.selected_text}
        initialAnnotation={sampleAnn}
        onCreate={vi.fn()}
        onUpdate={onUpdate}
        onDelete={onDelete}
        onClose={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Highlight Green/i }));
    fireEvent.change(screen.getByPlaceholderText(/Write a personal annotation note/i), {
      target: { value: 'Updated note' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save Changes/i }));
    expect(onUpdate).toHaveBeenCalledWith('ann-1', {
      color: 'green',
      note: 'Updated note',
      tags: ['dijkstra'],
    });

    fireEvent.click(screen.getByRole('button', { name: /Delete annotation/i }));
    expect(onDelete).toHaveBeenCalledWith('ann-1');
  });

  it('renders anchored and detached annotations in HighlightsPanel', () => {
    const onJump = vi.fn();
    const onEdit = vi.fn();
    const onDelete = vi.fn();
    const detached: AnnotationItem = { ...sampleAnn, id: 'ann-2', status: 'detached' };

    render(
      <HighlightsPanel
        annotations={[sampleAnn, detached]}
        onJump={onJump}
        onEdit={onEdit}
        onDelete={onDelete}
      />
    );

    expect(screen.getByText('Detached')).toBeTruthy();
    fireEvent.click(screen.getAllByText(/greedy invariant/i)[0]);
    expect(onJump).toHaveBeenCalledWith(sampleAnn);
  });

  it('supports tags + collection in create mode, Ctrl+Enter save, Escape close, and focus lock', () => {
    const onCreate = vi.fn();
    const onClose = vi.fn();
    const onInteract = vi.fn();

    render(
      <SelectionToolbar
        mode="create"
        selectedText="Bellman-Ford relaxation"
        collections={[
          { id: 'col-1', user_id: 'u1', name: 'Midterm Review', description: '', created_at: '2026-12-04T00:00:00Z' },
        ]}
        onInteract={onInteract}
        onCreate={onCreate}
        onClose={onClose}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Add note/i }));
    expect(onInteract).toHaveBeenCalled();

    const noteArea = screen.getByPlaceholderText(/Write a personal annotation note/i);
    fireEvent.focus(noteArea);
    fireEvent.change(noteArea, { target: { value: 'Check V-1 passes' } });
    fireEvent.change(screen.getByPlaceholderText(/Tags/i), { target: { value: 'exam, bf' } });
    fireEvent.change(screen.getByLabelText(/Annotation collection/i), { target: { value: 'col-1' } });

    fireEvent.keyDown(window, { key: 'Enter', ctrlKey: true });
    expect(onCreate).toHaveBeenCalledWith('yellow', 'Check V-1 passes', {
      tags: ['exam', 'bf'],
      collection_id: 'col-1',
    });

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });

  it('invokes updated onHighlightHover callback over MessagePort after re-render', async () => {
    const postSpy = vi.spyOn(api, 'post').mockResolvedValue({
      note_id: 'cn-t5-l06',
      version: 1,
      entry_url: 'https://content.test/c/tok/lectures/cn-t5-l06/versions/1/index.html',
      expires_at: '2026-12-06T00:00:00Z',
      bridge_protocol_version: 1,
      content_checksum: 'abc',
    });

    const initialHover = vi.fn();
    const updatedHover = vi.fn();
    const { container, rerender } = render(
      <IsolatedLectureFrame
        noteId="cn-t5-l06"
        title="Test Lecture"
        onHighlightHover={initialHover}
      />
    );

    const iframe = await waitFor(() => {
      const el = container.querySelector('iframe');
      expect(el).toBeTruthy();
      return el!;
    });

    let capturedPort: MessagePort | null = null;
    const fakeWin = {
      postMessage: vi.fn((_msg: unknown, _origin: string, transfer?: Transferable[]) => {
        capturedPort = (transfer?.[0] as MessagePort) || null;
      }),
    } as unknown as Window;

    Object.defineProperty(iframe, 'contentWindow', {
      value: fakeWin,
      configurable: true,
    });

    window.dispatchEvent(
      new MessageEvent('message', {
        origin: 'null',
        source: fakeWin,
        data: {
          type: 'sst:bridge:ready',
          protocolVersion: BRIDGE_PROTOCOL_VERSION,
        },
      })
    );

    expect(capturedPort).toBeTruthy();

    // Re-render with a new callback (simulating annotations finishing load after iframe ready)
    rerender(
      <IsolatedLectureFrame
        noteId="cn-t5-l06"
        title="Test Lecture"
        onHighlightHover={updatedHover}
      />
    );

    capturedPort!.postMessage({
      type: 'sst:bridge:highlight_hover',
      protocolVersion: BRIDGE_PROTOCOL_VERSION,
      annotationId: 'ann-1',
      rect: { top: 20, left: 30, width: 100, height: 18 },
    });

    await waitFor(() => {
      expect(updatedHover).toHaveBeenCalledWith('ann-1', {
        top: 20,
        left: 30,
        width: 100,
        height: 18,
      });
    });
    expect(initialHover).not.toHaveBeenCalled();

    postSpy.mockRestore();
  });
});
