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
      upvoted_by: c.upvoted_by || [],
      downvoted_by: c.downvoted_by || [],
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
  userId: string,
  action: 'upvote' | 'downvote'
): Comment {
  const upSet = new Set(comment.upvoted_by || []);
  const downSet = new Set(comment.downvoted_by || []);
  const wasUp = upSet.has(userId);
  const wasDown = downSet.has(userId);
  let delta = 0;

  if (action === 'upvote') {
    if (wasUp) {
      upSet.delete(userId);
      delta = -1;
    } else {
      if (wasDown) {
        downSet.delete(userId);
        delta = 2;
      } else {
        delta = 1;
      }
      upSet.add(userId);
    }
  } else {
    if (wasDown) {
      downSet.delete(userId);
      delta = 1;
    } else {
      if (wasUp) {
        upSet.delete(userId);
        delta = -2;
      } else {
        delta = -1;
      }
      downSet.add(userId);
    }
  }

  return {
    ...comment,
    score: (comment.score || 0) + delta,
    upvoted_by: Array.from(upSet),
    downvoted_by: Array.from(downSet),
  };
}

export function reconcileVoteResponse(
  comment: Comment,
  userId: string,
  res: VoteResponse
): Comment {
  const upSet = new Set(comment.upvoted_by || []);
  const downSet = new Set(comment.downvoted_by || []);

  if (res.user_vote === 'upvote') {
    upSet.add(userId);
    downSet.delete(userId);
  } else if (res.user_vote === 'downvote') {
    downSet.add(userId);
    upSet.delete(userId);
  } else {
    upSet.delete(userId);
    downSet.delete(userId);
  }

  return {
    ...comment,
    score: res.score,
    upvoted_by: Array.from(upSet),
    downvoted_by: Array.from(downSet),
  };
}
