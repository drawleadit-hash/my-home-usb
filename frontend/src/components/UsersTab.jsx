import { useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Edit, Eye, EyeOff, Key, Search, Shield, Trash2, UserCheck, UserPlus, Users } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Switch } from '@/components/ui/switch';
import { SummaryCard } from './SummaryCard';
import { MAX_EXTRA_ROLES, SINGLE_ROLES, hasRole, heldRoles } from '@/lib/roles';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

const ROLES = [
  { value: 'super_admin', label: 'Super Admin', color: 'bg-red-100 text-red-800', description: 'Full system access' },
  { value: 'general_manager', label: 'General Manager', color: 'bg-indigo-100 text-indigo-800', description: 'Overall management' },
  { value: 'cre', label: 'CRE', color: 'bg-pink-100 text-pink-800', description: 'Client relations & payments' },
  { value: 'accountant', label: 'Accountant', color: 'bg-amber-50 text-amber-800', description: 'Approvals & expenses' },
  { value: 'project_manager', label: 'Project Manager', color: 'bg-green-100 text-green-800', description: 'Projects & work orders' },
  { value: 'associate_pm', label: 'Associate PM', color: 'bg-green-50 text-green-700', description: 'Petty cash approvals' },
  { value: 'planning', label: 'Planning Head', color: 'bg-yellow-100 text-yellow-800', description: 'BOQ & planning, all projects' },
  { value: 'planning_person', label: 'Planning Person', color: 'bg-yellow-50 text-yellow-700', description: 'Planning for assigned projects' },
  { value: 'procurement', label: 'Procurement', color: 'bg-purple-100 text-purple-800', description: 'Vendors & POs' },
  { value: 'sr_site_engineer', label: 'Sr. Site Engineer', color: 'bg-orange-50 text-orange-700', description: 'Supervises site work' },
  { value: 'site_engineer', label: 'Site Engineer', color: 'bg-orange-100 text-orange-800', description: 'Site receipts' },
  { value: 'quality_check', label: 'Quality Check', color: 'bg-lime-100 text-lime-800', description: 'Stage quality checks' },
  { value: 'pre_sales', label: 'Pre-Sales', color: 'bg-sky-50 text-sky-700', description: 'New leads' },
  { value: 'sales', label: 'Sales', color: 'bg-sky-100 text-sky-800', description: 'Sales leads & deals' },
  { value: 'marketing_head', label: 'Marketing Head', color: 'bg-fuchsia-100 text-fuchsia-800', description: 'User App content & packages' },
  { value: 'drawlead_marketing', label: 'Drawlead Marketing', color: 'bg-fuchsia-50 text-fuchsia-700', description: 'Project photos, read-only' },
  { value: 'architect', label: 'Architect', color: 'bg-cyan-100 text-cyan-800', description: 'Drawings & design' },
  { value: 'super_architect', label: 'Super Architect', color: 'bg-cyan-50 text-cyan-700', description: 'Workflow setup' },
  { value: 'hr', label: 'HR', color: 'bg-rose-100 text-rose-800', description: 'Staff, users, attendance & payroll' },
  { value: 'vendor', label: 'Vendor', color: 'bg-gray-100 text-gray-800', description: 'Vendor portal' },
  { value: 'client', label: 'Client', color: 'bg-teal-100 text-teal-800', description: 'Read-only portal' },
];
const roleInfo = (role) => ROLES.find((r) => r.value === role)
  || { value: role, label: (role || '-').replace(/_/g, ' '), color: 'bg-gray-100 text-gray-800' };

const MAX_ROLES = MAX_EXTRA_ROLES + 1;
const MIN_PASSWORD = 8;

// What HR may not do; the backend decides (routes/operations.py), this only hides the buttons.
const HR_CANNOT_EDIT = ['super_admin', 'general_manager'];
const HR_CANNOT_GIVE = [...HR_CANNOT_EDIT, 'hr'];

const DEPARTMENTS = [
  'Administration', 'Accounts', 'Architecture', 'Engineering', 'Finance', 'HR', 'Marketing', 'Operations', 'Planning',
  'Procurement', 'Purchase', 'Quality', 'Sales', 'Site Management', 'Other',
];

