import { useEffect, useId, useRef, useState, type ReactNode, type Ref } from "react";
import { Pencil } from "lucide-react";
import { Popover, TextInput } from "@mantine/core";
import { useInsideGridCell } from "../datagrid/cellContainment";
import { EmptyFieldLabel } from "./EmptyFieldLabel";
import { purple, radius, semantic, slate } from "../tokens";

export interface EditorRenderProps {
  value: string;
  onChange: (next: string) => void;
  autoFocus: boolean;
  onKeyDown: (e: React.KeyboardEvent) => void;
  onBlur: () => void;
  /** Commits an explicit value immediately — for editors like Select
   * where "the user picked an option" IS the confirm action, not
   * something that should wait for a separate Enter/blur. Takes the
   * value directly rather than reading state, since a same-tick
   * onChange(v) + onCommit() pair would otherwise close over the draft
   * value from before the update (React state updates aren't
   * synchronous). */
  onCommit: (value: string) => void;
}

interface InlineEditFieldBaseProps {
  /** Formatted display value shown outside edit mode. */
  value: string;
  isEmpty?: boolean;
  /** Shown when `isEmpty` — translated by the caller (KAN-422). */
  emptyLabel: string;
  /** KAN-1113 — the value's accessible name as a button: the field and the
   * verb, «Kilometerstand bearbeiten», in the UI language (the app's
   * `common.editField`). The value itself is its description. */
  editLabel: string;
  /** ADR-220 (KAN-805) — drawn instead of the italic `emptyLabel` when
   * `isEmpty`, for a caller whose empty state carries meaning and must not
   * look like an empty field: the settings screen's «not set» badge and a
   * location's inherited value. Without it, empty reads as an empty field. */
  emptyDisplay?: ReactNode;
  /** KAN-923 (Anto, 2026-12-08, option 1) — an empty editable value shows
   * its action instead of a blank: «Preis erfassen». Translated by the
   * caller; without it, empty reads as `emptyLabel` (beside the pencil). */
  emptyAction?: string;
  /** Raw value seeded into the editor; defaults to `value`. */
  editValue?: string;
  /** Persists the new value — throw to reject the edit. Given the actual
   * PATCH/version/If-Match details are entity-specific, this is the
   * caller's job; this component only owns the show/edit toggle and the
   * optimistic-then-rollback UI around it. */
  onSave: (raw: string) => Promise<void>;
  /** KAN-473 — the sentence shown for whatever `onSave` threw, in the UI
   * language. The kit never shows a caught error's own `message` (an
   * ApiError's is the API's English text, for logs) and ships no wording of
   * its own (`.claude/rules/ui-i18n-kit.md`), so every caller says it — the app's
   * `useInlineEditRefusal()`. */
  describeError: (err: unknown) => string;
  renderEditor?: (props: EditorRenderProps) => ReactNode;
  disabled?: boolean;
  /** True when the thrown error was a version conflict (a stale If-Match
   * 409) — adds a reload affordance beside the error, per FR-05 /
   * "optimistic update with rollback on 409, which offers a reload". */
  isConflict?: (err: unknown) => boolean;
}

/** A reload affordance comes with its label, so no caller can render it in
 * English by omission. */
type InlineEditFieldReloadProps =
  | { onReload: () => void; reloadLabel: string }
  | { onReload?: undefined; reloadLabel?: undefined };

export type InlineEditFieldProps = InlineEditFieldBaseProps & InlineEditFieldReloadProps;

/**
 * § UI/UX Core Principles — Detail Screens: "Editing is inline, not
 * modal. An editable value always shows a small pencil, at rest, not only
 * on hover (KAN-923, amending the hover-only affordance); click to edit in
 * place; Enter saves, Esc cancels. Optimistic update with rollback on 409,
 * which offers a reload (FR-05)."
 *
 * Blur also saves (not just Enter) — inline editors that discard on
 * blur read as data loss the moment focus moves; Esc is the explicit,
 * discoverable way to discard instead.
 */
