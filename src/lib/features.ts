// Features switched off for now. Kept in one place so turning one back on is a one-line change.

/**
 * Bots and MCP servers are parked for the multi-tenant rollout: the agent doesn't serve their
 * routes, because their store and secret key are shared by every organisation. Turn this back
 * on only after Bots are made per organisation (design doc, "Bots (parked)").
 */
export const BOTS_ENABLED = false
