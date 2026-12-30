import { useState, useEffect } from 'react';
import axios from 'axios';
import { Building2, LogOut, Plus, Users, Shield, Edit, Trash2, Search, Eye, EyeOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { SummaryCard } from '../components/SummaryCard';
import { Badge } from '@/components/ui/badge';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from '@/components/ui/alert-dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { toast } from 'sonner';
import MobileBottomNav from '../components/MobileBottomNav';
import { AppHeader } from '../components/AppHeader';
import { MAX_EXTRA_ROLES, SINGLE_ROLES, hasRole, heldRoles } from '@/lib/roles';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
const API = `${BACKEND_URL}/api`;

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
  { value: 'hr', label: 'HR', color: 'bg-rose-100 text-rose-800', description: 'Staff, attendance & payroll' },
  { value: 'vendor', label: 'Vendor', color: 'bg-gray-100 text-gray-800', description: 'Vendor portal' },
  { value: 'client', label: 'Client', color: 'bg-teal-100 text-teal-800', description: 'Read-only portal' }
];

const STAFF_ROLES = ROLES.filter(r => !SINGLE_ROLES.includes(r.value));
const LONE_ROLES = ROLES.filter(r => SINGLE_ROLES.includes(r.value));
const MAX_ROLES = MAX_EXTRA_ROLES + 1;

const MIN_PASSWORD = 8;

const DEPARTMENTS = [
  'Administration',
  'Finance',
  'Operations',
  'Engineering',
  'Procurement',
  'Planning',
  'Site Management',
  'Other'
];

