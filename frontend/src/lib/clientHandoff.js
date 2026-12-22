import { toast } from 'sonner';

// After a GM approves Additions / Deductions the backend answers
// `client_linked: false` (plus a `warning`) when the project has no client
// portal login: the client can't see the items until CRE creates that access.
export function toastClientHandoff(res, successMsg) {
  if (res?.data?.client_linked === false) {
    toast.warning(res.data.warning || 'The client has no portal login yet, so they cannot see this.', { duration: 10000 });
  } else {
    toast.success(successMsg);
  }
}
