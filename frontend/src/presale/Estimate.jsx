/** The BOQ builder and the cost estimate. Amounts always come from the server. */
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useParams } from 'react-router-dom';
import { ArrowDown, ArrowUp, LibraryBig, Pencil, Plus, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Confirm, Empty, Field, Loaded, Modal, NumberBox, Panel, Table, Warnings } from './ui';
import { cn } from '@/lib/utils';
import { QUALITIES, UNITS, api, count, nameOf, rupees, rupeesExact, showError, useLoad, useSlow } from './lib';
import { SearchBox } from './kit';
import DocFrame, { mayChange, useDraft } from './DocFrame';
import { useSession } from './session';

const ITEM = {
  code: '', description: '', unit: 'sqft', quantity: 0, nos: null, length: null, breadth: null, height: null,
  material_rate: 0, labour_rate: 0, equipment_rate: 0, wastage_pct: 0, rate_override: null, note: '',
};
const SIZES = [['nos', 'Nos'], ['length', 'Length'], ['breadth', 'Breadth'], ['height', 'Height']];
const ZERO = ['quantity', 'material_rate', 'labour_rate', 'equipment_rate', 'wastage_pct'];
const PERCENTS = [['overhead_pct', 'Overheads'], ['contingency_pct', 'Contingency'], ['profit_pct', 'Profit'], ['gst_pct', 'GST']];

let last = 0;
const key = () => { last += 1; return last; };
const newItem = (values = {}) => ({ id: key(), ...Object.fromEntries(Object.keys(ITEM).map((k) => [k, values[k] ?? ITEM[k]])) });
const measured = (item) => SIZES.some(([k]) => item[k] !== null);

function startForm(doc) {
  return {
    title: doc.title, quality: doc.quality, area_sqft: doc.area_sqft, notes: doc.notes,
    ...Object.fromEntries(PERCENTS.map(([k]) => [k, doc[k]])),
    sections: doc.sections.map((s) => ({ id: key(), name: s.name, items: s.items.map(newItem) })),
  };
}

/** What the server gets. For totals while typing, unfinished texts get a stand-in. */
function bodyOf(form, forTotals) {
  const filled = (text, least) => (forTotals && text.trim().length < least ? '--' : text);
  return {
    ...form,
    title: filled(form.title, 2),
    area_sqft: form.area_sqft || 0,
    ...Object.fromEntries(PERCENTS.map(([k]) => [k, form[k] || 0])),
    sections: form.sections.map((s) => ({
      name: filled(s.name, 2),
      items: s.items.map(({ id, ...item }) => ({ ...item, ...Object.fromEntries(ZERO.map((k) => [k, item[k] || 0])), description: filled(item.description, 1) })),
    })),
  };
}

export default function EstimatePage() {
  const { estimateId } = useParams();
  const state = useLoad(`/estimates/${estimateId}`);
  return <Loaded state={state}>{(doc) => <Estimate key={`${doc.estimate_id}:${doc.status}`} doc={doc} reload={state.reload} />}</Loaded>;
}

