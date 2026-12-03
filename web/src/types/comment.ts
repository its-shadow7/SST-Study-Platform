export type UserRole = 'student' | 'moderator' | 'admin';

export interface Comment {
  id: string;
  note_id: string;
  user_id: string;
  content: string;
  parent_id?: string | null;
  score: number;
  user_vote?: 'upvote' | 'downvote' | null;
  status?: 'published' | 'quarantined' | 'reported' | 'deleted';
  reply_count?: number;
  has_more_replies?: boolean;
  created_at: string;
  updated_at: string;
  username?: string | null;
  avatar_url?: string | null;
  author_role?: UserRole | null;
  initialRank?: number;
}

export interface ModerationComment extends Comment {
  upvoted_by?: string[];
  downvoted_by?: string[];
  moderation_reasons?: string[];
  reported_by?: string[];
  report_history?: Array<Record<string, any>>;
}

export interface ThreadedComment extends Comment {
  replies: ThreadedComment[];
}

export interface CommentListResponse {
  comments: Comment[];
  total: number;
  next_cursor?: string | null;
  has_more?: boolean;
}

export interface VoteResponse {
  id: string;
  score: number;
  user_vote?: 'upvote' | 'downvote' | null;
}
