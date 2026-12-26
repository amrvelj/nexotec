import type { KeyboardEvent, Ref } from "react";
import { TextInput, type TextInputProps } from "@mantine/core";
import { readTypedTime, useTypedEntry } from "./typedEntry";

/** Translated by the caller (KAN-364). */
export interface TimeInputLabels {
  placeholder: string;
  invalid: string;
}

export interface TimeInputProps extends Omit<TextInputProps, "value" | "defaultValue" | "onChange" | "onBlur" | "onKeyDown" | "type" | "placeholder"> {
  /** `HH:mm` or empty; a server's `HH:mm:ss` shows without its seconds. */
  value: string | null | undefined;
  /** `HH:mm`, or `""` for an emptied field: on Enter or on leaving the field. */
  onChange: (value: string) => void;
  onBlur?: () => void;
  onKeyDown?: (event: KeyboardEvent<HTMLElement>) => void;
  labels: TimeInputLabels;
  /** As the `DateInput`'s: told while typing, whenever the text reads as a time. */
  onReadable?: (value: string) => void;
  ref?: Ref<HTMLInputElement>;
}

const showTime = (value: string) => value;

/**
 * KAN-1045 — a time of day, always read and typed as HH:mm in 24 hours. A native `type="time"`
 * (and the `TimeInput` of `@mantine/dates`, which is one) follows the browser: «08:08 PM».
 */
export function TimeInput({ value, onChange, onBlur, onKeyDown, labels, onReadable, error, ...input }: TimeInputProps) {
  const entry = useTypedEntry({ value: (value ?? "").slice(0, 5), onChange, read: readTypedTime, show: showTime, invalid: labels.invalid, onReadable });
  return (
    <TextInput
      inputMode="decimal"
      autoComplete="off"
      placeholder={labels.placeholder}
      {...input}
      {...entry.field(error)}
      onChange={(event) => entry.type(event.currentTarget.value)}
      onKeyDown={(event) => {
        if (!entry.enter(event)) onKeyDown?.(event);
      }}
      onBlur={(event) => {
        if (entry.commit()) onBlur?.();
        else event.stopPropagation();
      }}
    />
  );
}
