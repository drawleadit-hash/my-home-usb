import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

/**
 * A tutorial that opens by itself until the person finishes or skips it, and by a button any time.
 * The server keeps this on the login (backend/routes/auth.py: TOURS), so it opens once per
 * person and not once per browser.
 *
 * auto: true once the page is ready and the person is one the tutorial is meant for
 */
export function useTour(id, auto) {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!auto) return undefined;
    let here = true;
    axios.get(`${API}/auth/profile`)
      .then(({ data }) => { if (here && !data.tours?.[id]) setOpen(true); })
      .catch(() => { /* it opens at the next visit */ });
    return () => { here = false; };
  }, [id, auto]);

  const start = useCallback(() => setOpen(true), []);
  const close = useCallback((status) => {
    setOpen(false);
    axios.put(`${API}/auth/tours/${id}`, { status }).catch(() => { /* it opens again at the next visit */ });
  }, [id]);

  return { open, start, close };
}
