import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { api, dateText, daysText, useAction, useLoad } from '../lib';
import { useSession } from '../session';
import { Confirm, Empty, Field, LEAVE_TONES, leaveDates, Loaded, Page, Panel, Person, Pill, Segments } from '../ui';

const WORDS = { pending: 'Waiting', approved: 'Approved', rejected: 'Not approved', cancelled: 'Cancelled' };

/** Used by HR, by the home page and by managers for their own team. */
export function LeaveRequests({ list, names = {}, onChange, empty, canCancel = false }) {
  const { canEdit } = useSession();
  const [asking, setAsking] = useState(null); // { leave, action }
  const [remarks, setRemarks] = useState('');
  const [run, busy] = useAction();
  if (!list.length) return <Empty title={empty || 'No leave requests'} />;

  const decide = (leave, action, text) => run(async () => {
    if (action === 'cancel') await api.post(`/hr/leave/${leave.leave_id}/cancel`);
    else await api.patch(`/hr/leave/${leave.leave_id}/action`, { action, remarks: text || null });
    setAsking(null);
    setRemarks('');
    await onChange();
  }, { approve: 'Leave approved', reject: 'Leave not approved', cancel: 'Leave cancelled' }[action]);

  return (
    <>
      <ul className="divide-y divide-border">
        {list.map((leave) => (
          <li key={leave.leave_id} className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center" data-testid="leave-row">
            <div className="min-w-0 flex-1">
              <Person name={leave.staff_name} sub={leave.department} />
              <p className="mt-2 text-sm"><b className="font-medium">{names[leave.leave_type] || leave.leave_type}</b>, {leave.is_half_day ? 'half day' : daysText(leave.days)}: {leaveDates(leave, dateText)}</p>
              {leave.reason && <p className="text-sm text-muted-foreground">{leave.reason}</p>}
              {leave.remarks && <p className="text-sm text-muted-foreground">Answer: {leave.remarks}</p>}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {leave.status === 'pending' && canEdit ? (
                <>
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => setAsking({ leave, action: 'reject' })} data-testid="leave-reject">Do not approve</Button>
                  <Button size="sm" disabled={busy} onClick={() => decide(leave, 'approve')} data-testid="leave-approve">Approve</Button>
                </>
              ) : <Pill tone={LEAVE_TONES[leave.status]}>{WORDS[leave.status] || leave.status}</Pill>}
              {canCancel && leave.status === 'approved' && canEdit && <Button size="sm" variant="ghost" onClick={() => setAsking({ leave, action: 'cancel' })}>Cancel leave</Button>}
            </div>
          </li>
        ))}
      </ul>
      <Confirm
        open={!!asking}
        onClose={() => setAsking(null)}
        title={asking?.action === 'cancel' ? 'Cancel this approved leave?' : 'Do not approve this leave?'}
        about={asking?.action === 'cancel' ? 'The days go back to the employee.' : 'The employee gets a message with your answer.'}
        yes={asking?.action === 'cancel' ? 'Cancel leave' : 'Do not approve'}
        danger
        busy={busy}
        onYes={() => decide(asking.leave, asking.action, remarks)}
      >
        {asking?.action === 'reject' && <Field label="Why? (the employee sees this)" htmlFor="remarks"><Textarea id="remarks" rows={2} maxLength={300} value={remarks} onChange={(e) => setRemarks(e.target.value)} /></Field>}
      </Confirm>
    </>
  );
}

export const leaveNames = (rules) => Object.fromEntries(Object.entries(rules?.leave_limits || {}).map(([code, info]) => [code, info.name]));

export default function Leave() {
  const [status, setStatus] = useState('pending');
  const state = useLoad(status === 'all' ? '/hr/leave/requests' : `/hr/leave/requests?status=${status}`);
  const rules = useLoad('/hr/rules');
  return (
    <Page title="Leave" about="The manager or HR approves. Weekly offs and holidays inside a leave are not counted.">
      <div className="space-y-4">
        <Segments className="w-fit max-w-full" items={[['pending', 'Waiting'], ['approved', 'Approved'], ['rejected', 'Not approved'], ['cancelled', 'Cancelled'], ['all', 'All']]} value={status} onChange={setStatus} />
        <Panel flush>
          <Loaded state={state}>
            {(list) => <LeaveRequests list={list} names={leaveNames(rules.data?.rules)} onChange={state.reload} canCancel empty={status === 'pending' ? 'No leave requests are waiting' : 'Nothing here'} />}
          </Loaded>
        </Panel>
      </div>
    </Page>
  );
}
