// Companies that signed up for the ERP (backend/core/companies.py). `user.company` is
// { name, status, trial_ends_at, days_left }; people of the ERP's own database have none.

/** Opens a page with a full load, so nothing kept in memory for another company or person stays. */
export function openApp(path) {
  if (window.__clearAuthCache) window.__clearAuthCache();
  window.location.replace(path);
}

/** Why this person cannot work now: 'trial_over', 'off' or null. */
export const lockOf = (user) => (['trial_over', 'off'].includes(user?.company?.status) ? user.company.status : null);

/** The company stamp in a public link (/quote/c0123456789ab-...), or null. */
export const companyInLink = (path = window.location.pathname) => (path.match(/^\/(?:quote|package)\/(c[0-9a-f]{12}-)/) || [])[1] || null;
