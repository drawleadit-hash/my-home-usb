/** Around every estimate, proposal and quotation: state, versions, approval, sending and PDF. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowLeft, Check, Download, FilePlus2, Save, Send, Undo2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Choice, Field, Modal, Notice, Page, Panel } from './ui';
import { DOC_STATUS, api, dayOnly, download, rupees, useAction, when } from './lib';
import { BusyButton, DocPill } from './kit';
import { DOCS } from './LeadDocs';
import { useSession } from './session';

const LEAVE = 'You have changes that are not saved. Leave without saving?';

/** The form of a draft, and whether it has changes that are not saved yet. */
export function useDraft(start) {
  const [form, setForm] = useState(start);
  const [saved, setSaved] = useState(() => JSON.stringify(form));
  const text = JSON.stringify(form);
  const dirty = text !== saved;
  const live = useRef(dirty);
  live.current = dirty;
  useEffect(() => {
    const closing = (e) => { if (live.current) { e.preventDefault(); e.returnValue = ''; } };
    const going = (e) => {
      const link = e.target.closest?.('a[href]');
      if (live.current && link && !link.target && !link.download && !window.confirm(LEAVE)) { e.preventDefault(); e.stopPropagation(); }
    };
    window.addEventListener('beforeunload', closing);
    document.addEventListener('click', going, true);
    return () => { window.removeEventListener('beforeunload', closing); document.removeEventListener('click', going, true); };
  }, []);
  const set = useCallback((key, value) => setForm((f) => ({ ...f, [key]: typeof value === 'function' ? value(f[key]) : value })), []);
  return { form, setForm, set, dirty, text, markSaved: setSaved };
}

export const mayChange = (doc, can, kind) => doc.status === 'draft' && can(DOCS[kind].edit) && !doc.lead.archived && !['won', 'lost'].includes(doc.lead.stage);

/**
 * `save` saves the draft and throws when that fails. `pdfs`: [label, params] pairs.
 * The page itself is the children.
 */