function Estimate({ doc, reload }) {
  const { can } = useSession();
  const edit = mayChange(doc, can, 'estimates');
  const cost = can('cost.view');
  const { form, set, dirty, text, markSaved } = useDraft(() => startForm(doc));
  const [priced, setPriced] = useState(doc);
  const revision = useRef(doc.revision);
  const [open, setOpen] = useState(null); // the item in the box: [section id, item id]
  const [library, setLibrary] = useState(null); // the section that gets items from the library
  const [remove, setRemove] = useState(null);

  // Amount of each item, found by its id: rows can move while the server is working.
  const amounts = useRef(new Map());
  const keep = useCallback((sections, result) => {
    amounts.current = new Map();
    sections.forEach((s, a) => {
      amounts.current.set(s.id, result.sections[a]);
      s.items.forEach((item, b) => amounts.current.set(item.id, result.sections[a]?.items[b]));
    });
    setPriced(result);
  }, []);
  const first = useRef(true);
  if (first.current) {
    first.current = false;
    form.sections.forEach((s, a) => { amounts.current.set(s.id, doc.sections[a]); s.items.forEach((item, b) => amounts.current.set(item.id, doc.sections[a].items[b])); });
  }

  const slow = useSlow(text, 350);
  useEffect(() => {
    if (!edit || !dirty || slow !== text) return undefined;
    const stop = new AbortController();
    api.post('/estimates/preview', bodyOf(form, true), { params: { project_type: doc.lead.project_type }, signal: stop.signal })
      .then(({ data }) => keep(form.sections, data)).catch((error) => { if (!stop.signal.aborted) showError(error); });
    return () => stop.abort();
  }, [slow]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    const sent = text;
    const { data } = await api.put(`/estimates/${doc.estimate_id}`, { ...bodyOf(form), revision: revision.current });
    revision.current = data.revision;
    markSaved(sent);
    keep(form.sections, data);
  };

  const changeSection = useCallback((id, change) => set('sections', (list) => list.map((s) => (s.id === id ? { ...s, ...(typeof change === 'function' ? change(s) : change) } : s))), [set]);
  const changeItem = useCallback((sectionId, itemId, change) => changeSection(sectionId, (s) => ({ items: s.items.map((i) => (i.id === itemId ? { ...i, ...change } : i)) })), [changeSection]);
  const dropItem = useCallback((sectionId, itemId) => changeSection(sectionId, (s) => ({ items: s.items.filter((i) => i.id !== itemId) })), [changeSection]);
  const move = (index, by) => set('sections', (list) => { const next = [...list]; [next[index], next[index + by]] = [next[index + by], next[index]]; return next; });
  const addBlank = (sectionId) => { const item = newItem(); changeSection(sectionId, (s) => ({ items: [...s.items, item] })); setOpen([sectionId, item.id]); };

  const opened = open && form.sections.find((s) => s.id === open[0])?.items.find((i) => i.id === open[1]);
  const t = priced.totals;
  return (
    <DocFrame
      kind="estimates"
      doc={doc}
      reload={reload}
      dirty={dirty}
      save={save}
      pdfs={cost ? [['BOQ PDF', { kind: 'boq' }], ['Cost PDF', { kind: 'cost' }]] : [['BOQ PDF', { kind: 'boq' }]]}
    >
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-5">
          <Panel>
            <div className="grid gap-4 sm:grid-cols-[2fr_1fr_1fr]">
              <Field label="Title" htmlFor="title"><Input id="title" maxLength={100} disabled={!edit} value={form.title} onChange={(e) => set('title', e.target.value)} /></Field>
              <Field label="Finish" htmlFor="quality"><Choice id="quality" disabled={!edit} value={form.quality} onChange={(v) => set('quality', v)} options={QUALITIES} /></Field>
              <Field label="Area, sqft" htmlFor="area"><NumberBox id="area" disabled={!edit} value={form.area_sqft} onChange={(v) => set('area_sqft', v)} /></Field>
            </div>
          </Panel>

          {form.sections.map((section, index) => (
            <Panel
              key={section.id}
              flush
              data-testid="boq-section"
              title={edit ? <Input aria-label="Section name" value={section.name} maxLength={100} onChange={(e) => changeSection(section.id, { name: e.target.value })} className="h-8 w-56 font-semibold sm:w-72" placeholder="Section name" /> : section.name}
              actions={(
                <>
                  <span className="mr-2 text-sm font-semibold tabular-nums">{rupees(amounts.current.get(section.id)?.amount)}</span>
                  {edit && (
                    <>
                      <Button variant="ghost" size="icon" disabled={!index} onClick={() => move(index, -1)} aria-label="Move section up"><ArrowUp /></Button>
                      <Button variant="ghost" size="icon" disabled={index === form.sections.length - 1} onClick={() => move(index, 1)} aria-label="Move section down"><ArrowDown /></Button>
                      <Button variant="ghost" size="icon" onClick={() => setRemove(section)} aria-label="Remove section"><Trash2 /></Button>
                    </>
                  )}
                </>
              )}
            >
              {section.items.length > 0 && (
                <Table className="[&_td]:px-2.5 [&_td]:py-2 [&_th]:px-2.5">
                  <thead><tr><th className="min-w-[11rem]">Item</th><th>Unit</th><th className="text-right">Quantity</th>{cost && <th className="text-right">Our cost</th>}<th className="text-right">Rate</th><th className="text-right">Amount</th>{edit && <th><span className="sr-only">Actions</span></th>}</tr></thead>
                  <tbody>
                    {section.items.map((item) => <Row key={item.id} sectionId={section.id} item={item} priced={amounts.current.get(item.id)} cost={cost} edit={edit} onChange={changeItem} onOpen={setOpen} onDrop={dropItem} />)}
                  </tbody>
                </Table>
              )}
              {edit && (
                <div className="flex flex-wrap gap-2 border-t border-border px-4 py-3">
                  <Button variant="outline" size="sm" onClick={() => setLibrary(section.id)} data-testid="from-library"><LibraryBig /> Add from the rate library</Button>
                  <Button variant="ghost" size="sm" onClick={() => addBlank(section.id)}><Plus /> Add an empty item</Button>
                </div>
              )}
            </Panel>
          ))}
          {!form.sections.length && <Panel><Empty title="This BOQ is empty">{edit ? 'Add the first section, for example Foundation.' : ''}</Empty></Panel>}
          {edit && <Button variant="outline" onClick={() => set('sections', (list) => [...list, { id: key(), name: `Section ${list.length + 1}`, items: [] }])} data-testid="add-section"><Plus /> Add a section</Button>}
          <Panel title="Notes">{edit ? <Textarea aria-label="Notes" maxLength={4000} value={form.notes} onChange={(e) => set('notes', e.target.value)} /> : <p className="whitespace-pre-wrap text-sm">{form.notes || 'No notes.'}</p>}</Panel>
        </div>

        <div className="space-y-5 xl:sticky xl:top-20">
          <Panel title="Totals" data-testid="totals">
            <dl className="space-y-2 text-sm">
              {cost && (
                <>
                  <Sum name="Material" value={t.material} /><Sum name="Labour" value={t.labour} /><Sum name="Equipment" value={t.equipment} />
                  <Percent id="overhead_pct" name="Overheads" form={form} set={set} edit={edit} value={t.overhead} />
                  <Percent id="contingency_pct" name="Contingency" form={form} set={set} edit={edit} value={t.contingency} />
                  <Sum name="Our cost" value={t.cost_total} strong line />
                  <Percent id="profit_pct" name="Profit" form={form} set={set} edit={edit} value={t.profit} bad={t.profit < 0} />
                </>
              )}
              <Sum name="Price before GST" value={t.subtotal} strong line />
              <Percent id="gst_pct" name="GST" form={form} set={set} edit={edit} value={t.gst} />
              <Sum name="Total" value={t.total} big line />
            </dl>
            <p className="mt-3 text-sm text-muted-foreground">{rupees(t.per_sqft)} per sqft before GST{cost && t.margin_pct !== undefined ? `, margin ${t.margin_pct}%` : ''}</p>
          </Panel>
          {cost && priced.warnings?.length > 0 && <Panel title="Please check"><Warnings items={priced.warnings.slice(0, 12)} />{priced.warnings.length > 12 && <p className="mt-2 text-sm text-muted-foreground">and {priced.warnings.length - 12} more</p>}</Panel>}
        </div>
      </div>

      {opened && <ItemBox item={opened} priced={amounts.current.get(opened.id)} onChange={(change) => changeItem(open[0], open[1], change)} onClose={() => setOpen(null)} />}
      {library && <Library quality={form.quality} onClose={() => setLibrary(null)} onAdd={(rates) => { changeSection(library, (s) => ({ items: [...s.items, ...rates.map(newItem)] })); setLibrary(null); }} />}
      <Confirm open={!!remove} onClose={() => setRemove(null)} danger title={`Remove “${remove?.name}”?`} about={`Its ${remove?.items.length} items are removed too.`} yes="Remove" onYes={() => { set('sections', (list) => list.filter((s) => s.id !== remove.id)); setRemove(null); }} />
    </DocFrame>
  );
}

