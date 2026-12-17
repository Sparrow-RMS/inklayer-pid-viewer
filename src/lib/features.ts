// Features that can be switched off. Kept in one place so changing one is a one-line change.

/**
 * Bots and MCP servers. Their store and secret key live in each organisation's own folder
 * (worksheets.db_path, jobs_root), so the agent serves their routes for every organisation.
 */
export const BOTS_ENABLED = true

/** New fluid navigation shell (rail, top bar, chat drawer). One-line switch back to the old fixed-width layout. */
export const SHELL_V6 = true

/** Names the few inklayer-react buttons that ship with no accessible name (see revamp-notes/tooltip-gaps.md). Off = they stay unnamed. */
export const ENGINE_A11Y_PATCH = true
