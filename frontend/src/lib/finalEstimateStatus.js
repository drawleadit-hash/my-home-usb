const WAITING_LABELS = {
  pending_planning_head_review: 'Pending Planning Head Review',
  rejected_by_planning_head: 'Rejected by Planning Head',
  pending_gm_review: 'Pending GM Approval',
  rejected_by_gm: 'Rejected by GM',
  pending_cre_review: 'Pending CRE Review',
  review_pending: 'Changes Requested by CRE',
  pending_client_review: 'Pending Client Approval',
  feedback_received: 'Changes Requested by Client',
};

// Who an unapproved Final Estimate is really waiting on. "Pending Client Approval"
// is only for one that was sent to the client: the client portal shows no other.
export const finalEstimateWaitingLabel = (status) => WAITING_LABELS[status] || 'Draft · Not sent to client';