const Row = memo(({ sectionId, item, priced, cost, edit, onChange, onOpen, onDrop }) => (
  <tr>
    <td>
      {edit
        ? <button type="button" onClick={() => onOpen([sectionId, item.id])} className="text-left underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">{item.description || <span className="text-muted-foreground">No description yet</span>}</button>
        : item.description}
      {(item.note || measured(item)) && <span className="block text-xs text-muted-foreground">{measured(item) && SIZES.filter(([k]) => item[k] !== null).map(([k]) => count(item[k])).join(' x ')}{item.note && measured(item) ? '. ' : ''}{item.note}</span>}
    </td>
    <td className="text-muted-foreground">{item.unit}</td>
    <td className="text-right tabular-nums">
      {edit && !measured(item)
        ? <NumberBox aria-label={`Quantity: ${item.description}`} value={item.quantity} onChange={(quantity) => onChange(sectionId, item.id, { quantity })} className="ml-auto h-8 w-24 text-right" />
        : count(priced?.quantity ?? item.quantity)}
    </td>
    {cost && <td className="whitespace-nowrap text-right tabular-nums text-muted-foreground">{rupees(priced?.cost_amount)}</td>}
    <td className="whitespace-nowrap text-right tabular-nums">{rupeesExact(priced?.rate)}{item.rate_override !== null && cost && <span className="block text-xs text-muted-foreground">typed</span>}</td>
    <td className="whitespace-nowrap text-right font-medium tabular-nums">{rupees(priced?.amount)}</td>
    {edit && (
      <td className="whitespace-nowrap text-right">
        <Button variant="ghost" size="icon" className="h-8 w-8" onClick={() => onOpen([sectionId, item.id])} aria-label={`Change ${item.description}`}><Pencil /></Button>
        <Button variant="ghost" size="icon" className="h-8 w-8" onClick={() => onDrop(sectionId, item.id)} aria-label={`Remove ${item.description}`}><Trash2 /></Button>
      </td>
    )}
  </tr>
));
Row.displayName = 'Row';

