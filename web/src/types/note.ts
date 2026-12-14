export interface NoteSection {
  section_id: string;
  heading: string;
  body: string;
  citations: string[];
}

export interface QuizOption {
  id: string;
  text: string;
  is_correct?: boolean;
}

export interface QuizQuestion {
  id: string;
  type: 'single_choice' | 'multiple_choice';
  question: string;
  options: QuizOption[];
  correctOptionIds?: string[];
  explanation?: string;
  difficulty: 'easy' | 'medium' | 'hard';
  subtopic?: string | null;
}

export interface Quiz {
  title: string;
  description: string;
  estimated_minutes: number;
  quiz_id?: string | null;
  time_limit?: number | string | null;
  questions: QuizQuestion[];
}

export interface HtmlPackageVersion {
  version: number;
  checksum: string;
  storage_prefix: string;
  entry_file: string;
  bridge_protocol_version: number;
  status: 'published' | 'archived' | string;
  created_at: string;
  created_by?: string;
}

export interface HtmlPackageMetadata {
  current_version: number;
  storage_prefix: string;
  entry_file: string;
  content_checksum: string;
  bridge_protocol_version: number;
  published_at?: string | null;
  published_by?: string | null;
  versions: HtmlPackageVersion[];
}

export interface Note {
  schema_version: number;
  note_id: string;
  term: string;
  term_number?: number;
  subject_code: string;
  topic_title: string;
  tags: string[];
  learning_objectives: string[];
  prerequisites?: string[];
  summary: string;
  key_takeaways: string[];
  sections: NoteSection[];
  last_updated: string;
  approval_status: 'draft' | 'approved' | string;
  content_format?: 'legacy_json' | 'html_package';
  html_package?: HtmlPackageMetadata | null;
  quiz?: Quiz | null;
}

export interface NoteIndexItem {
  schema_version?: number;
  note_id: string;
  term: string;
  term_number?: number;
  subject_code: string;
  topic_title: string;
  tags: string[];
  summary: string;
  learning_objectives: string[];
  prerequisites?: string[];
  key_takeaways?: string[];
  last_updated: string;
  approval_status?: 'draft' | 'approved' | string;
  content_format?: 'legacy_json' | 'html_package';
  html_package?: HtmlPackageMetadata | null;
}

export interface User {
  user_id: string;
  email: string;
  display_name: string;
  status: string;
  username: string;
  active_term: number;
  avatar_url?: string | null;
  bio?: string | null;
  csrf_token?: string;
  role?: 'student' | 'moderator' | 'admin';
  batch_year?: number;
  year_of_study?: number;
  max_allowed_term?: number;
  is_special?: boolean;
  needs_profile_setup?: boolean;
}

export interface Bookmark {
  note_id: string;
  created_at: string;
}

export interface BookmarkListResponse {
  bookmarks: Bookmark[];
}

export interface NotificationItem {
  id: string;
  user_id: string;
  type: 'reply' | 'report_resolved' | 'comment_status' | 'system';
  title: string;
  message: string;
  link?: string | null;
  read: boolean;
  created_at: string;
}

export interface NotificationListResponse {
  notifications: NotificationItem[];
  unread_count: number;
}

export interface ModerationAuditLogItem {
  id: string;
  action: 'approved' | 'deleted' | 'auto_quarantined' | 'quarantined' | 'created_note' | 'updated_note' | 'deleted_note' | 'lecture_version_publish' | 'lecture_version_rollback';
  comment_id: string;
  note_id?: string | null;
  comment_content?: string | null;
  moderator_id: string;
  moderator_name: string;
  moderator_role: string;
  reason?: string | null;
  created_at: string;
}

export interface ModerationAuditLogResponse {
  logs: ModerationAuditLogItem[];
  total: number;
  next_cursor?: string | null;
  has_more?: boolean;
}

export interface PublicUserProfile {
  user_id: string;
  username: string;
  display_name: string;
  avatar_url?: string | null;
  bio?: string | null;
  role: 'student' | 'moderator' | 'admin';
  active_term: number;
  batch_year?: number | null;
  total_comments: number;
  total_upvotes: number;
  badges: string[];
  recent_comments: Array<{
    id: string;
    note_id: string;
    content: string;
    score: number;
    created_at: string;
  }>;
  quiz_stats?: {
    quizzes_attempted: number;
    quizzes_completed: number;
    total_questions_answered: number;
    questions_available?: number;
    questions_attempted?: number;
    questions_correct?: number;
    total_correct: number;
    accuracy: number;
  };
}

