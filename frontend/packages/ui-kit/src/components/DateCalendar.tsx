import { useEffect, useRef, useState } from "react";
import { FocusTrap } from "@mantine/core";
import { DatePicker, type CalendarLevel } from "@mantine/dates";
import dayjs from "dayjs";
import "dayjs/locale/de";
import "dayjs/locale/fr";
import "dayjs/locale/it";
import "@mantine/dates/styles.css";
import type { DateInputLabels } from "./DateInput";
import { VISUALLY_HIDDEN } from "./FieldHint";

/**
 * KAN-1045 — the calendar of the kit's `DateInput`. Only `DateInput` loads this file, by a dynamic
 * import when a calendar is first opened: `@mantine/dates` and dayjs come with it, and no screen's
 * first download carries them (`chunk-groups.test.ts` in the app).
 */
export interface DateCalendarProps {
  /** The chosen day, `YYYY-MM-DD` or empty. */
  value: string;
  min?: string;
  max?: string;
  labels: DateInputLabels;
  onPick: (iso: string) => void;
}

/** Midnight in the browser's own time: `new Date("2026-03-05")` would be midnight UTC. */
function toDate(iso: string | undefined): Date | undefined {
  if (!iso) return undefined;
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(year, month - 1, day);
}

const toIso = (date: Date) => dayjs(date).format("YYYY-MM-DD");

export function DateCalendar({ value, min, max, labels, onPick }: DateCalendarProps) {
  const [start] = useState(() => {
    if (value) return value;
    const today = toIso(new Date());
    if (min && today < min) return min;
    if (max && today > max) return max;
    return today;
  });
  const [shown, setShown] = useState(() => toDate(start)!);
  const [level, setLevel] = useState<CalendarLevel>("month");
  const box = useRef<HTMLDivElement>(null);

  // Another month, year or level replaces the button the focus was on. Without a focus inside, the
  // arrow keys stop working and Escape would close the dialog behind the calendar.
  const drawn = useRef(false);
  useEffect(() => {
    if (!drawn.current) {
      drawn.current = true;
      return;
    }
    const focused = document.activeElement;
    if (focused !== null && box.current?.contains(focused) && !focused.matches(":disabled")) return;
    box.current?.querySelector<HTMLElement>('table button[tabindex="0"]')?.focus();
  }, [shown, level]);

  const inLanguage = (date: Date, format: string) => dayjs(date).locale(labels.language).format(format);

  return (
    <FocusTrap active innerRef={box}>
      <div>
        <DatePicker
          value={toDate(value) ?? null}
          onChange={(date) => {
            if (date) onPick(toIso(date));
          }}
          date={shown}
          onDateChange={setShown}
          level={level}
          onLevelChange={setLevel}
          minDate={toDate(min)}
          maxDate={toDate(max)}
          locale={labels.language}
          firstDayOfWeek={1}
          highlightToday
          getDayAriaLabel={(date) => inLanguage(date, labels.language === "de" ? "dddd, D. MMMM YYYY" : "dddd D MMMM YYYY")}
          getDayProps={(date) => {
            const iso = toIso(date);
            return { "aria-pressed": iso === value, ...(iso === start ? { "data-autofocus": true } : {}) };
          }}
          ariaLabels={{
            previousMonth: labels.previousMonth,
            nextMonth: labels.nextMonth,
            previousYear: labels.previousYear,
            nextYear: labels.nextYear,
            previousDecade: labels.previousDecade,
            nextDecade: labels.nextDecade,
          }}
          // Mantine's own flag: a Modal behind the calendar leaves an Escape in here alone.
          __stopPropagation
        />
        {/* What a screen reader hears when the month changes under an arrow button. */}
        <span aria-live="polite" style={VISUALLY_HIDDEN}>
          {level === "month" && drawn.current ? inLanguage(shown, "MMMM YYYY") : ""}
        </span>
      </div>
    </FocusTrap>
  );
}