const Sum = ({ name, value, strong, big, line }) => (
  <div className={cn('flex items-baseline justify-between gap-3', line && 'border-t border-border pt-2', strong && 'font-semibold', big && 'text-lg font-semibold')}>
    <dt className={strong || big ? '' : 'text-muted-foreground'}>{name}</dt><dd className="tabular-nums">{rupees(value)}</dd>
  </div>
);

function Percent({ id, name, form, set, edit, value, bad }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <dt className="flex items-center gap-1.5 text-muted-foreground"><label htmlFor={id}>{name}</label>{edit ? <NumberBox id={id} value={form[id]} onChange={(v) => set(id, v)} className="h-7 w-14 px-2 text-right" /> : form[id]}%</dt>
      <dd className={cn('tabular-nums', bad && 'font-semibold text-[#B42318] dark:text-[#FDA29B]')}>{rupees(value)}</dd>
    </div>
  );
}

function ItemBox({ item, priced, onChange, onClose }) {
  const box = (k, label, props) => <Field label={label} htmlFor={`i_${k}`} key={k}><NumberBox id={`i_${k}`} value={item[k]} onChange={(v) => onChange({ [k]: v })} {...props} /></Field>;
  return (
    <Modal open wide onClose={onClose} title="Item" footer={<><span className="mr-auto self-center text-sm">Rate {rupeesExact(priced?.rate)}, amount <b>{rupees(priced?.amount)}</b></span><Button onClick={onClose} data-testid="item-done">Done</Button></>}>
      <div className="space-y-4">
        <Field label="Description" htmlFor="i_desc" required><Textarea id="i_desc" rows={2} maxLength={500} autoFocus value={item.description} onChange={(e) => onChange({ description: e.target.value })} /></Field>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Field label="Code" htmlFor="i_code"><Input id="i_code" maxLength={30} value={item.code} onChange={(e) => onChange({ code: e.target.value })} /></Field>
          <Field label="Unit" htmlFor="i_unit"><Choice id="i_unit" value={item.unit} onChange={(unit) => onChange({ unit })} options={UNITS} /></Field>
          {box('quantity', 'Quantity', { disabled: measured(item) })}
        </div>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">{SIZES.map(([k, label]) => box(k, label))}</div>
        <p className="text-sm text-muted-foreground">With measurements, the quantity is worked out from them{measured(item) ? `: ${count(priced?.quantity)} ${item.unit}` : ''}.</p>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {box('material_rate', 'Material rate', { prefix: '₹' })}{box('wastage_pct', 'Wastage, %')}{box('labour_rate', 'Labour rate', { prefix: '₹' })}{box('equipment_rate', 'Equipment rate', { prefix: '₹' })}
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Selling rate" htmlFor="i_override" hint="Empty: cost, overheads and profit are used."><NumberBox id="i_override" prefix="₹" value={item.rate_override} onChange={(v) => onChange({ rate_override: v })} /></Field>
          <Field label="Note" htmlFor="i_note"><Input id="i_note" maxLength={200} value={item.note} onChange={(e) => onChange({ note: e.target.value })} /></Field>
        </div>
      </div>
    </Modal>
  );
}