export default function DocFrame({ kind, doc, reload, dirty = false, save, pdfs = [['PDF', {}]], extra, warnings, blocked, children }) {
  const { can } = useSession();
  const go = useNavigate();
  const [box, setBox] = useState('');
  const [run, busy] = useAction();
  const { id, name, edit, total } = DOCS[kind];
  const url = `/${kind}/${doc[id]}`;
  const word = name.toLowerCase();
  const open = !doc.lead.archived && !['won', 'lost'].includes(doc.lead.stage);
  const editor = can(edit) && open;
  const draft = doc.status === 'draft';
  const approver = can(`${edit.split('.')[0]}.approve`) && open && doc.status === 'submitted';
  const step = (path, body, text) => run(async () => { await api.post(`${url}/${path}`, body); setBox(''); await reload(); }, text);
  const busySave = () => run(save, 'Saved');
  const submit = () => run(async () => { if (dirty) await save(); await api.post(`${url}/submit`); await reload(); }, 'Sent for approval');
  const version = () => run(async () => { const { data } = await api.post(`${url}/version`); go(`/${kind}/${data[id]}`); }, 'New version started');
  const pdf = (params) => run(async () => { if (dirty && draft && editor) await save(); await download(`${url}/pdf`, params); });

  return (
    <Page
      className="max-w-7xl"
      title={`${name} ${doc.number} v${doc.version}`}
      about={(
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Link to={`/leads/${doc.lead_id}?tab=${kind}`} className="inline-flex items-center gap-1 underline-offset-4 hover:underline"><ArrowLeft className="h-3.5 w-3.5" /> {doc.lead.name}</Link>
          <DocPill status={doc.status} expired={doc.expired} />{dirty && <span>Not saved yet</span>}
        </span>
      )}
      actions={(
        <>
          {doc.versions.length > 1 && <Choice aria-label="Version" className="w-auto" value={doc[id]} onChange={(v) => go(`/${kind}/${v}`)} disabled={dirty} options={doc.versions.map((v) => [v[id], `v${v.version}: ${DOC_STATUS[v.status][0]}`])} />}
          {extra}
          {pdfs.map(([label, params]) => <Button key={label} variant="outline" disabled={busy} onClick={() => pdf(params)} data-testid={`pdf-${params.kind || 'main'}`}><Download /> {label}</Button>)}
          {editor && draft && <Button variant="outline" disabled={busy || !dirty} onClick={busySave} data-testid="save-doc"><Save /> Save</Button>}
          {editor && draft && <BusyButton busy={busy} onClick={submit} data-testid="submit-doc">Send for approval</BusyButton>}
          {approver && <Button variant="outline" disabled={busy} onClick={() => setBox('back')} data-testid="send-back"><Undo2 /> Send back</Button>}
          {approver && <Button disabled={busy || !!blocked} onClick={() => setBox('approve')} data-testid="approve"><Check /> Approve</Button>}
          {editor && !draft && doc.status !== 'submitted' && <Button variant="outline" disabled={busy} onClick={version} data-testid="new-version"><FilePlus2 /> New version</Button>}
          {editor && kind !== 'estimates' && doc.status === 'approved' && <Button disabled={busy || doc.expired} onClick={() => setBox('sent')} data-testid="mark-sent"><Send /> Mark as sent</Button>}
          {editor && kind !== 'estimates' && doc.status === 'sent' && <Button disabled={busy} onClick={() => setBox('answer')} data-testid="customer-answer">Customer answered</Button>}
        </>
      )}
    >
      <div className="space-y-5">
        {draft && doc.review_note && <Notice tone="wait" title="Sent back for changes">{doc.review_note}</Notice>}
        {doc.status === 'submitted' && (blocked && approver ? <Notice tone="wait">{blocked}</Notice>
          : <Notice tone={approver ? 'wait' : 'info'}>{doc.submitted_by_name} sent this for approval. {approver ? 'Check it, then approve it or send it back.' : 'It can be changed again only if it is sent back.'}</Notice>)}
        {doc.expired && <Notice tone="wait">The valid-until date has passed. Make a new version with a new date.</Notice>}
        {doc.customer_note && <Notice tone={doc.status === 'rejected' ? 'bad' : 'info'} title="The customer said">{doc.customer_note}</Notice>}
        {warnings}
        {children}
        {doc.history.length > 0 && (
          <Panel title="History">
            <ol className="space-y-3 text-sm">
              {[...doc.history].reverse().map((h) => (
                <li key={h.at} className="flex flex-wrap items-baseline gap-x-3">
                  <span className="font-medium">{h.status === 'draft' ? 'Sent back' : DOC_STATUS[h.status]?.[0]}</span><span className="text-muted-foreground" title={when(h.at)}>{h.by}, {dayOnly(h.at)}</span>{h.note && <span className="w-full whitespace-pre-wrap">{h.note}</span>}
                </li>
              ))}
            </ol>
          </Panel>
        )}
      </div>

      {box === 'approve' && <NoteBox title={`Approve this ${word}?`} about={`Total ${rupees(total(doc))}. After this it cannot be changed, only a new version can be made.`} yes="Approve" busy={busy} onClose={() => setBox('')} onYes={(note) => step('decision', { approve: true, note }, 'Approved')} />}
      {box === 'back' && <NoteBox title="Send back for changes" yes="Send back" label="What must be changed?" must busy={busy} onClose={() => setBox('')} onYes={(note) => step('decision', { approve: false, note }, 'Sent back')} />}
      {box === 'sent' && (
        <NoteBox
          title="Mark as sent"
          about="Download the PDF and send it to the customer yourself. This step records when and how it was sent."
          yes="Mark as sent"
          busy={busy}
          onClose={() => setBox('')}
          pick={['How was it sent?', [['whatsapp', 'WhatsApp'], ['email', 'Email'], ['in_person', 'In person'], ['courier', 'Courier']]]}
          onYes={(note, channel) => step('sent', { channel, note }, 'Marked as sent')}
        />
      )}
      {box === 'answer' && (
        <NoteBox title="What did the customer answer?" yes="Save" busy={busy} onClose={() => setBox('')} pick={['Answer', [['yes', 'They agree'], ['no', 'They refuse']]]} onYes={(note, answer) => step('answer', { accepted: answer === 'yes', note }, 'Saved')} />
      )}
    </Page>
  );
}

function NoteBox({ title, about, yes, label = 'Notes', must, busy, pick, onClose, onYes }) {
  const [note, setNote] = useState('');
  const [value, setValue] = useState(pick?.[1][0][0]);
  return (
    <Modal open onClose={onClose} title={title} about={about} footer={<><Button variant="outline" onClick={onClose}>Cancel</Button><BusyButton type="submit" form="note-form" busy={busy} disabled={must && !note.trim()} data-testid="note-yes">{yes}</BusyButton></>}>
      <form id="note-form" className="space-y-4" onSubmit={(e) => { e.preventDefault(); onYes(note, value); }}>
        {pick && <Field label={pick[0]} htmlFor="note_pick"><Choice id="note_pick" value={value} onChange={setValue} options={pick[1]} /></Field>}
        <Field label={label} htmlFor="note_text" required={must}><Textarea id="note_text" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
      </form>
    </Modal>
  );
}
