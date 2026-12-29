// Clients sign in on /login, like everyone else, and land in the client portal.
export const CLIENT_HOME = '/client-portal';

// Only pages of the client portal: /client..., /client-portal...
export const isClientPage = (path) => /^\/client(-portal)?(\/|\?|$)/.test(path || '');

// `next` also makes /login open on its email and password form (see Login.jsx).
export const clientSignInUrl = (next = CLIENT_HOME) => `/login?next=${encodeURIComponent(next)}`;
