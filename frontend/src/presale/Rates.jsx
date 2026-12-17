import { useState } from 'react';
import { Pencil, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Choice, Empty, Field, Loaded, Modal, NumberBox, Page, Panel, Pill, Table } from './ui';
import { UNITS, api, rupees, useAction, useLoad, useSlow } from './lib';
import { BusyButton, Check, Pager, SearchBox } from './kit';

const EMPTY = { code: '', category: '', description: '', unit: 'sqft', material_rate: 0, labour_rate: 0, equipment_rate: 0, wastage_pct: 0, active: true };
const SIZE = 50;

export default function Rates() {
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [all, setAll] = useState(false);
  const [page, setPage] = useState(1);
  const [box, setBox] = useState(null);
  const state = useLoad('/rates', { search: useSlow(search), category, all, page, size: SIZE });
  const pick = (set) => (v) => { set(v); setPage(1); };
  return (
    <Page title="Rate library" about="Your own cost rates. The smart BOQ and new BOQ items use them. Estimates you already made do not change." actions={<Button onClick={() => setBox(EMPTY)} data-testid="add-rate"><Plus /> Add a rate</Button>}>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <SearchBox value={search} onChange={pick(setSearch)} placeholder="Code or description" />
        <Choice aria-label="Category" className="w-auto" value={category} onChange={pick(setCategory)} empty="All categories" options={(state.data?.categories || []).map((c) => [c, c])} />
        <Check checked={all} onChange={pick(setAll)}>Show switched-off rates</Check>
      </div>
      <Panel flush>
        <Loaded state={state}>
          {({ rows, total }) => (rows.length ? (
            <>
              <Table>
                <thead><tr><th>Code</th><th>Description</th><th>Unit</th><th className="text-right">Material</th><th className="text-right">Labour</th><th className="text-right">Equipment</th><th className="text-right">Wastage</th><th className="text-right">Cost</th><th><span className="sr-only">Change</span></th></tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.rate_id} data-testid="rate-row">
                      <td className="whitespace-nowrap font-medium">{r.code}</td>
                      <td className="min-w-[16rem]">{r.description}<span className="block text-xs text-muted-foreground">{r.category}{!r.active && <Pill className="ml-2">Off</Pill>}</span></td>
                      <td>{r.unit}</td>
                      {[r.material_rate, r.labour_rate, r.equipment_rate].map((v, i) => <td key={i} className="text-right tabular-nums">{v ? rupees(v) : '–'}</td>)}
                      <td className="text-right tabular-nums">{r.wastage_pct ? `${r.wastage_pct}%` : '–'}</td>
                      <td className="text-right font-medium tabular-nums">{rupees(r.material_rate * (1 + r.wastage_pct / 100) + r.labour_rate + r.equipment_rate)}</td>
                      <td><Button variant="ghost" size="icon" onClick={() => setBox(r)} aria-label={`Change ${r.code}`}><Pencil /></Button></td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              <Pager page={page} size={SIZE} total={total} onChange={setPage} />
            </>
          ) : <Empty title="No rates match">Try other words.</Empty>)}
        </Loaded>
      </Panel>
      {box && <RateForm rate={box} categories={state.data?.categories || []} onClose={() => setBox(null)} onSaved={() => { setBox(null); state.reload(); }} />}
    </Page>
  );
}

function RateForm({ rate, categories, onClose, onSaved }) {
  const [form, setForm] = useState(Object.fromEntries(Object.keys(EMPTY).map((k) => [k, rate[k]])));
  const [run, busy] = useAction();
  const set = (key) => (value) => setForm((f) => ({ ...f, [key]: value }));
  const save = () => run(async () => {
    const body = { ...form, ...Object.fromEntries(['material_rate', 'labour_rate', 'equipment_rate', 'wastage_pct'].map((k) => [k, form[k] || 0])) };
    if (rate.rate_id) await api.put(`/rates/${rate.rate_id}`, body); else await api.post('/rates', body);
    onSaved();
  }, 'Rate saved');
  const text = (key, label, props) => <Field label={label} htmlFor={key} required className={props.className}><Input id={key} required value={form[key]} onChange={(e) => set(key)(e.target.value)} {...props} className="" /></Field>;
  const number = (key, label, prefix) => <Field label={label} htmlFor={key}><NumberBox id={key} prefix={prefix} value={form[key]} onChange={set(key)} /></Field>;
  return (
    <Modal open wide onClose={onClose} title={rate.rate_id ? `Change ${rate.code}` : 'Add a rate'} footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><BusyButton type="submit" form="rate-form" busy={busy} data-testid="save-rate">Save</BusyButton></>}>
      <form id="rate-form" className="grid gap-4 sm:grid-cols-4" onSubmit={(e) => { e.preventDefault(); save(); }}>
        {text('code', 'Code', { maxLength: 30 })}
        {text('category', 'Category', { maxLength: 100, minLength: 2, list: 'categories', className: 'sm:col-span-2' })}
        <datalist id="categories">{categories.map((c) => <option key={c} value={c} />)}</datalist>
        <Field label="Unit" htmlFor="unit"><Choice id="unit" value={form.unit} onChange={set('unit')} options={UNITS} /></Field>
        {text('description', 'Description', { maxLength: 500, className: 'sm:col-span-4' })}
        {number('material_rate', 'Material', '₹')}{number('wastage_pct', 'Wastage, %')}{number('labour_rate', 'Labour', '₹')}{number('equipment_rate', 'Equipment', '₹')}
        <div className="sm:col-span-4"><Check checked={form.active} onChange={set('active')}>Use this rate in new BOQs</Check></div>
      </form>
    </Modal>
  );
}