function Library({ quality, onClose, onAdd }) {
  const [search, setSearch] = useState('');
  const [chosen, setChosen] = useState([]);
  const state = useLoad('/rates', { size: 1000 });
  const rows = useMemo(() => {
    const words = search.toLowerCase().split(/\s+/).filter(Boolean);
    return (state.data?.rows || []).filter((r) => words.every((w) => `${r.code} ${r.description} ${r.category}`.toLowerCase().includes(w)));
  }, [state.data, search]);
  const toggle = (rate) => setChosen((list) => (list.includes(rate) ? list.filter((r) => r !== rate) : [...list, rate]));
  return (
    <Modal open wide onClose={onClose} title="Rate library" about="Choose the items, then type the quantities." footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button disabled={!chosen.length} onClick={() => onAdd(chosen)} data-testid="add-rates">Add {chosen.length || ''} {chosen.length === 1 ? 'item' : 'items'}</Button></>}>
      <SearchBox value={search} onChange={setSearch} placeholder="Code or description" className="sm:w-full" />
      {quality !== 'standard' && <p className="text-sm text-muted-foreground">These are standard rates. Check the material rates for the {nameOf(QUALITIES, quality).toLowerCase()} finish.</p>}
      <div className="max-h-[45vh] overflow-y-auto rounded-xl border border-border">
        <Loaded state={state}>
          {() => (rows.length ? (
            <ul className="divide-y divide-border">
              {rows.map((r) => (
                <li key={r.rate_id}>
                  <label className="flex cursor-pointer items-start gap-3 px-4 py-2.5 text-sm hover:bg-muted/50">
                    <input type="checkbox" className="mt-0.5 h-4 w-4 accent-[hsl(var(--primary))]" checked={chosen.includes(r)} onChange={() => toggle(r)} />
                    <span className="min-w-0 flex-1">{r.description}<span className="block text-xs text-muted-foreground">{r.code}, {r.category}</span></span>
                    <span className="whitespace-nowrap tabular-nums">{rupees(r.material_rate + r.labour_rate + r.equipment_rate)} / {r.unit}</span>
                  </label>
                </li>
              ))}
            </ul>
          ) : <Empty title="No rates match" />)}
        </Loaded>
      </div>
    </Modal>
  );
}
