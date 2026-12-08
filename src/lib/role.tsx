import { createContext, useContext } from 'react'
import type { AuthUser } from './authApi'

export const RoleContext = createContext<AuthUser | null>(null)

/** Tooltip on a control only an Admin may use. */
export const DENIED = "Viewers/Members can't do this"

/** Who is signed in and what that allows: Admin runs everything, Member also edits worksheets, Viewer only reads. */
export function useRole() {
  const user = useContext(RoleContext)
  const role = user?.role ?? 'viewer'
  return { user, role, isAdmin: role === 'admin', canEditWorksheet: role !== 'viewer' }
}
