import { useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Button } from './ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from './ui/dialog';
import { Input } from './ui/input';
import { Label } from './ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from './ui/select';
import { Textarea } from './ui/textarea';
import { NumericInput } from './NumericInput';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

const EMPTY = { name: '', phone: '', alternative_phone: '', email: '', source: 'other', city: '', sqft: '', notes: '' };

const SOURCES = [['meta', 'Meta'], ['seo', 'SEO'], ['referral', 'Referral'], ['walk_in', 'Walk-in'], ['website', 'Website'], ['other', 'Other']];

/** A lead that comes straight to Sales, without Pre-Sales. It starts in the first Sales stage. */
export default function AddSalesLeadDialog({ open, onOpenChange, onSaved }) {
  const [form, setForm] = useState(EMPTY);
  const [saving, setSaving] = useState(false);
  const field = (key) => ({ value: form[key], onChange: (e) => setForm((f) => ({ ...f, [key]: e.target.value })) });

  const save = async (e) => {
    e.preventDefault();
    const name = form.name.trim();
    if (!name) return toast.error('Enter the customer\'s name');
    if (form.phone.replace(/\D/g, '').length < 10) return toast.error('Enter a phone number with 10 digits');
    setSaving(true);
    try {
      await axios.post(`${API}/crm/leads`, {
        ...form, name, phone: form.phone.trim(), sqft: parseInt(form.sqft, 10) || null, stage_type: 'sales',
      });
      toast.success('Lead added');
      await onSaved(name);
      setForm(EMPTY);
      onOpenChange(false);
    } catch (error) {
      const detail = error.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : 'The lead could not be saved');
    } finally {
      setSaving(false);
    }
    return undefined;
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[90vh]" data-testid="add-sales-lead-dialog">
        <DialogHeader>
          <DialogTitle>Add New Lead</DialogTitle>
          <DialogDescription>A customer who came to Sales directly.</DialogDescription>
        </DialogHeader>
        {/* The tutorial puts its card here (SalesTour.jsx) */}
        <div data-tour="add-lead-form" className="empty:hidden" />
        <form onSubmit={save} className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <Label htmlFor="sl-name">Name *</Label>
              <Input id="sl-name" {...field('name')} required placeholder="Full name" data-testid="sales-lead-name" />
            </div>
            <div>
              <Label htmlFor="sl-phone">Phone *</Label>
              <Input id="sl-phone" type="tel" {...field('phone')} required placeholder="+91 9876543210" data-testid="sales-lead-phone" />
            </div>
            <div>
              <Label htmlFor="sl-alt">Alternative Phone</Label>
              <Input id="sl-alt" type="tel" {...field('alternative_phone')} placeholder="Optional" />
            </div>
            <div>
              <Label htmlFor="sl-email">Email</Label>
              <Input id="sl-email" type="email" {...field('email')} placeholder="email@example.com" />
            </div>
            <div>
              <Label>Source</Label>
              <Select value={form.source} onValueChange={(source) => setForm((f) => ({ ...f, source }))}>
                <SelectTrigger data-testid="sales-lead-source"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {SOURCES.map(([value, label]) => <SelectItem key={value} value={value}>{label}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label htmlFor="sl-city">City</Label>
              <Input id="sl-city" {...field('city')} placeholder="City" />
            </div>
            <div>
              <Label htmlFor="sl-sqft">Square Feet</Label>
              <NumericInput id="sl-sqft" allowDecimal={false} {...field('sqft')} placeholder="1200" />
            </div>
            <div>
              <Label htmlFor="sl-notes">Notes</Label>
              <Textarea id="sl-notes" {...field('notes')} rows={1} className="min-h-[40px]" placeholder="What does the customer want?" />
            </div>
          </div>
          <DialogFooter className="gap-2">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={saving} data-testid="sales-lead-save">{saving ? 'Saving…' : 'Add Lead'}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
