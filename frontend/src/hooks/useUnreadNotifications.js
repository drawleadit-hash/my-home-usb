import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { useAutoRefresh } from './useAutoRefresh';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

// Last known count, so the badge does not blink out while the next page's header mounts.
let cache = { userId: null, count: 0 };

/** Unread notification count for the signed-in user, re-checked every 30 seconds. */
export function useUnreadNotifications(userId, enabled = true) {
  const [state, setState] = useState(cache);
  const active = enabled && Boolean(userId);

  const load = useCallback(async () => {
    try {
      const { data } = await axios.get(`${API}/notifications`);
      if (!Array.isArray(data)) return;
      cache = { userId, count: data.filter((n) => !n.read).length };
      setState(cache);
    } catch { /* keep the last known count */ }
  }, [userId]);

  useEffect(() => { if (active) load(); }, [active, load]);
  useAutoRefresh(load, 30000, active);

  return active && state.userId === userId ? state.count : 0;
}
