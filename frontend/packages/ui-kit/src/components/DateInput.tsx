import { useId, useRef, useState, type ComponentType, type FocusEvent, type KeyboardEvent, type Ref } from "react";
import { ActionIcon, Popover, TextInput, type TextInputProps } from "@mantine/core";
import { CalendarDays } from "lucide-react";
import { isValidIsoDay } from "../datagrid/filterPredicate";
import { semantic, spacing } from "../tokens";
import type { DateCalendarProps } from "./DateCalendar";
import { readTypedDay, showIsoDay, useTypedEntry } from "./typedEntry";

/** Every string the field shows or announces, translated by the caller (KAN-364). */
export interface DateInputLabels {
  /** The language the calendar writes its months and days in. */
  language: "de" | "fr" | "it" | "en";
  /** What to type, in the language's own letters: «TT.MM.JJJJ». */
  placeholder: string;
  /** The sentence for a text that is no day: «31.02.2026», «5.3.26». */
  invalid: string;
  openCalendar: string;
  /** The opened calendar's accessible name. */
  calendar: string;
  /** Shown in place of a calendar that could not be fetched. */
  calendarUnavailable: string;
  previousMonth: string;
  nextMonth: string;
  previousYear: string;
  nextYear: string;
  previousDecade: string;
  nextDecade: string;
}

export interface DateInputProps
  extends Omit<
    TextInputProps,
    | "value"
    | "defaultValue"
    | "onChange"
    | "onBlur"
    | "onKeyDown"
    | "type"
    | "min"
    | "max"
    | "placeholder"
    | "rightSection"
    | "rightSectionPointerEvents"
    | "inputContainer"
  > {
  /** `YYYY-MM-DD` or empty, as the native date field took it. */
  value: string | null | undefined;
  /** `YYYY-MM-DD`, or `""` for an emptied field: on Enter, on leaving the field, or on a pick. */
  onChange: (value: string) => void;
  /** The first and last day the calendar offers. A day typed outside them reaches the caller, as it
   * did from the native field: the form says its own rule («Das Datum liegt in der Zukunft»). */
  min?: string;
  max?: string;
  /** The field, its button and its calendar are left. Not called while the text is refused. */
  onBlur?: () => void;
  onKeyDown?: (event: KeyboardEvent<HTMLElement>) => void;
  labels: DateInputLabels;
  /** Reads the typed text: `YYYY-MM-DD`, `""` for an emptied field, `null` for a text that is
   * refused. Omitted, a day alone (`readTypedDay`); a filter's bound takes a year too. */
  read?: (text: string) => string | null;
  /** Draws the calendar in place instead of in a portal: for a field inside a popover, which reads a
   * click in a portal as a click outside itself and closes. */
  calendarInPlace?: boolean;
  /** Told while typing, whenever the text reads as a day. For a form with a button: what depends on
   * the day has moved before the button is pressed, not under the press that leaves the field. */
  onReadable?: (value: string) => void;
  ref?: Ref<HTMLInputElement>;
}

let calendarFile: Promise<ComponentType<DateCalendarProps>> | null = null;
/** One fetch for all fields; a failed one is tried again at the next opening. */
function loadCalendar(): Promise<ComponentType<DateCalendarProps>> {
  calendarFile ??= import("./DateCalendar").then(
    (file) => file.DateCalendar,
    (error: unknown) => {
      calendarFile = null;
      throw error;
    },
  );
  return calendarFile;
}

/**
 * KAN-1045 — a calendar day, always read and typed as dd.MM.yyyy whatever the browser's language,
 * with a calendar in the app's. A native `<input type="date">` draws «12/25/2026» in an
 * English browser and offers no way to tell it otherwise.
 *
 * The keyboard: type and Enter; ArrowDown opens the calendar, the arrows move in it, Enter picks,
 * Escape closes it and nothing behind it.
 */
