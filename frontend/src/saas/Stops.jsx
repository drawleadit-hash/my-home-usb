import { Button } from '@/components/ui/button';
import { BrandMark } from '@/components/BrandMark';
import { useSession } from './session';

/** One plain screen for every "you cannot go on" moment. */
function Stop({ title, children, action }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-canvas px-6 text-center" data-testid="stop-screen">
      <BrandMark className="mb-6 h-12 w-12" />
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      <div className="mt-2 max-w-md text-sm text-muted-foreground">{children}</div>
      {action && <div className="mt-6 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}

export function UnknownCompany() {
  // acme.app.drawlead.com -> app.drawlead.com
  const { protocol, host } = window.location;
  const main = `${protocol}//${host.split('.').slice(1).join('.')}`;
  return (
    <Stop
      title="No company at this address"
      action={<><Button asChild><a href={`${main}/find-company`}>Find my company</a></Button><Button variant="outline" asChild><a href={main}>Go to the main page</a></Button></>}
    >
      Check the spelling of <b className="break-all text-foreground">{host}</b>, or let us email you the right address.
    </Stop>
  );
}

export function Suspended() {
  return <Stop title="This account is suspended">Your data is safe. Please contact Drawlead support to open the account again.</Stop>;
}

export function Locked() {
  const { signOut } = useSession();
  return (
    <Stop title="The company plan has ended" action={<Button variant="outline" onClick={signOut}>Sign out</Button>}>
      Your data is safe. Please ask the owner of your company to renew the plan.
    </Stop>
  );
}

export function Offline() {
  const { refresh } = useSession();
  return (
    <Stop title="Cannot reach the server" action={<Button onClick={refresh}>Try again</Button>}>
      Check your internet connection. This page tries again by itself.
    </Stop>
  );
}

export function NotFound() {
  return (
    <div className="px-6 py-20 text-center" data-testid="not-found">
      <h1 className="text-xl font-semibold">This page is not available</h1>
      <p className="mx-auto mt-1 max-w-md text-sm text-muted-foreground">The address may be wrong, or your login or your company&apos;s plan does not include it.</p>
      <Button asChild variant="outline" className="mt-5"><a href="/">Go to the first page</a></Button>
    </div>
  );
}