export function InlineEditField({
  value,
  isEmpty,
  emptyLabel,
  editLabel,
  emptyDisplay,
  emptyAction,
  editValue,
  onSave,
  describeError,
  renderEditor,
  disabled,
  isConflict,
  onReload,
  reloadLabel,
}: InlineEditFieldProps) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraftState] = useState("");
  // The draft as of now: a date field hands its day over on the very Enter or blur that saves it
  // (KAN-1045), before this component renders again.
  const draftRef = useRef("");
  const setDraft = (next: string) => {
    draftRef.current = next;
    setDraftState(next);
  };
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<{ text: string; conflict: boolean } | null>(null);
  const committingRef = useRef(false);
  // KAN-710 — inside a DataGrid cell the line below the editor is clipped.
  const insideGridCell = useInsideGridCell();
  const popoverRef = useRef<HTMLDivElement>(null);
  const wrapperRef = useRef<HTMLDivElement>(null);
  const reloadRef = useRef<HTMLButtonElement>(null);
  const editorBoxRef = useRef<HTMLDivElement>(null);
  // The editor field focus left for «reload», so Shift+Tab returns to it.
  const leftFieldRef = useRef<HTMLElement | null>(null);
  const refusalTextId = useId();
  // KAN-1113: an edit ended with Enter or Esc gives the focus back to the
  // value it was opened from; one ended by moving away (a blur) leaves it
  // where the user put it.
  const displayRef = useRef<HTMLSpanElement>(null);
  const focusBackRef = useRef(false);
  useEffect(() => {
    if (!editing && focusBackRef.current) {
      focusBackRef.current = false;
      displayRef.current?.focus();
    }
  }, [editing]);

  const startEdit = () => {
    if (disabled) return;
    committingRef.current = false; // an Esc before left it set, so its own blur saves nothing
    setDraft(editValue ?? value);
    setError(null);
    setEditing(true);
  };

  const cancel = () => {
    committingRef.current = true;
    focusBackRef.current = true;
    setEditing(false);
  };

  const commit = async (overrideValue?: string, focusBack = false) => {
    if (committingRef.current) return;
    // KAN-1718: a pasted text the field refused is not in the draft. Saving now would end the edit
    // with the old value, and the refusal with it; a value picked explicitly is the user's.
    if (overrideValue === undefined && wrapperRef.current?.querySelector("[data-refused-entry]")) return;
    committingRef.current = true;
    const raw = overrideValue ?? draftRef.current;
    setSaving(true);
    try {
      await onSave(raw);
      focusBackRef.current = focusBack;
      setEditing(false);
      setError(null);
    } catch (err) {
      setError({ text: describeError(err), conflict: isConflict?.(err) ?? false });
      // Stay in edit mode so the value (and the error) remain visible —
      // silently reverting would throw away what the user just typed.
      setEditing(true);
    } finally {
      setSaving(false);
      committingRef.current = false;
    }
  };

  if (editing) {
    const editorProps: EditorRenderProps = {
      value: draft,
      onChange: setDraft,
      autoFocus: true,
      onKeyDown: (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          void commit(undefined, true);
        } else if (e.key === "Escape") {
          e.preventDefault();
          cancel();
        }
      },
      onBlur: () => {
        // A blur caused by commit()'s own setEditing(false) shouldn't
        // re-trigger a save.
        if (!committingRef.current) void commit();
      },
      onCommit: (v) => void commit(v),
    };
    const editor = renderEditor ? (
      renderEditor(editorProps)
    ) : (
      <TextInput
        size="xs"
        value={editorProps.value}
        onChange={(e) => editorProps.onChange(e.currentTarget.value)}
        autoFocus
        disabled={saving}
      />
    );
    const refusal = error && (
      <div
        role="alert"
        style={{
          fontSize: 12,
          color: semantic.destructive.text,
          marginTop: insideGridCell ? 0 : 4,
          display: "flex",
          gap: 6,
          alignItems: "center",
          flexWrap: "wrap",
        }}
      >
        <span id={refusalTextId}>{error.text}</span>
        {error.conflict && onReload && (
          <button
            ref={reloadRef}
            type="button"
            // In the popover the button sits outside the editor's wrapper (a
            // portal): pressing it must not blur the editor, whose blur
            // would save the refused value again before the reload.
            onMouseDown={(e) => e.preventDefault()}
            onClick={onReload}
            style={{ border: "none", background: "none", color: purple[6], cursor: "pointer", fontWeight: 600, padding: 0, whiteSpace: "nowrap" }}
          >
            {reloadLabel}
          </button>
        )}
      </div>
    );
    return (
      <div
        ref={wrapperRef}
        style={{ textAlign: "left" }}
        // Belt-and-suspenders on top of editorProps.onKeyDown/onBlur:
        // custom renderEditor implementations (e.g. a compound editor with
        // more than one input) can easily forget to wire those through to
        // every inner control. Enter/Escape/blur bubble up to this
        // wrapper regardless, so commit/cancel always fires. contains()
        // guards against firing a spurious commit when focus just moves
        // between two inputs inside the same custom editor.
        //
        // KAN-710: React events bubble out of a portal to this wrapper, so
        // the grid-cell popover counts as part of the editor: Enter on its
        // «reload» is the button's own, focus moving into it is no blur,
        // and Tab from the editor reaches it (the portal sits at the end of
        // the page, outside the tab order beside the editor).
        onKeyDown={(e) => {
          const inPopover = popoverRef.current?.contains(e.target as Node) ?? false;
          if (e.key === "Enter") {
            if (inPopover) return;
            e.preventDefault();
            void commit(undefined, true);
          } else if (e.key === "Escape") {
            e.preventDefault();
            cancel();
          } else if (e.key === "Tab" && !e.shiftKey && !inPopover && insideGridCell && reloadRef.current) {
            // Only from the editor's last field: Tab between the fields of
            // a compound editor stays the browser's.
            const fields = editorFields(editorBoxRef.current);
            if (fields.length > 0 && fields[fields.length - 1] !== e.target) return;
            e.preventDefault();
            leftFieldRef.current = e.target as HTMLElement;
            reloadRef.current.focus();
          } else if (e.key === "Tab" && e.shiftKey && inPopover) {
            // Back from «reload» to the field it was reached from, not to
            // whatever precedes the portal at the end of the page (which
            // would blur-save).
            const fields = editorFields(editorBoxRef.current);
            const back = leftFieldRef.current && fields.includes(leftFieldRef.current) ? leftFieldRef.current : fields[fields.length - 1];
            if (back) {
              e.preventDefault();
              back.focus();
            }
          }
        }}
        onBlur={(e) => {
          if (committingRef.current) return;
          const next = e.relatedTarget as Node | null;
          if (next && (e.currentTarget.contains(next) || popoverRef.current?.contains(next))) return;
          void commit();
        }}
      >
        {insideGridCell ? (
          // KAN-710 (ADR-164): a grid cell clips everything below its one
          // line, so there the refusal and «reload» open in a popover
          // anchored to the editor, in a portal above the grid. Opened only
          // while there is a refusal; focus stays in the editor.
          <Popover
            opened={error != null}
            position="bottom-start"
            withinPortal
            withArrow
            shadow="md"
            trapFocus={false}
            returnFocus={false}
            closeOnEscape={false}
            closeOnClickOutside={false}
          >
            <Popover.Target>
              <div ref={editorBoxRef}>{editor}</div>
            </Popover.Target>
            <Popover.Dropdown ref={popoverRef} aria-labelledby={refusalTextId} p={6} style={{ maxWidth: 360, whiteSpace: "normal" }}>
              {error && refusal}
            </Popover.Dropdown>
          </Popover>
        ) : (
          <>
            {editor}
            {error && refusal}
          </>
        )}
      </div>
    );
  }

  return (
    <InlineEditDisplay
      ref={displayRef}
      isEmpty={isEmpty}
      emptyLabel={emptyLabel}
      editLabel={editLabel}
      emptyDisplay={emptyDisplay}
      emptyAction={emptyAction}
      disabled={disabled}
      onStartEdit={startEdit}
    >
      {value}
    </InlineEditDisplay>
  );
}