const CATEGORIES = {
  admin: (u) => u.role === 'super_admin',
  staff: (u) => !['client', 'vendor', 'super_admin'].includes(u.role),
  client: (u) => u.role === 'client',
  vendor: (u) => u.role === 'vendor',
};

const SORTS = {
  name_asc: { label: 'Name (A to Z)', by: (a, b) => (a.name || '').localeCompare(b.name || '') },
  name_desc: { label: 'Name (Z to A)', by: (a, b) => (b.name || '').localeCompare(a.name || '') },
  role_asc: { label: 'Role (A to Z)', by: (a, b) => (a.role || '').localeCompare(b.role || '') },
  role_desc: { label: 'Role (Z to A)', by: (a, b) => (b.role || '').localeCompare(a.role || '') },
};

const EMPTY_FORM = { staff_id: '', email: '', name: '', password: '', confirm_password: '', roles: [], phone: '', department: '', is_active: true };

const isActive = (u) => u.is_active !== false;
const errorText = (error, fallback) => (typeof error.response?.data?.detail === 'string' ? error.response.data.detail : fallback);

function PasswordInput({ id, value, onChange, testId }) {
  const [shown, setShown] = useState(false);
  return (
    <div className="relative">
      <Input
        id={id}
        type={shown ? 'text' : 'password'}
        autoComplete="new-password"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={`Min ${MIN_PASSWORD} characters`}
        className="pr-10"
        data-testid={testId}
      />
      <button
        type="button"
        onClick={() => setShown((s) => !s)}
        className="absolute right-2 top-1/2 -translate-y-1/2 p-1 text-gray-500 hover:text-gray-700"
        aria-label={shown ? 'Hide password' : 'Show password'}
        data-testid={`${testId}-toggle`}
      >
        {shown ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
      </button>
    </div>
  );
}

// HR Portal > Users: everyone who can sign in, with their roles and passwords.
// `users` and `staff` come from the portal; `onChanged` loads them again.
export default function UsersTab({ user, users, staff, onChanged }) {
  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('all');
  const [category, setCategory] = useState('all');
  const [sortBy, setSortBy] = useState('name_asc');

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState(null); // the user being edited; null: a new one
  const [form, setForm] = useState(EMPTY_FORM);
  const [resetting, setResetting] = useState(null);
  const [newPassword, setNewPassword] = useState('');
  const [deleting, setDeleting] = useState(null);
  const [saving, setSaving] = useState(false);

  const isAdmin = user?.role === 'super_admin';
  const canEdit = (u) => isAdmin || !HR_CANNOT_EDIT.includes(u.role);
  const canDelete = (u) => isAdmin && u.user_id !== user.user_id;
  const isSelf = editing?.user_id === user?.user_id;
  const rolesLocked = isSelf && !isAdmin;

  const set = (changes) => setForm((prev) => ({ ...prev, ...changes }));
  const count = (key) => users.filter(CATEGORIES[key]).length;
  const pickCategory = (key) => setCategory((prev) => (prev === key ? 'all' : key));

  const text = search.trim().toLowerCase();
  const shown = users
    .filter((u) => (!text || u.name?.toLowerCase().includes(text) || u.email?.toLowerCase().includes(text))
      && (roleFilter === 'all' || hasRole(u, roleFilter))
      && (category === 'all' || CATEGORIES[category](u)))
    .sort(SORTS[sortBy].by);

  const openNew = () => { setEditing(null); setForm(EMPTY_FORM); setFormOpen(true); };
  const openEdit = (u) => {
    setEditing(u);
    setForm({
      ...EMPTY_FORM, email: u.email || '', name: u.name || '', roles: heldRoles(u), phone: u.phone || '',
      department: u.department || '', is_active: isActive(u),
    });
    setFormOpen(true);
  };
  const openReset = (u) => { setNewPassword(''); setResetting(u); };

  const linkEmployee = (staffId) => {
    const emp = staff.find((s) => s.staff_id === staffId);
    setForm((prev) => ({
      ...prev,
      staff_id: emp ? staffId : '',
      name: emp?.name || prev.name,
      email: emp?.email || prev.email,
      phone: emp?.phone || prev.phone,
      department: emp?.department || prev.department,
    }));
  };

  // Some roles stand alone: ticking one clears the rest, and ticking any other role clears it.
  const toggleRole = (role, checked) => setForm((prev) => {
    if (!checked) return { ...prev, roles: prev.roles.filter((r) => r !== role) };
    if (SINGLE_ROLES.includes(role)) return { ...prev, roles: [role] };
    return { ...prev, roles: [...prev.roles.filter((r) => r !== role && !SINGLE_ROLES.includes(r)), role] };
  });
  const setMainRole = (role) => setForm((prev) => ({ ...prev, roles: [role, ...prev.roles.filter((r) => r !== role)] }));

  // One request at a time; `after` runs once it is saved.
  const send = async (request, fallback, after) => {
    setSaving(true);
    try {
      after((await request()).data);
      onChanged();
    } catch (error) {
      toast.error(errorText(error, fallback));
    } finally {
      setSaving(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!form.roles.length) { toast.error('Tick at least one role'); return; }
    const [role, ...extra_roles] = form.roles;
    const details = { name: form.name.trim(), email: form.email.trim(), phone: form.phone.trim(), department: form.department, role, extra_roles };
    if (editing) {
      send(() => axios.patch(`${API}/hr/users/${editing.user_id}/update-role`, { ...details, is_active: form.is_active }), 'Failed to update user', () => {
        toast.success('User updated');
        setFormOpen(false);
      });
      return;
    }
    if (form.password && form.password.length < MIN_PASSWORD) { toast.error(`Password must be at least ${MIN_PASSWORD} characters`); return; }
    if (form.password !== form.confirm_password) { toast.error('Passwords do not match'); return; }
    send(() => axios.post(`${API}/hr/users/create`, {
      ...details, staff_id: form.staff_id || null, password: form.password, confirm_password: form.confirm_password,
    }), 'Failed to create user', (created) => {
      if (created.password_set) toast.success(`User created. They can sign in with ${created.email} and the password you set`);
      else if (created.email_sent) toast.success(`User created. ${created.email} was sent a link to set a password`);
      else toast.warning('User created, but the email could not be sent. Use Reset Password to set a password for them.', { duration: 8000 });
      setFormOpen(false);
    });
  };

  const handleReset = (e) => {
    e.preventDefault();
    if (newPassword.length < MIN_PASSWORD) { toast.error(`Password must be at least ${MIN_PASSWORD} characters`); return; }
    send(() => axios.post(`${API}/hr/users/${resetting.user_id}/reset-password`, { new_password: newPassword }), 'Failed to set password', () => {
      toast.success(`Password saved. ${resetting.name || 'They'} can sign in with ${resetting.email}`);
      setResetting(null);
    });
  };

  const handleDelete = () => send(() => axios.delete(`${API}/hr/users/${deleting.user_id}`), 'Failed to delete user', () => toast.success('User deleted'));

  // Roles this person may give, plus the ones the edited user already holds (an app prospect, for example).
  const given = editing ? heldRoles(editing) : [];
  const offered = [...ROLES, ...given.filter((r) => !ROLES.some((o) => o.value === r)).map(roleInfo)]
    .filter((r) => isAdmin || !HR_CANNOT_GIVE.includes(r.value) || given.includes(r.value));

  const roleCheckbox = (role) => {
    const checked = form.roles.includes(role.value);
    const single = SINGLE_ROLES.includes(role.value);
    const disabled = rolesLocked || (!checked && !single && form.roles.length >= MAX_ROLES);
    return (
      <label
        key={role.value}
        title={role.description}
        className={`flex items-center gap-2 py-1.5 text-sm ${disabled ? 'cursor-not-allowed text-gray-400' : 'cursor-pointer'}`}
      >
        <Checkbox
          data-testid={`role-${role.value}`}
          checked={checked}
          disabled={disabled}
          onCheckedChange={(on) => toggleRole(role.value, on === true)}
        />
        {role.label}
      </label>
    );
  };

  const avatar = (u) => (
    <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-brand-100 font-semibold text-brand-800">
      {u.name?.charAt(0).toUpperCase() || '?'}
    </div>
  );
  const roleBadges = (u) => heldRoles(u).map(roleInfo).map((info) => (
    <span key={info.value} className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${info.color}`}>{info.label}</span>
  ));
  const statusBadge = (u) => (
    <Badge className={isActive(u) ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'}>{isActive(u) ? 'Active' : 'Inactive'}</Badge>
  );
  const employeeLink = (u) => (u.staff_link
    ? <span className="flex items-center gap-1 text-green-700"><UserCheck className="h-3 w-3 shrink-0" />{[u.staff_link.employee_code, u.staff_link.designation || u.staff_link.department].filter(Boolean).join(' - ')}</span>
    : <span className="text-gray-400">Not linked</span>);
  const actions = (u) => (
    <div className="flex justify-end gap-1">
      {canEdit(u) && (
        <>
          <Button size="sm" variant="ghost" className="h-8 w-8 p-0" onClick={() => openEdit(u)} title="Edit User" aria-label={`Edit ${u.name}`} data-testid={`edit-user-${u.user_id}`}><Edit className="h-4 w-4" /></Button>
          <Button size="sm" variant="ghost" className="h-8 w-8 p-0 text-amber-600" onClick={() => openReset(u)} title="Reset Password" aria-label={`Reset password of ${u.name}`} data-testid={`reset-pwd-${u.user_id}`}><Key className="h-4 w-4" /></Button>
        </>
      )}
      {canDelete(u) && (
        <Button size="sm" variant="ghost" className="h-8 w-8 p-0 text-red-600 hover:bg-red-50 hover:text-red-700" onClick={() => setDeleting(u)} title="Delete User" aria-label={`Delete ${u.name}`} data-testid={`delete-user-${u.user_id}`}><Trash2 className="h-4 w-4" /></Button>
      )}
    </div>
  );

  return (
    <div className="space-y-4" data-testid="users-tab">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-4 lg:grid-cols-5" data-testid="user-stat-cards">
        <SummaryCard compact label="Total" icon={Users} value={users.length} testId="stat-card-total" active={category === 'all'} onClick={() => setCategory('all')} />
        <SummaryCard compact label="Admins" icon={Shield} tone="negative" value={count('admin')} testId="stat-card-admins" active={category === 'admin'} onClick={() => pickCategory('admin')} />
        <SummaryCard compact label="Staff" tone="positive" value={count('staff')} testId="stat-card-staff" active={category === 'staff'} onClick={() => pickCategory('staff')} />
        <SummaryCard compact label="Clients" tone="info" value={count('client')} testId="stat-card-clients" active={category === 'client'} onClick={() => pickCategory('client')} />
        <SummaryCard compact label="Vendors" tone="violet" value={count('vendor')} testId="stat-card-vendors" active={category === 'vendor'} onClick={() => pickCategory('vendor')} />
      </div>

      <Card>
        <CardHeader className="border-b p-4 sm:p-6">
          <div className="flex flex-col justify-between gap-3 lg:flex-row lg:items-center">
            <CardTitle className="text-lg" data-testid="users-title">Users, Roles & Credentials</CardTitle>
            <div className="flex flex-wrap gap-2">
              <div className="relative w-full sm:w-52">
                <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
                <Input placeholder="Search name or email..." value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" data-testid="search-users" />
              </div>
              <Select value={roleFilter} onValueChange={setRoleFilter}>
                <SelectTrigger className="min-w-0 flex-1 sm:w-44 sm:flex-none" data-testid="filter-role"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All Roles</SelectItem>
                  {ROLES.map((r) => <SelectItem key={r.value} value={r.value}>{r.label}</SelectItem>)}
                </SelectContent>
              </Select>
              <Select value={sortBy} onValueChange={setSortBy}>
                <SelectTrigger className="min-w-0 flex-1 sm:w-44 sm:flex-none" data-testid="sort-users"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {Object.entries(SORTS).map(([key, s]) => <SelectItem key={key} value={key}>{s.label}</SelectItem>)}
                </SelectContent>
              </Select>
              <Button onClick={openNew} className="w-full bg-primary hover:bg-primary-hover sm:w-auto" data-testid="add-user-btn">
                <UserPlus className="mr-1 h-4 w-4" /> Add User
              </Button>
            </div>
          </div>
        </CardHeader>
        <CardContent className="p-0">
          {shown.length === 0 && <p className="px-4 py-8 text-center text-sm text-gray-500">No users found</p>}

          {/* Phones */}
          <div className="divide-y md:hidden">
            {shown.map((u) => (
              <div key={u.user_id} className="space-y-2 p-4" data-testid={`user-card-mobile-${u.user_id}`}>
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-3">
                    {avatar(u)}
                    <div className="min-w-0">
                      <p className="truncate font-medium text-gray-900">{u.name || '-'}</p>
                      <p className="truncate text-xs text-gray-500">{u.email}</p>
                      {u.phone && <p className="text-xs text-gray-500">{u.phone}</p>}
                    </div>
                  </div>
                  {actions(u)}
                </div>
                <div className="flex flex-wrap items-center gap-1.5">{roleBadges(u)}{statusBadge(u)}</div>
                <div className="flex flex-wrap gap-x-3 text-xs text-gray-500">{u.department && <span>{u.department}</span>}{employeeLink(u)}</div>
              </div>
            ))}
          </div>

          {/* Larger screens */}
          {shown.length > 0 && (
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full">
                <thead className="border-b bg-gray-50">
                  <tr>
                    {['User', 'Email', 'Role', 'Department', 'Linked Employee', 'Status', 'Created'].map((h) => (
                      <th key={h} className="whitespace-nowrap px-4 py-3 text-left text-xs font-semibold uppercase text-gray-600">{h}</th>
                    ))}
                    <th className="px-4 py-3 text-right text-xs font-semibold uppercase text-gray-600">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {shown.map((u) => (
                    <tr key={u.user_id} className="hover:bg-gray-50/80" data-testid={`user-row-${u.user_id}`}>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-3">
                          {avatar(u)}
                          <div><p className="font-medium text-gray-900">{u.name || '-'}</p>{u.phone && <p className="text-xs text-gray-500">{u.phone}</p>}</div>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-600">{u.email}</td>
                      <td className="px-4 py-3"><div className="flex flex-wrap gap-1">{roleBadges(u)}</div></td>
                      <td className="px-4 py-3 text-sm text-gray-600">{u.department || '-'}</td>
                      <td className="px-4 py-3 text-sm">{employeeLink(u)}</td>
                      <td className="px-4 py-3">{statusBadge(u)}</td>
                      <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-500">{u.created_at ? new Date(u.created_at).toLocaleDateString('en-IN') : '-'}</td>
                      <td className="px-4 py-3">{actions(u)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Add / edit */}
      <Dialog open={formOpen} onOpenChange={setFormOpen}>
        <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{editing ? 'Edit User' : 'Add New User'}</DialogTitle>
            <DialogDescription>{editing ? 'Update user details, roles and status' : 'Create a login for an employee, client or vendor'}</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSubmit} className="space-y-4">
            {!editing && (
              <div>
                <Label>Link to Employee (optional)</Label>
                <Select value={form.staff_id} onValueChange={linkEmployee}>
                  <SelectTrigger data-testid="select-employee-link"><SelectValue placeholder="Select employee..." /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">-- No employee link --</SelectItem>
                    {staff.filter((s) => s.status === 'active').map((s) => (
                      <SelectItem key={s.staff_id} value={s.staff_id}>{s.employee_code} - {s.name} ({s.designation || s.department})</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
            <div>
              <Label htmlFor="user-name">Full Name *</Label>
              <Input id="user-name" value={form.name} onChange={(e) => set({ name: e.target.value })} required data-testid="user-name-input" />
            </div>
            <div>
              <Label htmlFor="user-email">Email *</Label>
              <Input id="user-email" type="email" value={form.email} onChange={(e) => set({ email: e.target.value })} placeholder="user@company.com" required data-testid="user-email-input" />
              <p className="mt-1 text-xs text-gray-500">They sign in with this email</p>
            </div>
            <div data-testid="user-roles">
              <div className="flex items-center justify-between">
                <Label>Roles *</Label>
                <span className="text-xs text-gray-500" data-testid="roles-count">{form.roles.length} of {MAX_ROLES} selected</span>
              </div>
              <div className="mt-1 rounded-xl border border-input px-3 py-2">
                <div className="grid grid-cols-2 gap-x-3 sm:grid-cols-3">{offered.filter((r) => !SINGLE_ROLES.includes(r.value)).map(roleCheckbox)}</div>
                <p className="mt-2 border-t pt-2 text-xs text-gray-500">Used alone. Ticking one of these clears the others.</p>
                <div className="grid grid-cols-2 gap-x-3 sm:grid-cols-3">{offered.filter((r) => SINGLE_ROLES.includes(r.value)).map(roleCheckbox)}</div>
              </div>
              {rolesLocked && <p className="mt-1 text-xs text-gray-500">Only the Super Admin can change your roles</p>}
              {form.roles.length > 1 && (
                <div className="mt-2" role="radiogroup" aria-label="Main role">
                  <p className="text-xs text-gray-500">They get the menus and permissions of every ticked role. Main role, which decides their home page:</p>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {form.roles.map(roleInfo).map((info) => {
                      const main = info.value === form.roles[0];
                      return (
                        <button
                          key={info.value}
                          type="button"
                          role="radio"
                          aria-checked={main}
                          disabled={rolesLocked}
                          data-testid={`main-role-${info.value}`}
                          onClick={() => setMainRole(info.value)}
                          className={`rounded-full border px-3 py-1 text-xs font-medium ${main ? 'border-primary bg-primary text-primary-foreground' : 'border-input text-gray-600 hover:bg-gray-50'}`}
                        >
                          {info.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
            {!editing && (
              <>
                <div>
                  <Label htmlFor="user-password">Password</Label>
                  <PasswordInput id="user-password" value={form.password} onChange={(password) => set({ password })} testId="user-password-input" />
                  <p className="mt-1 text-xs text-gray-500">Leave empty to email them a link to set their own</p>
                </div>
                <div>
                  <Label htmlFor="user-confirm-password">Confirm Password</Label>
                  <PasswordInput id="user-confirm-password" value={form.confirm_password} onChange={(confirm_password) => set({ confirm_password })} testId="user-confirm-password-input" />
                </div>
              </>
            )}
            <div>
              <Label>Department</Label>
              <Select value={form.department} onValueChange={(department) => set({ department })}>
                <SelectTrigger data-testid="user-department-select"><SelectValue placeholder="Select department" /></SelectTrigger>
                <SelectContent>
                  {[...new Set([...DEPARTMENTS, form.department])].filter(Boolean).map((d) => <SelectItem key={d} value={d}>{d}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label htmlFor="user-phone">Phone</Label>
              <Input id="user-phone" value={form.phone} onChange={(e) => set({ phone: e.target.value })} placeholder="+91 98765 43210" data-testid="user-phone-input" />
            </div>
            {editing && !isSelf && (
              <div className="flex items-center justify-between rounded-xl border border-input px-3 py-2">
                <div>
                  <Label htmlFor="user-active">Active</Label>
                  <p className="text-xs text-gray-500">An inactive user cannot sign in</p>
                </div>
                <Switch id="user-active" checked={form.is_active} onCheckedChange={(is_active) => set({ is_active })} data-testid="user-active-switch" />
              </div>
            )}
            <DialogFooter className="gap-2 sm:gap-0">
              <Button type="button" variant="outline" onClick={() => setFormOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={saving} data-testid="submit-user-btn">{editing ? 'Update' : 'Create'} User</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Password */}
      <Dialog open={!!resetting} onOpenChange={(open) => { if (!open) setResetting(null); }}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle>{resetting?.has_password ? 'Reset Password' : 'Set Password'}</DialogTitle>
            <DialogDescription>{resetting?.name} ({resetting?.email})</DialogDescription>
          </DialogHeader>
          <form onSubmit={handleReset} className="space-y-4">
            <div>
              <Label htmlFor="new-password">New Password</Label>
              <PasswordInput id="new-password" value={newPassword} onChange={setNewPassword} testId="input-new-password" />
              <p className="mt-1 text-xs text-gray-500">
                {resetting?.has_password ? 'The new password signs them out everywhere.' : 'No password yet. Set one so they can sign in with their email and password.'}
              </p>
            </div>
            <DialogFooter className="gap-2 sm:gap-0">
              <Button type="button" variant="outline" onClick={() => setResetting(null)}>Cancel</Button>
              <Button type="submit" disabled={saving} data-testid="confirm-reset-pwd">Save Password</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <AlertDialog open={!!deleting} onOpenChange={(open) => { if (!open) setDeleting(null); }}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete User</AlertDialogTitle>
            <AlertDialogDescription>Are you sure you want to delete "{deleting?.name || deleting?.email}"? This action cannot be undone.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={handleDelete} className="bg-red-600 hover:bg-red-700" data-testid="confirm-delete-user">Delete</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
