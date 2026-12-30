// One login can hold several roles: `role` is the main one (home page, badge) and
// `extra_roles` adds the access of the others. The backend decides what is allowed
// (backend/core/roles.py); these helpers only keep the screens in step with it.

export const MAX_EXTRA_ROLES = 5;

// These logins are never combined with another role.
export const SINGLE_ROLES = ['super_admin', 'general_manager', 'client', 'vendor', 'prospect'];

// Roles that may see project money even when the person is also a PM or QC.
export const MONEY_ROLES = ['accountant', 'planning', 'planning_person', 'procurement', 'cre'];

const list = (v) => (Array.isArray(v) ? v : v ? [v] : []);

/** Every role a person holds, main role first. Also accepts a role or a list of roles. */
export const heldRoles = (who) =>
  who && typeof who === 'object' && !Array.isArray(who)
    ? [...list(who.role), ...list(who.extra_roles)]
    : list(who);

/** Does this person hold the role (or any of a list of roles)? */
export const hasRole = (who, wanted) => heldRoles(who).some((r) => list(wanted).includes(r));

/**
 * True when `roles` is all the person has to go on, so a narrowed view applies.
 * `wider`: the other roles that would show more here. Without it, any other role does.
 */
export const limitedTo = (who, roles, wider) =>
  hasRole(who, roles)
  && !heldRoles(who).some((r) => !list(roles).includes(r) && (!wider || wider.includes(r)));

export const hasSeveralRoles = (who) => heldRoles(who).length > 1;

// The page each role works from, for the menu of a person with several roles.
const ROLE_HOME = {
  accountant: { label: 'Accounts', path: '/accounts-board' },
  project_manager: { label: 'Project Management', path: '/pm-dashboard' },
  associate_pm: { label: 'Project Management', path: '/pm-dashboard' },
  planning: { label: 'Planning', path: '/planning-board' },
  planning_person: { label: 'Planning', path: '/planning-board' },
  procurement: { label: 'Procurement', path: '/procurement-board-v2' },
  site_engineer: { label: 'Site Engineer', path: '/site-engineer' },
  sr_site_engineer: { label: 'Site Engineer', path: '/site-engineer' },
  cre: { label: 'Client Relations', path: '/cre-board' },
  pre_sales: { label: 'Pre-Sales CRM', path: '/crm-pre-sales' },
  sales: { label: 'Sales CRM', path: '/crm-sales' },
  architect: { label: 'Architect', path: '/architect-dashboard' },
  super_architect: { label: 'Workflow Master', path: '/workflow-master' },
  hr: { label: 'HR Portal', path: '/hr-portal' },
  quality_check: { label: 'Quality Check', path: '/qc-dashboard' },
  marketing_head: { label: 'User App', path: '/user-app' },
  drawlead_marketing: { label: 'Marketing Projects', path: '/marketing-projects' },
};

export const uniqueByPath = (items) => items.filter((item, i) => items.findIndex((x) => x.path === item.path) === i);

/** Home pages of every role the person holds, main role first. */
export const roleHomes = (who) => uniqueByPath(heldRoles(who).map((r) => ROLE_HOME[r]).filter(Boolean));

/**
 * Sidebar of a person with several roles: each role's own menu, with its board
 * named after the department, because "Dashboard" would say nothing here.
 */
export const combinedNav = (who, navByRole) => uniqueByPath(heldRoles(who).flatMap((r) => {
  const home = ROLE_HOME[r];
  const items = navByRole[r] || [];
  if (!home) return items;
  const rest = items.filter((i) => i.path !== home.path);
  // Accounts lists its board tab by tab, so it needs no entry of its own.
  return rest.some((i) => i.path.startsWith(`${home.path}?`)) && rest.length === items.length ? rest : [home, ...rest];
}));
