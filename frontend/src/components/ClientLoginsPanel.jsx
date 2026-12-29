/**
 * CRE Board → Client Logins: every project with its client's portal login.
 * CRE creates a login (user ID = the client's email, and a password), resets the
 * password, switches the login off and on, or copies the login details to share.
 * Clients sign in at /login with these details.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { clientSignInUrl } from '@/lib/clientSignIn';
import { toast } from 'sonner';
import { Copy, KeyRound, Power, RefreshCw, Search, UserPlus, Users } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Input } from './ui/input';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from './ui/dialog';
import CreateClientPortalDialog from './CreateClientPortalDialog';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const LOGIN_URL = `${window.location.origin}${clientSignInUrl()}`;

const stateOf = (row) => (!row.login ? 'none' : row.login.is_active ? 'active' : 'disabled');
const STATES = {
  none: ['No login', 'bg-gray-100 text-gray-600 border-gray-200'],
  active: ['Active', 'bg-green-50 text-green-700 border-green-200'],
  disabled: ['Disabled', 'bg-rose-50 text-rose-700 border-rose-200'],
};
const FILTERS = [['all', 'All'], ['none', 'No login'], ['active', 'Active'], ['disabled', 'Disabled']];
const dateText = (iso) => {
  if (!iso) return '';
  try { return new Date(iso).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }); } catch { return ''; }
};

export default function ClientLoginsPanel() {
  const [rows, setRows] = useState(null);
  const [loading, setLoading] = useState(false);
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState(null); // the project whose login is created or reset
  const [switching, setSwitching] = useState(null); // { row, active }
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await axios.get(`${API}/cre/client-logins`);
      setRows(data.rows || []);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Could not load client logins');
      setRows((r) => r || []);
    } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const counts = useMemo(() => {
    const c = { all: 0, none: 0, active: 0, disabled: 0 };
    (rows || []).forEach((r) => { c.all += 1; c[stateOf(r)] += 1; });
    return c;
  }, [rows]);
  const shown = useMemo(() => {
    const text = search.trim().toLowerCase();
    return (rows || []).filter((r) => (filter === 'all' || stateOf(r) === filter)
      && (!text || [r.name, r.project_code, r.client_name, r.client_phone, r.login?.email, r.client_email].filter(Boolean).join(' ').toLowerCase().includes(text)));
  }, [rows, filter, search]);

  const switchLogin = async () => {
    setBusy(true);
    try {
      await axios.post(`${API}/projects/${switching.row.project_id}/client-login/active`, { active: switching.active });
      toast.success(switching.active ? 'Login switched on' : 'Login switched off. The client is signed out.');
      setSwitching(null);
      await load();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Could not change the login');
    } finally { setBusy(false); }
  };

  const copyDetails = async (row) => {
    const text = `Hello ${row.client_name || ''},\n\nYour project portal for ${row.name}:\n🔗 Login: ${LOGIN_URL}\n👤 User ID: ${row.login.email}\n\nUse the password we shared with you.`;
    try { await navigator.clipboard.writeText(text); toast.success('Login details copied'); } catch { toast.error('Could not copy'); }
  };

  return (
    <Card data-testid="client-logins">
      <CardHeader className="pb-2">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div>
            <CardTitle className="text-base flex items-center gap-2"><Users className="h-4 w-4 text-primary" /> Client Logins</CardTitle>
            <p className="text-xs text-gray-500 mt-1">Create a user ID and password for each client. They sign in at <span className="font-mono">{LOGIN_URL}</span> to see their project, payments and approvals.</p>
          </div>
          <div className="flex items-center gap-2">
            <div className="relative">
              <Search className="absolute left-2.5 top-2 h-4 w-4 text-gray-400" />
              <Input placeholder="Search project, client, email..." value={search} onChange={(e) => setSearch(e.target.value)} className="pl-8 h-8 w-56 text-sm" data-testid="client-logins-search" />
            </div>
            <Button size="sm" variant="outline" className="h-8 gap-1" onClick={load} disabled={loading}><RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} /> Refresh</Button>
          </div>
        </div>
        <div className="flex gap-2 flex-wrap pt-3">
          {FILTERS.map(([key, label]) => (
            <button key={key} type="button" onClick={() => setFilter(key)} data-testid={`client-logins-filter-${key}`}
              className={`rounded-full border px-3 py-1 text-sm transition-colors ${filter === key ? 'bg-gray-900 text-white border-gray-900 dark:bg-white dark:text-gray-900' : 'bg-white text-gray-700 border-gray-200 hover:bg-gray-50 dark:bg-gray-800 dark:text-gray-200 dark:border-gray-700'}`}>
              {label} <span className="ml-1 text-xs opacity-70">{counts[key]}</span>
            </button>
          ))}
        </div>
      </CardHeader>
      <CardContent className="p-0">
        {rows === null ? (
          <p className="py-12 text-center text-sm text-gray-500">Loading…</p>
        ) : !shown.length ? (
          <p className="py-12 text-center text-sm text-gray-500">{rows.length ? 'No project matches.' : 'No projects yet.'}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 dark:bg-gray-800/50 text-xs text-gray-500 uppercase">
                <tr>
                  <th className="px-4 py-2.5 text-left font-medium">Project</th>
                  <th className="px-4 py-2.5 text-left font-medium">Client</th>
                  <th className="px-4 py-2.5 text-left font-medium">User ID</th>
                  <th className="px-4 py-2.5 text-center font-medium">Status</th>
                  <th className="px-4 py-2.5 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-800">
                {shown.map((r) => {
                  const state = stateOf(r);
                  return (
                    <tr key={r.project_id} data-testid={`client-login-row-${r.project_id}`}>
                      <td className="px-4 py-3">
                        <p className="font-medium text-gray-900 dark:text-gray-100">{r.name}</p>
                        <p className="text-xs text-gray-400">{r.project_code || r.location || ''}</p>
                      </td>
                      <td className="px-4 py-3">
                        <p className="text-gray-800 dark:text-gray-200">{r.client_name || '–'}</p>
                        <p className="text-xs text-gray-400">{r.client_phone || ''}</p>
                      </td>
                      <td className="px-4 py-3">
                        {r.login ? (
                          <>
                            <p className="font-mono text-xs text-gray-800 dark:text-gray-200">{r.login.email}</p>
                            {r.login.created_at && <p className="text-[11px] text-gray-400">Created {dateText(r.login.created_at)}{r.login.created_by_name ? ` by ${r.login.created_by_name}` : ''}</p>}
                          </>
                        ) : <span className="text-xs text-gray-400">{r.client_email ? `Suggested: ${r.client_email}` : '–'}</span>}
                      </td>
                      <td className="px-4 py-3 text-center"><Badge variant="outline" className={`text-[11px] ${STATES[state][1]}`}>{STATES[state][0]}</Badge></td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1.5 flex-wrap">
                          {!r.login ? (
                            <Button size="sm" className="h-7 text-xs gap-1 bg-primary hover:bg-primary-hover" onClick={() => setEditing(r)} data-testid={`client-login-create-${r.project_id}`}>
                              <UserPlus className="h-3.5 w-3.5" /> Create login
                            </Button>
                          ) : (
                            <>
                              <Button size="sm" variant="outline" className="h-7 text-xs gap-1" onClick={() => setEditing(r)} data-testid={`client-login-reset-${r.project_id}`}>
                                <KeyRound className="h-3.5 w-3.5" /> Reset password
                              </Button>
                              {r.login.is_active && (
                                <Button size="sm" variant="outline" className="h-7 text-xs gap-1" onClick={() => copyDetails(r)} title="Copy login details"><Copy className="h-3.5 w-3.5" /></Button>
                              )}
                              <Button size="sm" variant="outline" onClick={() => setSwitching({ row: r, active: !r.login.is_active })} data-testid={`client-login-switch-${r.project_id}`}
                                className={`h-7 text-xs gap-1 ${r.login.is_active ? 'text-rose-700 hover:bg-rose-50' : 'text-green-700 hover:bg-green-50'}`}>
                                <Power className="h-3.5 w-3.5" /> {r.login.is_active ? 'Disable' : 'Enable'}
                              </Button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>

      <CreateClientPortalDialog
        project={editing && { ...editing, client_email: editing.login?.email || editing.client_email || '', client_user_id: editing.login?.user_id }}
        open={!!editing}
        onOpenChange={(v) => { if (!v) setEditing(null); }}
        onCreated={load}
      />

      <Dialog open={!!switching} onOpenChange={(v) => { if (!v) setSwitching(null); }}>
        <DialogContent className="max-w-[95vw] sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="text-base">{switching?.active ? 'Switch the login on?' : 'Switch the login off?'}</DialogTitle>
            <DialogDescription className="text-sm">
              {switching?.active
                ? `${switching?.row.login?.email} can sign in again with their current password.`
                : `${switching?.row.login?.email} is signed out at once and cannot sign in until you switch it on again. If they have other projects, those are closed to them too.`}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setSwitching(null)}>Cancel</Button>
            <Button size="sm" variant={switching?.active ? 'default' : 'destructive'} disabled={busy} onClick={switchLogin} data-testid="client-login-switch-confirm">
              {busy ? 'Saving…' : switching?.active ? 'Switch on' : 'Switch off'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
