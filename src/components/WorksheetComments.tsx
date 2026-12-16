import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import {
  createThread,
  deleteComment,
  deleteThread,
  editComment,
  listThreads,
  moveThread,
  replyTo,
  setThreadStatus,
  type AnchorDraft,
  type AnchorKind,
  type Comment,
  type CommentAuthor,
  type Thread,
} from "../lib/commentsApi";
import { buildCommentMessage } from "../lib/commentPrompt";
import type { Deviation } from "../lib/hazopApi";
import { useRole } from "../lib/role";
import { tip } from "../design/tooltipCopy";
import "./WorksheetComments.css";

/** The threads of one node, kept in step with what the server sends back after each change. */
export function useThreads(studyId: string | null, nodeId: string) {
  const [threads, setThreads] = useState<Thread[]>([]);
  const reload = useCallback(() => {
    if (studyId) listThreads(studyId, nodeId).then(setThreads, () => {});
  }, [studyId, nodeId]);
  useEffect(reload, [reload]);
  const upsert = useCallback(
    (t: Thread) =>
      setThreads((prev) =>
        prev.some((x) => x.id === t.id)
          ? prev.map((x) => (x.id === t.id ? t : x))
          : [...prev, t],
      ),
    [],
  );
  const drop = useCallback(
    (id: string) => setThreads((prev) => prev.filter((x) => x.id !== id)),
    [],
  );
  return { threads, reload, upsert, drop };
}
export type Threads = ReturnType<typeof useThreads>;

/** A block someone is about to comment on: `key` is the cell's data-anchor, "kind:id". */
interface Draft {
  key: string;
  field: string;
  quote: string;
  quoteStart: number | null;
  quoteEnd: number | null;
}

interface Ctx {
  at: Record<string, Thread[]>;
  editing: boolean;
  hover: (id: string | null) => void;
  toggle: (id: string) => void;
}
const CommentsContext = createContext<Ctx | null>(null);

const keyOf = (a: { kind: string; itemId: string }) => `${a.kind}:${a.itemId}`;
const parseKey = (key: string) => ({
  kind: key.slice(0, key.indexOf(":")) as AnchorKind,
  itemId: key.slice(key.indexOf(":") + 1),
});
const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
const colorOf = (id: string | null) =>
  id
    ? `hsl(${[...id].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 0) % 360} 55% 45%)`
    : "#6b7280";
const POP_W = 340;

function ago(iso: string) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (!(s >= 60)) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

/** Inline icons, 16px. */
const ICONS: Record<string, string> = {
  check: "M4 12.5l5 5L20 6.5",
  x: "M6 6l12 12M18 6L6 18",
  send: "M12 19V5M5.5 11.5L12 5l6.5 6.5",
  edit: "M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4",
  pin: "M12 21s6-5.6 6-11a6 6 0 10-12 0c0 5.4 6 11 6 11zM12 12.5a2.5 2.5 0 100-5 2.5 2.5 0 000 5z",
  trash: "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M10 11v6M14 11v6",
  comment: "M5 5h14v10H10l-5 4V5z",
};
function Icon({ name }: { name: keyof typeof ICONS | "dots" }) {
  if (name === "dots")
    return (
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        aria-hidden="true"
        fill="currentColor"
      >
        <circle cx="5" cy="12" r="1.8" />
        <circle cx="12" cy="12" r="1.8" />
        <circle cx="19" cy="12" r="1.8" />
      </svg>
    );
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={ICONS[name]} />
    </svg>
  );
}

function Avatar({ user }: { user: CommentAuthor }) {
  return (
    <span className="cm-av" style={{ background: colorOf(user.id) }}>
      {initials(user.name)}
    </span>
  );
}

