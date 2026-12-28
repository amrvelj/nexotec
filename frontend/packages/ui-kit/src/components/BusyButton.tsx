import type { ComponentPropsWithRef, MouseEvent, MouseEventHandler } from "react";
import { Button, type ButtonProps } from "@mantine/core";

export interface BusyButtonProps extends Omit<ButtonProps, "loading" | "disabled"> {
  /** Its own request is on its way: drawn as Mantine's `loading`, and a press does nothing. */
  busy: boolean;
  onClick?: MouseEventHandler<HTMLButtonElement>;
  type?: "button" | "submit";
}

/**
 * KAN-1655: a button that keeps the focus while it saves. Mantine's `loading` disables the button, and a
 * browser takes the focus off a disabled one: whoever saves with the keyboard stood at the top of the page
 * afterwards. This one says `aria-disabled` instead and ignores the press, a form's submit included. It takes
 * no `disabled`: a save is held back by its own request and by nothing else (UI/UX Specification, Forms).
 */
export function BusyButton({ busy, onClick, type = "button", ...props }: BusyButtonProps) {
  const press = (event: MouseEvent<HTMLButtonElement>) => {
    if (busy) event.preventDefault();
    else onClick?.(event);
  };
  // Everything Mantine draws for `loading`, less the attribute that takes the focus away.
  const root = ({ disabled: _disabled, ...button }: ComponentPropsWithRef<"button">) => (
    <button {...button} aria-disabled={busy || undefined} />
  );
  return <Button {...props} type={type} loading={busy} onClick={press} renderRoot={root} />;
}
