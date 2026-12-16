import { useEffect, useRef, useState } from 'react';
import { Loader2, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { publishBranding, useBranding } from '@/hooks/useBranding';
import { api, useAction, useLoad } from './lib';
import { useSession } from './session';
import { Field, Loaded, Page, Panel } from './ui';

function Logo() {
  const branding = useBranding();
  const { canEdit } = useSession();
  const [run, busy] = useAction();
  const picker = useRef(null);

  const upload = (file) => {
    if (!file) return;
    run(async () => {
      const form = new FormData();
      form.append('file', file);
      publishBranding((await api.post('/admin/branding/upload?slot=logo', form)).data);
    }, 'Logo saved');
  };

  return (
    <Panel title="Logo" about="Shown on the sign-in page, in the menu and on payslips. A PNG with a clear background looks best.">
      <div className="flex flex-wrap items-center gap-5">
        <div className="flex h-24 w-44 items-center justify-center rounded-xl border border-border bg-white p-3">
          {branding.logo_url
            ? <img src={branding.logo_url} alt="Your company logo" className="max-h-full max-w-full object-contain" data-testid="logo-preview" />
            : <span className="text-sm text-ink-500">No logo yet</span>}
        </div>
        <input ref={picker} type="file" accept=".png,.jpg,.jpeg,.webp,.svg" className="hidden" data-testid="logo-file" onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ''; }} />
        <Button variant="outline" onClick={() => picker.current.click()} disabled={busy || !canEdit}>{busy ? <Loader2 className="animate-spin" /> : <Upload />} {branding.logo_url ? 'Change logo' : 'Add a logo'}</Button>
      </div>
    </Panel>
  );
}

function Details({ profile, onSaved }) {
  const { canEdit, refresh } = useSession();
  const branding = useBranding();
  const [form, setForm] = useState(profile);
  const [run, busy] = useAction();
  useEffect(() => setForm(profile), [profile]);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const save = (e) => {
    e.preventDefault();
    run(async () => {
      const { data } = await api.put('/company/profile', { name: form.name, address: form.address, gst_number: form.gst_number });
      onSaved({ ...profile, ...data });
      publishBranding({ ...branding, app_name: data.name });
      await refresh();
    }, 'Company details saved');
  };

  return (
    <Panel title="Name and address" about="Printed on payslips and on your invoices.">
      <form onSubmit={save} className="max-w-xl space-y-4">
        <Field label="Company name" htmlFor="name" required><Input id="name" value={form.name} onChange={set('name')} maxLength={80} required data-testid="company-name-box" /></Field>
        <Field label="Address" htmlFor="address"><Textarea id="address" value={form.address} onChange={set('address')} rows={3} maxLength={400} /></Field>
        <Field label="GST number" htmlFor="gst" hint="Leave empty if your company has none."><Input id="gst" value={form.gst_number} onChange={set('gst_number')} maxLength={15} className="uppercase" /></Field>
        <Field label="Your address on the internet"><p className="text-sm font-medium" data-testid="company-address">{window.location.origin}</p></Field>
        <Button type="submit" disabled={busy || !canEdit} data-testid="save-company">{busy && <Loader2 className="animate-spin" />} Save</Button>
      </form>
    </Panel>
  );
}

export default function Company() {
  const state = useLoad('/company/profile');
  return (
    <Page title="Company details" about="How your company looks to your employees.">
      <Loaded state={state}>
        {(profile) => <div className="space-y-6"><Details profile={profile} onSaved={state.setData} /><Logo /></div>}
      </Loaded>
    </Page>
  );
}