/** The pins of every open thread whose first anchor is this cell; put it inside a [data-anchor] element. */
export function Pins({ anchor }: { anchor: string }) {
  const ctx = useContext(CommentsContext);
  const list = ctx?.at[anchor];
  if (!ctx || ctx.editing || !list?.length) return null;
  return (
    <span className="cm-pins">
      {list.map((t) => (
        <button
          key={t.id}
          type="button"
          className={`cm-pin ${t.status === "resolved" ? "cm-resolved" : ""}`}
          data-pin={t.id}
          aria-label={`Comment by ${t.comments[0]?.author.name ?? t.createdBy.name}`}
          onMouseEnter={() => ctx.hover(t.id)}
          onMouseLeave={() => ctx.hover(null)}
          onClick={(e) => {
            e.stopPropagation();
            ctx.toggle(t.id);
          }}
        >
          <Avatar user={t.comments[0]?.author ?? t.createdBy} />
        </button>
      ))}
    </span>
  );
}

interface Ctl {
  studyId: string;
  busy: boolean;
  error: string | null;
  run: (fn: () => Promise<void>) => Promise<void>;
  threads: Threads;
}

function CommentView({
  thread,
  comment,
  first,
  ctl,
  onClose,
  onMove,
}: {
  thread: Thread;
  comment: Comment;
  first: boolean;
  ctl: Ctl;
  onClose: () => void;
  onMove: () => void;
}) {
  const { user, isAdmin, canEditWorksheet } = useRole();
  const [menu, setMenu] = useState(false);
  const [draft, setDraft] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [menuPos, setMenuPos] = useState<{ top: number; left: number } | null>(
    null,
  );
  const mine =
    canEditWorksheet &&
    (isAdmin || (comment.author.id !== null && comment.author.id === user?.id));
  const owner =
    canEditWorksheet &&
    (isAdmin ||
      (thread.createdBy.id !== null && thread.createdBy.id === user?.id));
  const save = () =>
    ctl.run(async () => {
      ctl.threads.upsert(await editComment(comment.id, draft!.trim()));
      setDraft(null);
    });
  const remove = () => {
    setMenu(false);
    if (first) setConfirming(true);
    else
      void ctl.run(
        async () =>
          void (await deleteComment(comment.id).then(
            (t) => t && ctl.threads.upsert(t),
          )),
      );
  };
  const removeThread = () => {
    setConfirming(false);
    void ctl.run(async () => {
      await deleteThread(thread.id);
      ctl.threads.drop(thread.id);
      onClose();
    });
  };
  return (
    <div className="cm-comment">
      {confirming &&
        createPortal(
          <div
            className="cm-modal-backdrop"
            onMouseDown={(e) =>
              e.target === e.currentTarget && setConfirming(false)
            }
          >
            <div
              className="cm-modal"
              role="alertdialog"
              aria-modal="true"
              aria-labelledby="cm-del-title"
            >
              <h3 id="cm-del-title">Delete this thread?</h3>
              <p>
                {thread.comments.length > 1
                  ? `This removes the comment and its ${thread.comments.length - 1} repl${thread.comments.length === 2 ? "y" : "ies"}.`
                  : "This removes the comment."}{" "}
                It can't be undone.
              </p>
              <div className="cm-modal-actions">
                <button
                  type="button"
                  autoFocus
                  onClick={() => setConfirming(false)}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="cm-modal-danger"
                  onClick={removeThread}
                >
                  Delete thread
                </button>
              </div>
            </div>
          </div>,
          document.body,
        )}
      <div className="cm-head">
        <Avatar user={comment.author} />
        <strong>{comment.author.name}</strong>
        <span className="cm-time">{ago(comment.createdAt)}</span>
        {comment.editedAt && <span className="cm-time">edited</span>}
        <span className="cm-spacer" />
        {first && canEditWorksheet && (
          <button
            type="button"
            className="cm-icon"
            aria-label={
              thread.status === "open" ? "Resolve thread" : "Reopen thread"
            }
            data-tip={tip(thread.status === "open" ? "comment.resolve" : "comment.reopen")}
            disabled={ctl.busy}
            onClick={() =>
              ctl.run(async () =>
                ctl.threads.upsert(
                  await setThreadStatus(
                    thread.id,
                    thread.status === "open" ? "resolved" : "open",
                  ),
                ),
              )
            }
          >
            <Icon name="check" />
          </button>
        )}
        {(mine || owner) && (
          <span className="cm-menu-wrap">
            <button
              type="button"
              className="cm-icon"
              aria-label="More actions"
              aria-expanded={menu}
              onClick={(e) => {
                const r = e.currentTarget.getBoundingClientRect();
                setMenuPos({
                  top: r.bottom + 4,
                  left: Math.max(8, r.right - 160),
                });
                setMenu(!menu);
              }}
            >
              <Icon name="dots" />
            </button>
            {menu &&
              menuPos &&
              createPortal(
                <>
                  <div
                    className="cm-menu-scrim"
                    onMouseDown={() => setMenu(false)}
                  />
                  <div
                    className="cm-menu cm-menu-fixed"
                    role="menu"
                    style={{ top: menuPos.top, left: menuPos.left }}
                  >
                    {mine && (
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => (setDraft(comment.body), setMenu(false))}
                      >
                        <Icon name="edit" /> Edit
                      </button>
                    )}
                    {first && owner && (
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => (setMenu(false), onMove())}
                      >
                        <Icon name="pin" /> Move pin
                      </button>
                    )}
                    {(first ? owner : mine) && (
                      <button
                        type="button"
                        role="menuitem"
                        className="cm-danger"
                        onClick={remove}
                      >
                        <Icon name="trash" />{" "}
                        {first ? "Delete thread" : "Delete reply"}
                      </button>
                    )}
                  </div>
                </>,
                document.body,
              )}
          </span>
        )}
        {first && (
          <button
            type="button"
            className="cm-icon"
            aria-label="Close thread"
            onClick={onClose}
          >
            <Icon name="x" />
          </button>
        )}
      </div>
      {draft === null ? (
        <p className="cm-body">{comment.body}</p>
      ) : (
        <div className="cm-edit">
          <textarea
            aria-label="Edit comment"
            autoFocus
            rows={2}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          <div className="cm-row">
            <button type="button" onClick={() => setDraft(null)}>
              Cancel
            </button>
            <button
              type="button"
              className="cm-primary"
              disabled={!draft.trim() || ctl.busy}
              onClick={save}
            >
              Save
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function ThreadCard({
  thread,
  style,
  ctl,
  onClose,
  onMove,
}: {
  thread: Thread;
  style: React.CSSProperties;
  ctl: Ctl;
  onClose: () => void;
  onMove: () => void;
}) {
  const { canEditWorksheet } = useRole();
  const [reply, setReply] = useState("");
  const send = () =>
    ctl.run(async () => {
      ctl.threads.upsert(await replyTo(thread.id, reply.trim()));
      setReply("");
    });
  return (
    <div
      className="cm-pop cm-card"
      role="dialog"
      aria-label="Comment thread"
      style={style}
    >
      {thread.comments.map((c, i) => (
        <CommentView
          key={c.id}
          thread={thread}
          comment={c}
          first={i === 0}
          ctl={ctl}
          onClose={onClose}
          onMove={onMove}
        />
      ))}
      {canEditWorksheet && (
        <div className="cm-reply">
          <textarea
            aria-label="Reply"
            placeholder="Add a comment…"
            rows={1}
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            onKeyDown={(e) =>
              e.key === "Enter" &&
              !e.shiftKey &&
              reply.trim() &&
              !ctl.busy &&
              (e.preventDefault(), send())
            }
          />
          <button
            type="button"
            className="cm-icon cm-send"
            aria-label="Send reply"
            disabled={!reply.trim() || ctl.busy}
            onClick={send}
          >
            <Icon name="send" />
          </button>
        </div>
      )}
      {ctl.error && <div className="cm-error">{ctl.error}</div>}
    </div>
  );
}

function Composer({
  drafts,
  labels,
  style,
  ctl,
  agentBusy,
  onPosted,
}: {
  drafts: Draft[];
  labels: Record<string, string>;
  style: React.CSSProperties;
  ctl: Ctl;
  agentBusy: boolean;
  onPosted: (t: Thread, sendToSparrow: boolean, body: string) => void;
}) {
  const { isAdmin } = useRole();
  const [body, setBody] = useState("");
  const [sparrow, setSparrow] = useState(false);
  const post = () => {
    const anchors: AnchorDraft[] = drafts.map((d) => ({
      ...parseKey(d.key),
      field: d.field,
      quote: d.quote,
      quoteStart: d.quoteStart,
      quoteEnd: d.quoteEnd,
    }));
    return ctl.run(async () =>
      onPosted(
        await createThread(ctl.studyId, anchors, body.trim()),
        sparrow,
        body.trim(),
      ),
    );
  };
  return (
    <div
      className="cm-pop cm-composer"
      role="dialog"
      aria-label="New comment"
      style={style}
    >
      <div className="cm-quotes">
        {drafts.map((d) => (
          <div key={d.key} className="cm-quote">
            {labels[d.key] ?? d.key} › “{d.quote}”
          </div>
        ))}
      </div>
      <textarea
        aria-label="Comment"
        placeholder="Add a comment…"
        autoFocus
        rows={2}
        value={body}
        onChange={(e) => setBody(e.target.value)}
        onKeyDown={(e) =>
          e.key === "Enter" &&
          !e.shiftKey &&
          body.trim() &&
          !ctl.busy &&
          (e.preventDefault(), post())
        }
      />
      <span className="cm-chip">@Sparrow</span>
      <div className="cm-foot">
        {isAdmin && (
          <label className="cm-check">
            <input
              type="checkbox"
              checked={sparrow && !agentBusy}
              disabled={agentBusy}
              onChange={(e) => setSparrow(e.target.checked)}
            />{" "}
            Send to Sparrow
            {agentBusy && <span className="cm-time"> (Sparrow is busy)</span>}
          </label>
        )}
        <span className="cm-spacer" />
        <button
          type="button"
          className="cm-icon cm-send"
          aria-label="Post comment"
          disabled={!body.trim() || ctl.busy}
          onClick={post}
        >
          <Icon name="send" />
        </button>
      </div>
      {ctl.error && <div className="cm-error">{ctl.error}</div>}
    </div>
  );
}

/** Where a popover goes: right of the rect, or left if there is no room, kept on screen. */
function place(rect: DOMRect, height = 320): React.CSSProperties {
  const right = rect.right + 8;
  const left =
    right + POP_W > innerWidth - 8 ? Math.max(8, rect.left - POP_W - 8) : right;
  return {
    left,
    top: Math.max(8, Math.min(rect.top - 6, innerHeight - height - 8)),
  };
}

/** The pieces of a block's text a selection or click can quote. */
const blockText = (el: Element) =>
  (el.querySelector(".ws-text") ?? el).textContent?.trim() ?? "";
const fieldOf = (key: string) =>
  key.startsWith("deviations:") ? "deviation" : "text";
const elementOf = (node: Node | null) =>
  node instanceof Element ? node : (node?.parentElement ?? null);

/**
 * The scrolling worksheet table plus everything comments need: it reads clicks and selections
 * inside, shows the pins (via <Pins/> in the cells) and draws the compose / hover / thread popovers.
 */
export function CommentsLayer({
  comments,
  studyId,
  nodeTitle,
  labels,
  deviations,
  onSendToAgent,
  agentBusy = false,
  overlaysSuspended = false,
  children,
}: {
  comments: Threads;
  studyId: string | null;
  nodeTitle: string;
  /** data-anchor -> "1.1 cause", for the quote line and the message to Sparrow. */
  labels: Record<string, string>;
  /** The node's deviations in worksheet order: the commented row is sent to Sparrow with its parents and siblings. */
  deviations: Deviation[];
  onSendToAgent?: (message: string, display: string) => void;
  /** The chat is mid-run: "Send to Sparrow" is off until it finishes (the comment itself still posts). */
  agentBusy?: boolean;
  overlaysSuspended?: boolean;
  children: ReactNode;
}) {
  const { canEditWorksheet } = useRole();
  const scroller = useRef<HTMLDivElement>(null);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [composing, setComposing] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [hoverId, setHoverId] = useState<string | null>(null);
  const [movingId, setMovingId] = useState<string | null>(null);
  const [showResolved, setShowResolved] = useState(false);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [, setTick] = useState(0);
  const { threads } = comments;

  const at = useMemo(() => {
    const map: Record<string, Thread[]> = {};
    for (const t of threads)
      if (t.anchors[0] && (t.status === "open" || showResolved))
        (map[keyOf(t.anchors[0])] ??= []).push(t);
    return map;
  }, [threads, showResolved]);

  const ctl: Ctl = {
    busy,
    error,
    threads: comments,
    studyId: studyId ?? "",
    run: async (fn) => {
      setBusy(true);
      setError(null);
      try {
        await fn();
      } catch (err) {
        setError((err as Error).message);
      } finally {
        setBusy(false);
      }
    },
  };

  const blockOf = (key: string) =>
    scroller.current?.querySelector<HTMLElement>(
      `[data-anchor="${CSS.escape(key)}"]`,
    ) ?? null;
  const pinOf = (id: string) =>
    scroller.current?.querySelector<HTMLElement>(
      `[data-pin="${CSS.escape(id)}"]`,
    ) ?? null;
  const onScreen = (el: Element | null) => {
    if (!el || !scroller.current) return false;
    const r = el.getBoundingClientRect();
    const s = scroller.current.getBoundingClientRect();
    return r.bottom > s.top + 30 && r.top < s.bottom;
  };

  const clearDrafts = () => {
    setDrafts([]);
    setComposing(false);
    setError(null);
  };
  const open = (id: string | null) => {
    setActiveId(id);
    setError(null);
    if (id) clearDrafts();
  };

  /** Scroll or resize: popovers follow their pin, and close once it is out of view. */
  useEffect(() => {
    const el = scroller.current;
    const update = () => {
      setTick((n) => n + 1);
      if (activeId && pinOf(activeId) && !onScreen(pinOf(activeId)))
        setActiveId(null);
      if (drafts.length && !onScreen(blockOf(drafts[drafts.length - 1].key)))
        clearDrafts();
    };
    el?.addEventListener("scroll", update);
    window.addEventListener("resize", update);
    return () => {
      el?.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
    };
  });

  // Resolving the open thread (or hiding resolved ones) takes its pin away, so close its card too.
  const openThread = threads.find((t) => t.id === activeId);
  useEffect(() => {
    if (openThread && openThread.status === "resolved" && !showResolved)
      setActiveId(null);
  }, [openThread, showResolved]);

  /** Esc closes the topmost popover first; only then does it reach the worksheet. */
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || overlaysSuspended || !(movingId || activeId || drafts.length))
        return;
      // Esc inside a cell being edited belongs to the cell (it discards the edit); just drop the pending bubble.
      const focus = document.activeElement;
      if (focus?.closest('.ds-popover[role="menu"]')) return;
      if (
        (focus instanceof HTMLTextAreaElement ||
          focus instanceof HTMLInputElement) &&
        scroller.current?.contains(focus)
      )
        return clearDrafts();
      e.stopPropagation();
      if (movingId) setMovingId(null);
      else if (activeId) setActiveId(null);
      else clearDrafts();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  });

  /** A press outside the table and the popovers drops an unsent draft. */
  useEffect(() => {
    const onDown = (e: PointerEvent) => {
      const t = e.target as Element;
      if (
        drafts.length &&
        !t.closest(".cm-pop, .ds-popover") &&
        !scroller.current?.contains(t)
      )
        clearDrafts();
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  });

  /** Tints the blocks a draft, or the hovered / open thread, points at. */
  useEffect(() => {
    scroller.current
      ?.querySelectorAll("[data-cm]")
      .forEach((el) => el.removeAttribute("data-cm"));
    drafts.forEach((d) => blockOf(d.key)?.setAttribute("data-cm", "draft"));
    threads
      .find((t) => t.id === (activeId ?? hoverId))
      ?.anchors.forEach((a) =>
        blockOf(keyOf(a))?.setAttribute("data-cm", "thread"),
      );
  });

  const draftOf = (block: HTMLElement, override?: Partial<Draft>): Draft => {
    const key = block.dataset.anchor!;
    return {
      key,
      field: fieldOf(key),
      quote: blockText(block),
      quoteStart: null,
      quoteEnd: null,
      ...override,
    };
  };

  const onClickCapture = (e: ReactMouseEvent) => {
    const target = e.target as HTMLElement;
    const block = target.closest<HTMLElement>("[data-anchor]");
    if (target.closest(".cm-pin")) return;
    if (movingId) {
      if (!block) return;
      e.preventDefault();
      e.stopPropagation();
      const { kind, itemId } = parseKey(block.dataset.anchor!);
      const id = movingId;
      setMovingId(null);
      void ctl.run(async () =>
        comments.upsert(await moveThread(id, [{ kind, itemId }])),
      );
      return;
    }
    if (!canEditWorksheet || !block) return;
    const pick = (d: Draft) => {
      setActiveId(null);
      setComposing(false);
      setDrafts([d]);
    };
    // Text selected inside a textarea or input: its own selection range, not window.getSelection().
    if (
      target instanceof HTMLTextAreaElement ||
      target instanceof HTMLInputElement
    ) {
      const { selectionStart: s, selectionEnd: en, value } = target;
      if (target.closest(".ds-ws-meta")) return; // the Parameter box edits the row; it is not the row's text
      if (s !== null && en !== null && s !== en && value.slice(s, en).trim())
        pick(
          draftOf(block, {
            quote: value.slice(s, en),
            quoteStart: s,
            quoteEnd: en,
          }),
        );
      return;
    }
    if (e.ctrlKey || e.shiftKey || e.metaKey) {
      // Adds or removes this block; the click must not start editing the cell.
      e.preventDefault();
      e.stopPropagation();
      setActiveId(null);
      setDrafts((prev) =>
        prev.some((d) => d.key === block.dataset.anchor)
          ? prev.filter((d) => d.key !== block.dataset.anchor)
          : [...prev, draftOf(block)],
      );
      return;
    }
    if (target.closest("button, select, a")) return;
    const sel = window.getSelection();
    if (sel && !sel.isCollapsed && sel.rangeCount && sel.toString().trim()) {
      // Only a selection that stays inside this block counts; it doesn't start editing the cell.
      if (
        elementOf(sel.anchorNode)?.closest("[data-anchor]") === block &&
        elementOf(sel.focusNode)?.closest("[data-anchor]") === block
      ) {
        const range = sel.getRangeAt(0);
        const textEl = block.querySelector(".ws-text") ?? block;
        let quoteStart: number | null = null;
        if (textEl.contains(range.startContainer)) {
          const before = document.createRange();
          before.selectNodeContents(textEl);
          before.setEnd(range.startContainer, range.startOffset);
          quoteStart = before.toString().length;
        }
        e.stopPropagation();
        pick(
          draftOf(block, {
            quote: sel.toString().trim(),
            quoteStart,
            quoteEnd:
              quoteStart === null ? null : quoteStart + range.toString().length,
          }),
        );
        return;
      }
    }
    pick(draftOf(block));
  };

  const posted = (t: Thread, sparrow: boolean, body: string) => {
    comments.upsert(t);
    if (sparrow && onSendToAgent && !agentBusy) {
      const { message, display } = buildCommentMessage({
        nodeTitle,
        deviations,
        labels,
        drafts,
        body,
      });
      onSendToAgent(message, display);
    }
    clearDrafts();
  };

  const ctx: Ctx = {
    at,
    editing,
    hover: setHoverId,
    toggle: (id) => open(activeId === id ? null : id),
  };
  const lastBlock = drafts.length
    ? blockOf(drafts[drafts.length - 1].key)
    : null;
  const draftRect = lastBlock?.getBoundingClientRect();
  const thread = (id: string | null) => threads.find((t) => t.id === id);
  const active = thread(activeId);
  const activePin = active && pinOf(active.id);
  const hover =
    hoverId && hoverId !== activeId && !drafts.length
      ? thread(hoverId)
      : undefined;
  const hoverPin = hover && pinOf(hover.id);
  const resolvedCount = threads.filter((t) => t.status === "resolved").length;

  return (
    <CommentsContext.Provider value={ctx}>
      <div
        ref={scroller}
        className="hazop-table-wrap"
        data-moving={movingId ? "" : undefined}
        onClickCapture={onClickCapture}
        onFocus={(e) => e.target.matches("textarea, input") && setEditing(true)}
        onBlur={(e) => e.target.matches("textarea, input") && setEditing(false)}
      >
        {children}
        {resolvedCount > 0 && (
          <button
            type="button"
            className="cm-toggle"
            aria-pressed={showResolved}
            onClick={() => setShowResolved(!showResolved)}
          >
            {showResolved
              ? "Hide resolved"
              : `Show resolved (${resolvedCount})`}
          </button>
        )}
      </div>
      {createPortal(
        <div hidden={overlaysSuspended}>
          {movingId && (
            <div className="cm-pop cm-hint">
              Click a block to move the pin. Esc cancels.
            </div>
          )}
          {drafts.length > 0 && draftRect && !composing && (
            <button
              type="button"
              className="cm-pop cm-bubble"
              style={{
                left: Math.max(
                  8,
                  Math.min(draftRect.right - 100, innerWidth - 108),
                ),
                top: Math.max(8, draftRect.top - 34),
              }}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => setComposing(true)}
            >
              <Icon name="comment" />{" "}
              {drafts.length > 1 ? `Comment on ${drafts.length}` : "Comment"}
            </button>
          )}
          {drafts.length > 0 && draftRect && composing && (
            <Composer
              drafts={drafts}
              agentBusy={agentBusy}
              labels={labels}
              style={place(draftRect, 280)}
              ctl={ctl}
              onPosted={posted}
            />
          )}
          {hover && hoverPin && !editing && (
            <div
              className="cm-pop cm-preview"
              style={place(hoverPin.getBoundingClientRect(), 120)}
            >
              <div className="cm-head">
                <Avatar user={hover.comments[0].author} />
                <strong>{hover.comments[0].author.name}</strong>
                <span className="cm-time">
                  {ago(hover.comments[0].createdAt)}
                </span>
              </div>
              <p className="cm-body">{hover.comments[0].body}</p>
              {hover.comments.length > 1 && (
                <span className="cm-time">
                  +{hover.comments.length - 1}{" "}
                  {hover.comments.length === 2 ? "reply" : "replies"}
                </span>
              )}
            </div>
          )}
          {active && activePin && !editing && (
            <ThreadCard
              key={active.id}
              thread={active}
              style={place(activePin.getBoundingClientRect(), 360)}
              ctl={ctl}
              onClose={() => setActiveId(null)}
              onMove={() => (setActiveId(null), setMovingId(active.id))}
            />
          )}
        </div>,
        document.body,
      )}
    </CommentsContext.Provider>
  );
}
