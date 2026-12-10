/** Counts every drawing focus and close; a late reply for an older focus compares against it and drops itself. */
export const focusSequence = { current: 0 }
/** Starts a new focus and returns its number. */
export const nextFocus = () => ++focusSequence.current
