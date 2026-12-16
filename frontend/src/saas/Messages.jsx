import { CheckCheck } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { api, clockText, stampDate, useAction, useLoad } from './lib';
import { Empty, Loaded, Page, Panel } from './ui';

export default function Messages() {
  const state = useLoad('/notifications');
  const [run, busy] = useAction();
  const unread = (state.data || []).filter((n) => !n.read);

  const markAll = () => run(async () => {
    await Promise.all(unread.map((n) => api.patch(`/notifications/${n.notification_id}/read`)));
    await state.reload();
  });

  return (
    <Page title="Messages" actions={unread.length > 0 && <Button variant="outline" onClick={markAll} disabled={busy}><CheckCheck /> Mark all as read</Button>}>
      <Panel flush>
        <Loaded state={state}>
          {(items) => (items.length === 0 ? <Empty title="No messages">Leave requests, approvals and new payslips show up here.</Empty> : (
            <ul className="divide-y divide-border">
              {items.map((n) => (
                <li key={n.notification_id} className="flex items-start gap-3 px-5 py-4">
                  <span className={cn('mt-1.5 h-2 w-2 shrink-0 rounded-full', n.read ? 'bg-transparent' : 'bg-primary')} title={n.read ? undefined : 'New'} />
                  <div className="min-w-0">
                    <p className={cn('text-sm', n.read ? 'text-muted-foreground' : 'font-medium')}>{n.message}</p>
                    <p className="mt-0.5 text-xs text-muted-foreground">{stampDate(n.created_at)}, {clockText(n.created_at)}</p>
                  </div>
                </li>
              ))}
            </ul>
          ))}
        </Loaded>
      </Panel>
    </Page>
  );
}
