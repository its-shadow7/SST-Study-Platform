import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { SearchModal } from '../components/SearchModal';
import { ProfileSetupModal } from '../components/ProfileSetupModal';
import { NotificationsDropdown } from '../components/NotificationsDropdown';
import { CommentThread } from '../components/comments/CommentThread';
import type { NoteIndexItem, User } from '../types/note';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: {
      user_id: 'u1',
      email: 'alex@sst.scaler.com',
      display_name: 'Alex',
      status: 'active',
      role: 'student',
      username: 'alex',
      active_term: 1,
      needs_profile_setup: true,
    } as User,
    updateProfile: vi.fn(),
  }),
}));

vi.mock('../services/notificationsService', () => ({
  fetchNotifications: vi.fn().mockResolvedValue({
    notifications: [
      {
        id: 'n1',
        type: 'reply',
        title: 'New Reply',
        message: 'Someone replied to your comment',
        link: '/read/dsa-1',
        read: false,
        created_at: new Date().toISOString(),
      },
    ],
    unread_count: 1,
  }),
  markNotificationRead: vi.fn().mockResolvedValue(undefined),
  markAllNotificationsRead: vi.fn().mockResolvedValue(undefined),
}));

vi.mock('react-router-dom', () => ({
  useNavigate: () => vi.fn(),
}));

describe('Phase 5 Accessibility Semantics', () => {
  it('SearchModal exposes modal dialog role and labelled input/close button', () => {
    const sampleNotes: NoteIndexItem[] = [
      {
        note_id: 'dsa-1',
        term: 'Term 1',
        term_number: 1,
        subject_code: 'DSA',
        topic_title: 'DSA Foundations',
        tags: ['dsa'],
        summary: 'Foundations of data structures',
        learning_objectives: ['Arrays'],
        last_updated: new Date().toISOString(),
        approval_status: 'approved',
      },
    ];
    render(
      <SearchModal
        isOpen={true}
        onClose={vi.fn()}
        notes={sampleNotes}
      />
    );

    const dialog = screen.getByRole('dialog', { name: /search study notes/i });
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect(
      screen.getByRole('textbox', { name: /search study notes, subjects, or tags/i })
    ).toBeTruthy();
    expect(screen.getByRole('button', { name: /close search/i })).toBeTruthy();
  });

  it('ProfileSetupModal associates all form labels with inputs inside an aria-modal dialog', () => {
    render(<ProfileSetupModal isOpen={true} />);

    const dialog = screen.getByRole('dialog');
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect(screen.getByLabelText(/full name \/ display name/i)).toBeTruthy();
    expect(screen.getByLabelText(/public handle \/ username/i)).toBeTruthy();
    expect(screen.getByLabelText(/default starting term/i)).toBeTruthy();
    expect(screen.getByLabelText(/bio \/ role description/i)).toBeTruthy();
    expect(screen.getByLabelText(/avatar image url/i)).toBeTruthy();
  });

  it('NotificationsDropdown exposes aria-expanded and keyboard-activatable items', async () => {
    render(<NotificationsDropdown />);
    const trigger = screen.getByRole('button', { name: /view notifications/i });
    expect(trigger.getAttribute('aria-expanded')).toBe('false');

    fireEvent.click(trigger);
    expect(trigger.getAttribute('aria-expanded')).toBe('true');
    expect(await screen.findByRole('region', { name: /notifications/i })).toBeTruthy();

    const item = await screen.findByRole('button', { name: /new reply/i });
    expect(item.getAttribute('tabindex')).toBe('0');
  });

  it('CommentThread author header is keyboard-activatable when onViewProfile is provided', () => {
    const onViewProfile = vi.fn();
    const nowIso = new Date().toISOString();
    render(
      <CommentThread
        comment={{
          id: 'c1',
          note_id: 'dsa-1',
          user_id: 'u2',
          username: 'priya',
          content: 'Helpful explanation!',
          score: 1,
          replies: [],
          created_at: nowIso,
          updated_at: nowIso,
        }}
        currentUserId="u1"
        onReply={vi.fn()}
        onDelete={vi.fn()}
        onVote={vi.fn()}
        onReport={vi.fn()}
        onViewProfile={onViewProfile}
        getRelativeTime={(ts) => ts}
      />
    );

    const profileBtn = screen.getByRole('button', { name: /view profile of @priya/i });
    expect(profileBtn.tagName).toBe('BUTTON');
    fireEvent.click(profileBtn);
    expect(onViewProfile).toHaveBeenCalledWith('priya');
  });
});