export default function UserManagement() {
  const [user, setUser] = useState(null);
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingUser, setEditingUser] = useState(null);
  const [searchTerm, setSearchTerm] = useState('');
  const [filterRole, setFilterRole] = useState('all');
  // Card-driven category filter — 'all' | 'admin' | 'staff' | 'client' | 'vendor'
  const [categoryFilter, setCategoryFilter] = useState('all');
  
  const [showPassword, setShowPassword] = useState(false);
  const [formData, setFormData] = useState({
    email: '',
    name: '',
    password: '',
    roles: [], // main role first
    phone: '',
    department: ''
  });

  useEffect(() => {
    fetchData();
  }, []);

  const fetchData = async (showLoader = true) => {
    try {
      if (showLoader) setLoading(true);
      const [userRes, usersRes] = await Promise.all([
        axios.get(`${API}/auth/me`),
        axios.get(`${API}/users`)
      ]);
      setUser(userRes.data);
      setUsers(usersRes.data);
    } catch (error) {
      console.error('Failed to fetch data:', error);
      toast.error('Failed to load users');
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = async () => {
    try {
      await axios.post(`${API}/auth/logout`);
      window.location.href = '/login';
    } catch (error) {
      console.error('Logout failed');
    }
  };

  const handleOpenDialog = (userToEdit = null) => {
    setShowPassword(false);
    if (userToEdit) {
      setEditingUser(userToEdit);
      setFormData({
        email: userToEdit.email,
        name: userToEdit.name,
        password: '',
        roles: heldRoles(userToEdit),
        phone: userToEdit.phone || '',
        department: userToEdit.department || ''
      });
    } else {
      setEditingUser(null);
      setFormData({
        email: '',
        name: '',
        password: '',
        roles: [],
        phone: '',
        department: ''
      });
    }
    setDialogOpen(true);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!formData.roles.length) {
      toast.error('Tick at least one role');
      return;
    }
    if (formData.password && formData.password.length < MIN_PASSWORD) {
      toast.error(`Password must be at least ${MIN_PASSWORD} characters`);
      return;
    }
    const password = formData.password || undefined; // left out: nothing changes
    const [role, ...extra_roles] = formData.roles;
    try {
      if (editingUser) {
        // Update existing user
        await axios.patch(`${API}/users/${editingUser.user_id}`, {
          name: formData.name,
          phone: formData.phone || null,
          role,
          extra_roles,
          department: formData.department || null,
          password
        });
        toast.success(password ? `Password saved. ${formData.name} can sign in with ${editingUser.email}` : 'User updated successfully');
      } else {
        // Invite new user via the invitation system
        const res = await axios.post(`${API}/auth/invite-user`, {
          email: formData.email.toLowerCase(),
          name: formData.name || null,
          role,
          extra_roles,
          password
        });
        if (res.data.password_set) {
          toast.success(`User created. They can sign in with ${res.data.email} and the password you set`);
        } else if (res.data.email_sent) {
          toast.success('Invitation email sent successfully!');
        } else {
          toast.warning('User created but email delivery failed. Please resend the invitation.', { duration: 8000 });
        }
      }
      setDialogOpen(false);
      fetchData(false);
    } catch (error) {
      toast.error(typeof error.response?.data?.detail === 'string' ? error.response.data.detail : 'Failed to save user');
    }
  };

  const handleDelete = async (userId) => {
    try {
      await axios.delete(`${API}/users/${userId}`);
      toast.success('User deleted');
      fetchData(false);
    } catch (error) {
      toast.error(typeof error.response?.data?.detail === 'string' ? error.response.data.detail : 'Failed to delete user');
    }
  };

  // Some roles stand alone: ticking one clears the rest, and ticking any other role clears it.
  const toggleRole = (role, checked) => {
    setFormData(prev => {
      if (!checked) return { ...prev, roles: prev.roles.filter(r => r !== role) };
      if (SINGLE_ROLES.includes(role)) return { ...prev, roles: [role] };
      return { ...prev, roles: [...prev.roles.filter(r => r !== role && !SINGLE_ROLES.includes(r)), role] };
    });
  };

  const setMainRole = (role) => {
    setFormData(prev => ({ ...prev, roles: [role, ...prev.roles.filter(r => r !== role)] }));
  };

  const getRoleInfo = (role) => {
    return ROLES.find(r => r.value === role) || { label: role, color: 'bg-gray-100 text-gray-800' };
  };

  const filteredUsers = users.filter(u => {
    const matchesSearch = u.name?.toLowerCase().includes(searchTerm.toLowerCase()) ||
                          u.email?.toLowerCase().includes(searchTerm.toLowerCase());
    const matchesRole = filterRole === 'all' || hasRole(u, filterRole);
    let matchesCategory = true;
    if (categoryFilter === 'admin') matchesCategory = u.role === 'super_admin';
    else if (categoryFilter === 'staff') matchesCategory = !['client', 'vendor', 'super_admin'].includes(u.role);
    else if (categoryFilter === 'client') matchesCategory = u.role === 'client';
    else if (categoryFilter === 'vendor') matchesCategory = u.role === 'vendor';
    return matchesSearch && matchesRole && matchesCategory;
  });

  if (loading || !user) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="text-lg font-semibold">Loading...</div>
      </div>
    );
  }

  const canManageUsers = user.role === 'super_admin';
  const rolesFull = formData.roles.length >= MAX_ROLES;
  // A role that is not on the list (an app prospect) still shows for the person who holds it.
  const loneRoles = [
    ...LONE_ROLES,
    ...formData.roles.filter(r => !ROLES.some(o => o.value === r)).map(r => ({ value: r, label: r.replace(/_/g, ' ') })),
  ];

  const roleCheckbox = (role) => {
    const checked = formData.roles.includes(role.value);
    const disabled = !checked && rolesFull && !SINGLE_ROLES.includes(role.value);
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

  // Stats
  const adminCount = users.filter(u => u.role === 'super_admin').length;
  const staffCount = users.filter(u => !['client', 'vendor', 'super_admin'].includes(u.role)).length;
  const clientCount = users.filter(u => u.role === 'client').length;
  const vendorCount = users.filter(u => u.role === 'vendor').length;

  return (
    <div className="min-h-screen bg-gray-50">
      <AppHeader user={user} />

      <div className="max-w-7xl mx-auto px-4 py-4 sm:px-6 sm:py-8">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 sm:gap-0 mb-4 sm:mb-8">
          <div>
            <h2 data-testid="users-title" className="text-xl sm:text-3xl font-bold text-gray-900">User Management</h2>
            <p className="text-sm sm:text-base text-gray-600 mt-1">Manage system users and their roles</p>
          </div>
          {canManageUsers && (
            <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
              <DialogTrigger asChild>
                <Button data-testid="add-user-btn" className="gap-2 bg-secondary hover:bg-secondary/90 w-full sm:w-auto" onClick={() => handleOpenDialog()}>
                  <Plus className="h-4 w-4" />Add User
                </Button>
              </DialogTrigger>
              <DialogContent className="max-h-[90vh] max-w-md overflow-y-auto">
                <DialogHeader>
                  <DialogTitle className="text-base sm:text-lg">{editingUser ? 'Edit User' : 'Add New User'}</DialogTitle>
                  <DialogDescription className="text-xs sm:text-sm">
                    {editingUser ? 'Update user details and role' : 'Create a new user account'}
                  </DialogDescription>
                </DialogHeader>
                <form onSubmit={handleSubmit} className="space-y-4">
                  <div>
                    <Label>Email</Label>
                    <Input
                      data-testid="user-email-input"
                      type="email"
                      value={formData.email}
                      onChange={(e) => setFormData({...formData, email: e.target.value})}
                      placeholder="user@example.com"
                      required
                      disabled={editingUser}
                    />
                    {editingUser && (
                      <p className="text-xs text-gray-500 mt-1">Email cannot be changed</p>
                    )}
                  </div>
                  <div>
                    <Label>Full Name *</Label>
                    <Input
                      data-testid="user-name-input"
                      value={formData.name}
                      onChange={(e) => setFormData({...formData, name: e.target.value})}
                      placeholder="John Doe"
                      required
                    />
                  </div>
                  <div>
                    <Label htmlFor="user-password">{editingUser?.has_password ? 'New Password' : 'Password'}</Label>
                    <div className="relative">
                      <Input
                        id="user-password"
                        data-testid="user-password-input"
                        type={showPassword ? 'text' : 'password'}
                        autoComplete="new-password"
                        value={formData.password}
                        onChange={(e) => setFormData({...formData, password: e.target.value})}
                        placeholder={`Min ${MIN_PASSWORD} characters`}
                        className="pr-10"
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword(s => !s)}
                        className="absolute right-2 top-1/2 -translate-y-1/2 p-1 text-gray-500 hover:text-gray-700"
                        aria-label={showPassword ? 'Hide password' : 'Show password'}
                        data-testid="toggle-user-password"
                      >
                        {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                      </button>
                    </div>
                    <p className="text-xs text-gray-500 mt-1" data-testid="user-password-hint">
                      {!editingUser
                        ? 'They sign in with their email and this password. Leave empty to email them a link to set their own.'
                        : editingUser.has_password
                          ? 'Leave empty to keep their current password. A new one signs them out everywhere.'
                          : 'No password yet. Set one so they can sign in with their email and password.'}
                    </p>
                  </div>
                  <div data-testid="user-roles">
                    <div className="flex items-center justify-between">
                      <Label>Roles *</Label>
                      <span className="text-xs text-gray-500" data-testid="roles-count">{formData.roles.length} of {MAX_ROLES} selected</span>
                    </div>
                    <div className="mt-1 rounded-xl border border-input px-3 py-2">
                      <div className="grid grid-cols-2 gap-x-3">{STAFF_ROLES.map(roleCheckbox)}</div>
                      <p className="mt-2 border-t pt-2 text-xs text-gray-500">Used alone. Ticking one of these clears the others.</p>
                      <div className="grid grid-cols-2 gap-x-3">{loneRoles.map(roleCheckbox)}</div>
                    </div>
                    {formData.roles.length > 1 && (
                      <div className="mt-2" role="radiogroup" aria-label="Main role">
                        <p className="text-xs text-gray-500">They get the menus and permissions of every ticked role. Main role, which decides their home page:</p>
                        <div className="mt-1.5 flex flex-wrap gap-1.5">
                          {formData.roles.map(getRoleInfo).map(info => {
                            const main = info.value === formData.roles[0];
                            return (
                              <button
                                key={info.value}
                                type="button"
                                role="radio"
                                aria-checked={main}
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
                  <div>
                    <Label>Department</Label>
                    <Select
                      value={formData.department}
                      onValueChange={(v) => setFormData({...formData, department: v})}
                    >
                      <SelectTrigger data-testid="user-department-select">
                        <SelectValue placeholder="Select department" />
                      </SelectTrigger>
                      <SelectContent>
                        {DEPARTMENTS.map(dept => (
                          <SelectItem key={dept} value={dept}>{dept}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <div>
                    <Label>Phone</Label>
                    <Input
                      data-testid="user-phone-input"
                      value={formData.phone}
                      onChange={(e) => setFormData({...formData, phone: e.target.value})}
                      placeholder="+91 98765 43210"
                    />
                  </div>
                  <div className="flex justify-end gap-2">
                    <Button type="button" variant="outline" onClick={() => setDialogOpen(false)}>Cancel</Button>
                    <Button data-testid="submit-user-btn" type="submit">
                      {editingUser ? 'Update' : 'Create'} User
                    </Button>
                  </div>
                </form>
              </DialogContent>
            </Dialog>
          )}
        </div>

        {/* Stats — clickable filter cards */}
        <div className="grid grid-cols-3 sm:grid-cols-5 gap-2 sm:gap-4 mb-4 sm:mb-8" data-testid="user-stat-cards">
          <SummaryCard compact label="Total" icon={Users} value={users.length} testId="stat-card-total" active={categoryFilter === 'all'} onClick={() => setCategoryFilter('all')} />
          <SummaryCard compact label="Admins" icon={Shield} tone="negative" value={adminCount} testId="stat-card-admins" active={categoryFilter === 'admin'} onClick={() => setCategoryFilter(categoryFilter === 'admin' ? 'all' : 'admin')} />
          <SummaryCard compact label="Staff" tone="positive" value={staffCount} testId="stat-card-staff" active={categoryFilter === 'staff'} onClick={() => setCategoryFilter(categoryFilter === 'staff' ? 'all' : 'staff')} />
          <SummaryCard compact label="Clients" tone="info" value={clientCount} testId="stat-card-clients" className="hidden sm:block" active={categoryFilter === 'client'} onClick={() => setCategoryFilter(categoryFilter === 'client' ? 'all' : 'client')} />
          <SummaryCard compact label="Vendors" tone="violet" value={vendorCount} testId="stat-card-vendors" className="hidden sm:block" active={categoryFilter === 'vendor'} onClick={() => setCategoryFilter(categoryFilter === 'vendor' ? 'all' : 'vendor')} />
        </div>

        {/* Filters */}
        <div className="flex flex-col sm:flex-row gap-2 sm:gap-4 mb-4 sm:mb-6">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
            <Input
              data-testid="search-users"
              placeholder="Search users..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="pl-10"
            />
          </div>
          <Select value={filterRole} onValueChange={setFilterRole}>
            <SelectTrigger data-testid="filter-role" className="w-full sm:w-48">
              <SelectValue placeholder="All Roles" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All Roles</SelectItem>
              {ROLES.map(role => (
                <SelectItem key={role.value} value={role.value}>{role.label}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        {/* Users Table / Cards */}
        <Card>
          <CardHeader className="p-3 sm:p-6">
            <CardTitle className="text-sm sm:text-lg">All Users</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {/* Mobile Card View */}
            <div className="block sm:hidden divide-y divide-gray-200">
              {filteredUsers.length === 0 ? (
                <div className="px-4 py-8 text-center text-gray-500 text-sm">No users found</div>
              ) : (
                filteredUsers.map((u) => {
                  return (
                    <div key={u.user_id} data-testid={`user-card-mobile-${u.user_id}`} className="p-4">
                      <div className="flex items-start justify-between mb-2">
                        <div className="flex items-center gap-3">
                          <div className="h-10 w-10 rounded-full bg-brand-100 flex items-center justify-center flex-shrink-0">
                            <span className="text-brand-800 font-semibold">
                              {u.name?.charAt(0).toUpperCase() || '?'}
                            </span>
                          </div>
                          <div className="min-w-0">
                            <p className="font-medium text-gray-900 truncate">{u.name}</p>
                            <p className="text-xs text-gray-500 truncate">{u.email}</p>
                          </div>
                        </div>
                        {canManageUsers && (
                          <div className="flex items-center gap-1">
                            <Button variant="ghost" size="sm" onClick={() => handleOpenDialog(u)} className="h-8 w-8 p-0">
                              <Edit className="h-4 w-4" />
                            </Button>
                            {u.user_id !== user.user_id && (
                              <AlertDialog>
                                <AlertDialogTrigger asChild>
                                  <Button variant="ghost" size="sm" className="h-8 w-8 p-0 text-red-600">
                                    <Trash2 className="h-4 w-4" />
                                  </Button>
                                </AlertDialogTrigger>
                                <AlertDialogContent>
                                  <AlertDialogHeader>
                                    <AlertDialogTitle>Delete User</AlertDialogTitle>
                                    <AlertDialogDescription>
                                      Are you sure you want to delete "{u.name}"?
                                    </AlertDialogDescription>
                                  </AlertDialogHeader>
                                  <AlertDialogFooter>
                                    <AlertDialogCancel>Cancel</AlertDialogCancel>
                                    <AlertDialogAction onClick={() => handleDelete(u.user_id)} className="bg-red-600">
                                      Delete
                                    </AlertDialogAction>
                                  </AlertDialogFooter>
                                </AlertDialogContent>
                              </AlertDialog>
                            )}
                          </div>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-2 mt-2">
                        {heldRoles(u).map(getRoleInfo).map(info => (
                          <span key={info.label} className={`px-2 py-0.5 rounded-full text-xs font-medium ${info.color}`}>
                            {info.label}
                          </span>
                        ))}
                        {u.department && <span className="text-xs text-gray-500">{u.department}</span>}
                      </div>
                    </div>
                  );
                })
              )}
            </div>
            
            {/* Desktop Table View */}
            <div className="hidden sm:block overflow-x-auto">
              <table className="w-full">
                <thead className="bg-gray-50 border-b border-gray-200">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-semibold text-gray-600 uppercase">User</th>
                    <th className="px-6 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Email</th>
                    <th className="px-6 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Role</th>
                    <th className="px-6 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Department</th>
                    <th className="px-6 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Phone</th>
                    <th className="px-6 py-3 text-left text-xs font-semibold text-gray-600 uppercase">Created</th>
                    {canManageUsers && (
                      <th className="px-6 py-3 text-right text-xs font-semibold text-gray-600 uppercase">Actions</th>
                    )}
                  </tr>
                </thead>
                <tbody className="bg-white divide-y divide-gray-200">
                  {filteredUsers.length === 0 ? (
                    <tr>
                      <td colSpan={canManageUsers ? 7 : 6} className="px-6 py-8 text-center text-gray-500">
                        No users found
                      </td>
                    </tr>
                  ) : (
                    filteredUsers.map((u) => {
                      return (
                        <tr key={u.user_id} data-testid={`user-row-${u.user_id}`} className="hover:bg-gray-50">
                          <td className="px-6 py-4">
                            <div className="flex items-center gap-3">
                              <div className="h-10 w-10 rounded-full bg-brand-100 flex items-center justify-center">
                                <span className="text-brand-800 font-semibold">
                                  {u.name?.charAt(0).toUpperCase() || '?'}
                                </span>
                              </div>
                              <span className="font-medium">{u.name}</span>
                            </div>
                          </td>
                          <td className="px-6 py-4 text-gray-600">{u.email}</td>
                          <td className="px-6 py-4">
                            <div className="flex flex-wrap gap-1">
                              {heldRoles(u).map(getRoleInfo).map(info => (
                                <span key={info.label} className={`px-3 py-1 rounded-full text-xs font-medium whitespace-nowrap ${info.color}`}>
                                  {info.label}
                                </span>
                              ))}
                            </div>
                          </td>
                          <td className="px-6 py-4 text-gray-600">{u.department || '-'}</td>
                          <td className="px-6 py-4 text-gray-600">{u.phone || '-'}</td>
                          <td className="px-6 py-4 text-gray-500 text-sm">
                            {new Date(u.created_at).toLocaleDateString()}
                          </td>
                          {canManageUsers && (
                            <td className="px-6 py-4 text-right">
                              <div className="flex items-center justify-end gap-2">
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => handleOpenDialog(u)}
                                  data-testid={`edit-user-${u.user_id}`}
                                >
                                  <Edit className="h-4 w-4" />
                                </Button>
                                {u.user_id !== user.user_id && (
                                  <AlertDialog>
                                    <AlertDialogTrigger asChild>
                                      <Button
                                        variant="ghost"
                                        size="sm"
                                        className="text-red-600 hover:text-red-700 hover:bg-red-50"
                                        data-testid={`delete-user-${u.user_id}`}
                                      >
                                        <Trash2 className="h-4 w-4" />
                                      </Button>
                                    </AlertDialogTrigger>
                                    <AlertDialogContent>
                                      <AlertDialogHeader>
                                        <AlertDialogTitle>Delete User</AlertDialogTitle>
                                        <AlertDialogDescription>
                                          Are you sure you want to delete "{u.name}"? This action cannot be undone.
                                        </AlertDialogDescription>
                                      </AlertDialogHeader>
                                      <AlertDialogFooter>
                                        <AlertDialogCancel>Cancel</AlertDialogCancel>
                                        <AlertDialogAction
                                          onClick={() => handleDelete(u.user_id)}
                                          className="bg-red-600 hover:bg-red-700"
                                        >
                                          Delete
                                        </AlertDialogAction>
                                      </AlertDialogFooter>
                                    </AlertDialogContent>
                                  </AlertDialog>
                                )}
                              </div>
                            </td>
                          )}
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      </div>
      <MobileBottomNav user={user} />
    </div>
  );
}
