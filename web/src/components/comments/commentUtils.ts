import { formatDistanceToNow } from 'date-fns';
import { Comment, ThreadedComment, VoteResponse } from '@/types/comment';

export function buildCommentTree(
  comments: Comment[],
  sortMode: 'newest' | 'top'
): ThreadedComment[] {
  const map = new Map<string, ThreadedComment>();
  const roots: ThreadedComment[] = [];

  comments.forEach((c, idx) => {
    map.set(c.id, {
      ...c,
      initialRank: c.initialRank ?? idx,
      score: c.score ?? 0,
      user_vote: c.user_vote ?? null,
      replies: [],
    });
  });

  comments.forEach((c) => {
    const item = map.get(c.id)!;
    if (c.parent_id && map.has(c.parent_id)) {
      map.get(c.parent_id)!.replies.push(item);
    } else {
      roots.push(item);
    }
  });

  const sortReplies = (node: ThreadedComment) => {
    if (sortMode === 'top') {
      node.replies.sort((a, b) => {
        const rankA = a.initialRank ?? 999999;
        const rankB = b.initialRank ?? 999999;
        return rankA - rankB || b.created_at.localeCompare(a.created_at);
      });
    } else {
      node.replies.sort((a, b) => a.created_at.localeCompare(b.created_at));
    }
    node.replies.forEach(sortReplies);
  };

  if (sortMode === 'top') {
    roots.sort((a, b) => {
      const rankA = a.initialRank ?? 999999;
      const rankB = b.initialRank ?? 999999;
      return rankA - rankB || b.created_at.localeCompare(a.created_at);
    });
  }

  roots.forEach(sortReplies);
  return roots;
}

export function getRelativeTime(isoString: string): string {
  try {
    const date = new Date(isoString);
    if (isNaN(date.getTime())) return 'Just now';
    return formatDistanceToNow(date, { addSuffix: true });
  } catch {
    return 'Just now';
  }
}

export function applyOptimisticVote(
  comment: Comment,
  action: 'upvote' | 'downvote'
): Comment {
  const prevVote = comment.user_vote ?? null;
  let nextVote: 'upvote' | 'downvote' | null = action;
  let delta = 0;

  if (action === 'upvote') {
    if (prevVote === 'upvote') {
      nextVote = null;
      delta = -1;
    } else if (prevVote === 'downvote') {
      delta = 2;
    } else {
      delta = 1;
    }
  } else {
    if (prevVote === 'downvote') {
      nextVote = null;
      delta = 1;
    } else if (prevVote === 'upvote') {
      delta = -2;
    } else {
      delta = -1;
    }
  }

  return {
    ...comment,
    score: (comment.score || 0) + delta,
    user_vote: nextVote,
  };
}

export function reconcileVoteResponse(
  comment: Comment,
  res: VoteResponse
): Comment {
  return {
    ...comment,
    score: res.score,
    user_vote: res.user_vote ?? null,
  };
}
