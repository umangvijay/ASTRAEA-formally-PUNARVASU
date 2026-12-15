/** Reconcile a server page without duplicating optimistic submissions. */
export function mergeChatMessages<T extends {
  role: string;
  id?: string;
  submissionId?: string;
}>(current: T[], incoming: T[]): T[] {
  const merged = [...current];
  for (const message of incoming) {
    const index = merged.findIndex((existing) => existing.role === message.role && (
      (!!message.id && existing.id === message.id) ||
      (!!message.submissionId && existing.submissionId === message.submissionId)
    ));
    if (index < 0) merged.push(message);
    else merged[index] = { ...merged[index], ...message };
  }
  return merged;
}

/** Replace the optimistic user turn; do not append it a second time. */
export function finishChatTurn<T extends { role: string; id?: string; submissionId?: string }>(
  history: T[], user: T, assistant?: T,
): T[] {
  return mergeChatMessages(history, assistant ? [user, assistant] : [user]);
}
