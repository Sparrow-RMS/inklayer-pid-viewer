// What a failed call to the agent says to the user. No imports, so a test can load it on its own.

// What browsers say when fetch() itself fails (Chrome, Firefox, Safari): the request never got an answer.
const NETWORK_DOWN = /failed to fetch|networkerror|load failed|network request failed/i

/**
 * The agent's own message when it answered (it is already customer-safe), or a plain "can't reach"
 * line only for a real network failure. Any other error, a TypeError from the viewer's own code
 * included, shows its message and never blames the connection.
 */
export function agentFailure(err: unknown): string {
  if (err instanceof TypeError && NETWORK_DOWN.test(err.message)) return 'We could not reach the server. Check your connection and try again.'
  const message = err instanceof Error ? err.message : String(err)
  return /[.!?]$/.test(message) ? message : `${message}.`
}