export function DateInput({
  value,
  onChange,
  min,
  max,
  onBlur,
  onKeyDown,
  labels,
  read = readTypedDay,
  calendarInPlace = false,
  onReadable,
  ref,
  id,
  error,
  ...input
}: DateInputProps) {
  const ownId = useId();
  const fieldId = id ?? ownId;
  const day = isValidIsoDay(value) ? value : "";
  const entry = useTypedEntry({ value: day, onChange, read, show: showIsoDay, invalid: labels.invalid, onReadable });

  const [wanted, setWanted] = useState(false);
  const [Calendar, setCalendar] = useState<ComponentType<DateCalendarProps> | "unavailable" | null>(null);
  const opened = wanted && Calendar !== null;
  const editable = !input.readOnly && !input.disabled;

  const field = useRef<HTMLInputElement | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const dropdown = useRef<HTMLDivElement>(null);
  const isInside = (node: EventTarget | null) =>
    node instanceof Node && Boolean(box.current?.contains(node) || dropdown.current?.contains(node));

  const openCalendar = () => {
    // A day just typed is the one the calendar opens on.
    entry.commit();
    setWanted(true);
    if (Calendar === "unavailable") setCalendar(null);
    loadCalendar().then(
      (loaded) => setCalendar(() => loaded),
      () => setCalendar("unavailable"),
    );
  };
  const closeCalendar = () => {
    setWanted(false);
    field.current?.focus();
  };

  // Both handlers sit on the box around the input, its button and the calendar (a portal's events
  // bubble to where it was rendered), so an editor around the field hears of one field, not three.
  const handleKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === "Escape" && wanted) {
      event.preventDefault();
      event.stopPropagation();
      closeCalendar();
      return;
    }
    if (event.target !== field.current) {
      // The calendar's keys and the button's own two are not the form's; Tab stays the browser's.
      const inCalendar = dropdown.current?.contains(event.target as Node) ?? false;
      const pressesButton = (event.key === "Enter" || event.key === " ") && !event.metaKey && !event.ctrlKey;
      if (inCalendar ? event.key !== "Tab" : pressesButton) event.stopPropagation();
      return;
    }
    if (event.key === "ArrowDown" && editable) {
      event.preventDefault();
      event.stopPropagation();
      openCalendar();
      return;
    }
    if (!entry.enter(event)) onKeyDown?.(event);
  };
  const handleBlur = (event: FocusEvent<HTMLElement>) => {
    const taken = event.target !== field.current || entry.commit();
    if (isInside(event.relatedTarget)) {
      event.stopPropagation();
      return;
    }
    setWanted(false);
    if (taken) onBlur?.();
    else event.stopPropagation();
  };

  return (
    <TextInput
      inputMode="decimal"
      autoComplete="off"
      placeholder={labels.placeholder}
      {...input}
      {...entry.field(error)}
      id={fieldId}
      ref={(node) => {
        field.current = node;
        if (typeof ref === "function") ref(node);
        else if (ref) ref.current = node;
      }}
      onChange={(event) => entry.type(event.currentTarget.value)}
      data-mantine-stop-propagation={wanted || undefined}
      rightSectionPointerEvents="all"
      rightSection={
        editable && (
          <ActionIcon
            variant="subtle"
            color="gray"
            size="sm"
            aria-label={labels.openCalendar}
            // Two dates in one form: the field's label says which calendar this is.
            aria-describedby={input.label ? `${fieldId}-label` : undefined}
            aria-haspopup="dialog"
            aria-expanded={opened}
            data-mantine-stop-propagation={wanted || undefined}
            // The focus stays in the field until the calendar takes it.
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => (wanted ? closeCalendar() : openCalendar())}
          >
            <CalendarDays size={16} aria-hidden="true" />
          </ActionIcon>
        )
      }
      inputContainer={(children) => (
        <div ref={box} onKeyDown={handleKeyDown} onBlur={handleBlur}>
          <Popover
            opened={opened}
            onChange={setWanted}
            position="bottom-start"
            shadow="md"
            withRoles={false}
            withinPortal={!calendarInPlace}
            // This field's own Escape (above) also gives the focus back.
            closeOnEscape={false}
          >
            <Popover.Target>
              <div>{children}</div>
            </Popover.Target>
            <Popover.Dropdown
              ref={dropdown}
              role="dialog"
              aria-label={labels.calendar}
              p={spacing.sm}
              // A press beside the days keeps the focus where it is.
              onMouseDown={(event) => event.preventDefault()}
            >
              {Calendar === "unavailable" ? (
                <div role="alert" style={{ maxWidth: 240, fontSize: 13, color: semantic.destructive.text }}>
                  {labels.calendarUnavailable}
                </div>
              ) : (
                Calendar && (
                  <Calendar
                    value={day}
                    min={min}
                    max={max}
                    labels={labels}
                    onPick={(iso) => {
                      entry.set(iso);
                      closeCalendar();
                    }}
                  />
                )
              )}
            </Popover.Dropdown>
          </Popover>
        </div>
      )}
    />
  );
}
