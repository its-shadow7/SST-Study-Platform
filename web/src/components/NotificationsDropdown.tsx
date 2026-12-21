import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { formatDistanceToNow } from 'date-fns';
import {
  Bell,
  CheckCheck,
  MessageSquare,
  ShieldCheck,
  ShieldAlert,
  Info,
  Loader2,
  RotateCcw,
} from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { NotificationItem } from '@/types/note';
import {
  fetchNotifications as fetchNotificationsApi,
  markAllNotificationsRead,
  markNotificationRead,
} from '@/services/notificationsService';

export const NotificationsDropdown: React.FC = () => {
  const { user } = useAuth();
  const [isOpen, setIsOpen] = useState(false);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [unreadCount, setUnreadCount] = useState<number>(0);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [markingAll, setMarkingAll] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const reqSeqRef = useRef<number>(0);
  const scrollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const navigate = useNavigate();

  const fetchNotifications = useCallback(async (showSpinner = false) => {
    if (!user?.user_id) return;
    const reqSeq = ++reqSeqRef.current;
    try {
      if (showSpinner) {
        setLoading(true);
        setLoadError(null);
      }
      const res = await fetchNotificationsApi();
      if (reqSeqRef.current !== reqSeq) return;
      setNotifications(res.notifications || []);
      setUnreadCount(res.unread_count || 0);
      setLoadError(null);
    } catch {
      if (reqSeqRef.current !== reqSeq) return;
      if (showSpinner) {
        setLoadError('Unable to load notifications.');
      }
    } finally {
      if (showSpinner && reqSeqRef.current === reqSeq) setLoading(false);
    }
  }, [user?.user_id]);

  // Reset immediately on user switch and invalidate any in-flight poll
  useEffect(() => {
    reqSeqRef.current += 1;
    setNotifications([]);
    setUnreadCount(0);
    setLoadError(null);
    if (!user?.user_id) return;
    void fetchNotifications();
    const interval = setInterval(() => {
      void fetchNotifications();
    }, 45000);
    return () => {
      clearInterval(interval);
      reqSeqRef.current += 1;
    };
  }, [user?.user_id, fetchNotifications]);

  useEffect(() => () => {
    if (scrollTimerRef.current !== null) {
      clearTimeout(scrollTimerRef.current);
      scrollTimerRef.current = null;
    }
  }, []);

  // Refetch when dropdown opens
  useEffect(() => {
    if (isOpen) {
      void fetchNotifications(true);
    }
  }, [isOpen, fetchNotifications]);

  // Outside click & ESC dismissal
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setIsOpen(false);
        triggerRef.current?.focus();
      }
    };

    if (isOpen) {
      document.addEventListener('mousedown', handleClickOutside);
      document.addEventListener('keydown', handleKeyDown);
    }
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [isOpen]);

  const handleMarkAsRead = async (item: NotificationItem) => {
    if (!item.read) {
      // Bump seq so any older in-flight poll cannot revert optimistic read state
      reqSeqRef.current += 1;
      setNotifications((prev) =>
        prev.map((n) => (n.id === item.id ? { ...n, read: true } : n))
      );
      setUnreadCount((prev) => Math.max(0, prev - 1));
      try {
        await markNotificationRead(item.id);
      } catch {
        void fetchNotifications();
      }
    }
    if (item.link) {
      setIsOpen(false);
      navigate(item.link);
      const hashMatch = item.link.match(/#comment-([a-zA-Z0-9_-]+)/);
      const paramMatch = item.link.match(/[?&]commentId=([a-zA-Z0-9_-]+)/);
      const targetId = hashMatch ? hashMatch[1] : (paramMatch ? paramMatch[1] : null);
      if (targetId) {
        if (scrollTimerRef.current !== null) clearTimeout(scrollTimerRef.current);
        scrollTimerRef.current = setTimeout(() => {
          scrollTimerRef.current = null;
          const el = document.getElementById(`comment-${targetId}`);
          if (el) {
            el.scrollIntoView({ behavior: 'smooth', block: 'center' });
          }
        }, 250);
      }
    }
  };

  const handleMarkAllRead = async () => {
    reqSeqRef.current += 1;
    setMarkingAll(true);
    setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
    setUnreadCount(0);
    try {
      await markAllNotificationsRead();
    } catch {
      void fetchNotifications();
    } finally {
      setMarkingAll(false);
    }
  };

  const getNotificationIcon = (type: string) => {
    switch (type) {
      case 'reply':
        return <MessageSquare className="w-4 h-4 text-blue-400" />;
      case 'report_resolved':
        return <ShieldCheck className="w-4 h-4 text-emerald-400" />;
      case 'comment_status':
        return <ShieldAlert className="w-4 h-4 text-amber-400" />;
      default:
        return <Info className="w-4 h-4 text-zinc-400" />;
    }
  };

  return (
    <div className="relative" ref={dropdownRef}>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setIsOpen((prev) => !prev)}
        className="relative p-1.5 rounded-lg text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100 hover:bg-zinc-100 dark:hover:bg-white/5 transition-colors"
        title="Notifications"
        aria-label="View notifications"
        aria-expanded={isOpen}
        aria-controls="notifications-popover"
      >
        <Bell className="w-4 h-4" />
        {unreadCount > 0 && (
          <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-rose-500 text-[10px] font-bold text-white flex items-center justify-center shadow-lg shadow-rose-500/30 animate-in zoom-in duration-150">
            {unreadCount > 9 ? '9+' : unreadCount}
          </span>
        )}
      </button>

      {isOpen && (
        <div
          id="notifications-popover"
          role="region"
          aria-label="Notifications"
          className="absolute right-0 mt-2 w-80 sm:w-96 rounded-2xl border border-zinc-200 dark:border-zinc-700/60 bg-white/95 dark:bg-zinc-900/95 backdrop-blur-xl shadow-xl dark:shadow-2xl shadow-zinc-900/10 dark:shadow-black/80 z-50 text-zinc-900 dark:text-zinc-100 overflow-hidden animate-in fade-in zoom-in-95 duration-150"
        >
          {/* Header */}
          <div className="flex items-center justify-between px-4 py-3 border-b border-zinc-200 dark:border-white/10 bg-zinc-50/80 dark:bg-white/[0.02]">
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold tracking-tight text-zinc-900 dark:text-zinc-100">Notifications</span>
              {unreadCount > 0 && (
                <span className="px-1.5 py-0.5 rounded-md bg-rose-500/15 text-rose-600 dark:text-rose-300 text-[10px] font-mono font-medium">
                  {unreadCount} unread
                </span>
              )}
            </div>
            {unreadCount > 0 && (
              <button
                onClick={handleMarkAllRead}
                disabled={markingAll}
                className="flex items-center gap-1 text-[11px] text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-white transition-colors disabled:opacity-50"
              >
                {markingAll ? (
                  <Loader2 className="w-3 h-3 animate-spin" />
                ) : (
                  <CheckCheck className="w-3 h-3 text-emerald-500 dark:text-emerald-400" />
                )}
                <span>Mark all read</span>
              </button>
            )}
          </div>

          {/* List */}
          <div className="max-h-[360px] overflow-y-auto divide-y divide-zinc-100 dark:divide-white/5">
            {loading && notifications.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-10 text-zinc-500 dark:text-zinc-400 gap-2">
                <Loader2 className="w-5 h-5 animate-spin text-blue-500 dark:text-blue-400" />
                <span className="text-xs">Loading notifications...</span>
              </div>
            ) : loadError && notifications.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-10 px-4 text-center gap-2">
                <p className="text-xs font-medium text-rose-600 dark:text-rose-400">{loadError}</p>
                <button
                  type="button"
                  onClick={() => void fetchNotifications(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1 rounded-md border border-zinc-200 dark:border-white/10 text-[11px] font-medium text-zinc-700 dark:text-zinc-200 hover:bg-zinc-100 dark:hover:bg-white/10"
                >
                  <RotateCcw className="w-3 h-3" />
                  <span>Retry</span>
                </button>
              </div>
            ) : notifications.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-10 px-4 text-center text-zinc-500 dark:text-zinc-400">
                <div className="w-10 h-10 rounded-full bg-zinc-100 dark:bg-white/5 flex items-center justify-center mb-2 text-zinc-400 dark:text-zinc-500">
                  <Bell className="w-5 h-5" />
                </div>
                <p className="text-xs font-medium text-zinc-800 dark:text-zinc-300">You're all caught up!</p>
                <p className="text-[11px] text-zinc-500 dark:text-zinc-400 mt-0.5">
                  Replies, moderation alerts, and updates will appear here.
                </p>
              </div>
            ) : (
              notifications.map((n) => (
                <div
                  key={n.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => void handleMarkAsRead(n)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      void handleMarkAsRead(n);
                    }
                  }}
                  className={`flex items-start gap-3 p-3.5 cursor-pointer transition-colors ${
                    !n.read
                      ? 'bg-blue-50/70 hover:bg-blue-100/70 dark:bg-blue-500/[0.07] dark:hover:bg-blue-500/[0.12]'
                      : 'hover:bg-zinc-50 dark:hover:bg-white/[0.04]'
                  }`}
                >
                  <div className="w-8 h-8 rounded-xl bg-zinc-100 dark:bg-white/5 border border-zinc-200 dark:border-white/10 flex items-center justify-center shrink-0 mt-0.5">
                    {getNotificationIcon(n.type)}
                  </div>
                  <div className="flex-1 min-w-0 space-y-0.5">
                    <div className="flex items-center justify-between gap-2">
                      <p className={`text-xs truncate ${!n.read ? 'font-semibold text-zinc-900 dark:text-zinc-100' : 'font-medium text-zinc-700 dark:text-zinc-300'}`}>
                        {n.title}
                      </p>
                      <span className="text-[10px] text-zinc-400 dark:text-zinc-500 shrink-0 font-mono">
                        {formatDistanceToNow(new Date(n.created_at), { addSuffix: true })}
                      </span>
                    </div>
                    <p className="text-[11px] text-zinc-600 dark:text-zinc-400 line-clamp-2 leading-relaxed">
                      {n.message}
                    </p>
                  </div>
                  {!n.read && (
                    <div className="w-2 h-2 rounded-full bg-blue-500 mt-1.5 shrink-0 shadow-sm shadow-blue-500/50" />
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
};
export default NotificationsDropdown;
