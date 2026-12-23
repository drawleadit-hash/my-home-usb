/**
 * Client Portal access of one project, for the team (backend/cre/portal.py): invite the client,
 * send the invitation again, copy the link to share on WhatsApp, or take the access away.
 * Put it on the project page: <PortalAccess projectId={project.project_id} />
 */
import { useState } from 'react';
import { Copy, Link2, MailCheck, UserMinus, UserPlus } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Confirm, Field, Loaded, Notice, Panel, Pill } from '@/presale/ui';
import { BusyButton } from '@/presale/kit';
import { api, stampDate, useAction, useLoad, when } from './lib';
import { useSession } from './session';

async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast.success('Link copied'); } catch { toast.error('Could not copy. Please select the link instead.'); }
}

export default function PortalAccess({ projectId }) {
  const { can } = useSession();
  const state = useLoad(can('projects.edit') ? `/projects/${projectId}/portal` : null);
  const [email, setEmail] = useState('');
  const [invite, setInvite] = useState(null); // the last invitation: { invite_url, emailed }
  const [removing, setRemoving] = useState(false);
  const [run, busy] = useAction();
  if (!can('projects.edit')) return null;
  const send = (address) => run(async () => {
    const { data } = await api.post(`/projects/${projectId}/portal`, { email: address });
    setInvite({ invite_url: data.invite_url, emailed: data.emailed });
    await state.reload();
  }, 'Client portal access given');
  const remove = () => run(async () => {
    await api.delete(`/projects/${projectId}/portal`);
    setRemoving(false);
    setInvite(null);
    await state.reload();
  }, 'Access taken away');
  return (
    <Panel title="Client portal" about="The client follows payments, the final estimate and additional costs online, and answers them there." data-testid="portal-access">
      <Loaded state={state}>
        {(data) => (
          <div className="space-y-4">
            {data.has_access ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium">{data.client.name} <span className="font-normal text-muted-foreground">· {data.client.email}</span></p>
                  <p className="text-sm text-muted-foreground">
                    {data.client.activated
                      ? (data.client.last_login_at ? `Last signed in ${when(data.client.last_login_at)}` : 'Has a password, not signed in yet')
                      : `Invited ${stampDate(data.client.invited_at)}, has not chosen a password yet`}
                  </p>
                </div>
                <Pill tone={data.client.activated ? 'good' : 'wait'}>{data.client.activated ? 'Active' : 'Invited'}</Pill>
              </div>
            ) : (
              <form className="flex flex-col gap-3 sm:flex-row sm:items-end" onSubmit={(e) => { e.preventDefault(); send(email || data.email); }}>
                <Field label="Client's email" htmlFor="portal-email" className="flex-1" hint="They sign in with this email.">
                  <Input id="portal-email" type="email" maxLength={200} placeholder={data.email || 'name@example.com'} value={email} onChange={(e) => setEmail(e.target.value)} />
                </Field>
                <BusyButton type="submit" busy={busy} disabled={!email && !data.email} data-testid="portal-invite"><UserPlus /> Give access</BusyButton>
              </form>
            )}
            {invite?.invite_url && (
              <Notice tone={invite.emailed ? 'good' : 'info'} title={invite.emailed ? 'Invitation emailed' : 'Share this link with the client'}>
                <p>{invite.emailed ? 'You can also share the link yourself, for example on WhatsApp.' : 'Email is not set up, so send it yourself, for example on WhatsApp.'} It works for 7 days.</p>
                <div className="mt-2 flex items-center gap-2">
                  <Input readOnly value={invite.invite_url} className="font-mono text-xs" onFocus={(e) => e.target.select()} />
                  <Button variant="outline" size="icon" onClick={() => copy(invite.invite_url)} aria-label="Copy the link"><Copy /></Button>
                </div>
              </Notice>
            )}
            {data.has_access && (
              <div className="flex flex-wrap gap-2">
                {!data.client.activated && <BusyButton variant="outline" size="sm" busy={busy} onClick={() => send(data.client.email)}><MailCheck /> Send the invitation again</BusyButton>}
                <Button variant="outline" size="sm" onClick={() => copy(data.portal_url)}><Link2 /> Copy portal address</Button>
                <Button variant="ghost" size="sm" onClick={() => setRemoving(true)}><UserMinus /> Take access away</Button>
              </div>
            )}
            <Confirm open={removing} onClose={() => setRemoving(false)} onYes={remove} busy={busy} danger yes="Take access away"
              title="Take the client's portal access away?" about="They no longer see this project. Nothing in the project changes, and you can give access again." />
          </div>
        )}
      </Loaded>
    </Panel>
  );
}