export interface InlineEditDisplayProps {
  /** The value as shown outside edit mode. */
  children: ReactNode;
  isEmpty?: boolean;
  /** Shown when `isEmpty` — translated by the caller. */
  emptyLabel: string;
  /** KAN-1113 — the accessible name as a button, «Kilometerstand
   * bearbeiten», translated by the caller (`common.editField`). */
  editLabel: string;
  /** Takes the focus back when an edit ends with Enter or Esc. */
  ref?: Ref<HTMLSpanElement>;
  /** ADR-220 — drawn instead of `emptyLabel` when `isEmpty`. */
  emptyDisplay?: ReactNode;
  /** KAN-923 — the action an empty editable value shows («Preis erfassen»). */
  emptyAction?: string;
  disabled?: boolean;
  onStartEdit: () => void;
}

/**
 * KAN-923 (Anto, 2026-12-08, option 1) — how an editable value looks at
 * rest: the value, or its empty action, and a small pencil that is always
 * there (hover only strengthens it); a disabled value shows neither. The one
 * look of every inline editable value: `InlineEditField` renders it, and an
 * editor of its own (a contact's address) renders it too, so no screen draws
 * its own affordance.
 */
export function InlineEditDisplay({
  children,
  isEmpty,
  emptyLabel,
  editLabel,
  ref,
  emptyDisplay,
  emptyAction,
  disabled,
  onStartEdit,
}: InlineEditDisplayProps) {
  const [hovering, setHovering] = useState(false);
  const valueId = useId();
  const editable = !disabled;
  let shown: ReactNode;
  if (!isEmpty) shown = <span>{children}</span>;
  else if (emptyDisplay !== undefined) shown = emptyDisplay;
  else if (emptyAction && editable)
    shown = (
      <span data-inline-edit-action style={{ color: purple[6], fontWeight: 500 }}>
        {emptyAction}
      </span>
    );
  else shown = <EmptyFieldLabel>{emptyLabel}</EmptyFieldLabel>;
  return (
    <span
      ref={ref}
      onMouseEnter={() => setHovering(true)}
      onMouseLeave={() => setHovering(false)}
      onClick={editable ? onStartEdit : undefined}
      // KAN-1113: a keyboard reaches and opens it — a button named for the
      // field it edits, its value the description; a disabled value is plain
      // text, out of the tab order.
      role={editable ? "button" : undefined}
      tabIndex={editable ? 0 : undefined}
      aria-label={editable ? editLabel : undefined}
      aria-describedby={editable ? valueId : undefined}
      onKeyDown={
        editable
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                // The key is this value's: never the grid row's «open».
                e.stopPropagation();
                onStartEdit();
              }
            }
          : undefined
      }
      data-inline-editable={editable ? "" : undefined}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        cursor: editable ? "pointer" : undefined,
        padding: "2px 6px",
        margin: "-2px -6px",
        borderRadius: radius.sm,
        backgroundColor: hovering && editable ? purple[0] : undefined,
      }}
    >
      <span id={valueId} style={{ display: "contents" }}>
        {shown}
      </span>
      {editable && (
        <Pencil
          size={12}
          // At rest a quiet secondary icon; on hover the action colour.
          color={hovering ? purple[6] : slate[4]}
          aria-hidden="true"
          data-inline-edit-pencil=""
          style={{ flexShrink: 0 }}
        />
      )}
    </span>
  );
}

/** KAN-710 — the fields of an editor a keyboard user can Tab to, in order. */
function editorFields(box: HTMLElement | null): HTMLElement[] {
  if (!box) return [];
  return Array.from(
    box.querySelectorAll<HTMLElement>("input, textarea, select, button, [tabindex]"),
  ).filter(
    (el) =>
      el.tabIndex >= 0 &&
      !el.hasAttribute("disabled") &&
      // Mantine's Select, MultiSelect and TagsInput render a hidden input
      // after the visible one (Combobox.HiddenInput): never a tab stop.
      !(el instanceof HTMLInputElement && el.type === "hidden") &&
      el.closest("[hidden]") === null,
  );
}
