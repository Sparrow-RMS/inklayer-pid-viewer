import { expect, test } from '@playwright/test'
import { agentFailure } from '../src/lib/agentFailure'

const NETWORK = 'We could not reach the server. Check your connection and try again.'

test('only a failed fetch is blamed on the connection', () => {
  for (const message of ['Failed to fetch', 'NetworkError when attempting to fetch resource.', 'Load failed'])
    expect(agentFailure(new TypeError(message))).toBe(NETWORK)
  // The viewer's own bug is not the user's network, and the agent's answer is shown as it came.
  expect(agentFailure(new TypeError("Cannot read properties of undefined (reading 'pages')"))).toBe("Cannot read properties of undefined (reading 'pages').")
  expect(agentFailure(new Error('The AI service is busy right now. Please try again in a few minutes.'))).toBe('The AI service is busy right now. Please try again in a few minutes.')
  expect(agentFailure(new Error('Failed to fetch'))).not.toBe(NETWORK)
})
