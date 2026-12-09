import { forwardRef } from "react";
import { Button, createPolymorphicComponent, type ButtonProps } from "@mantine/core";
import { Plus } from "lucide-react";
import { SHORTCUT_ATTRIBUTE } from "../shell/shortcuts";

/**
 * § Page header actions — the screen's one primary action: «Filled `purple.6` button with a
 * `Plus` icon and an explicit verb ("New customer", not "New" or "Add"). Always rightmost.»
 * It answers the shortcut `N` (§ Keyboard; KAN-946). The label is the caller's; like Mantine's
 * Button it renders as another component (`component={Link}`) when given one.
 */
const PrimaryActionButtonBase = forwardRef<HTMLButtonElement, ButtonProps>(function PrimaryActionButton(props, ref) {
  return (
    <Button ref={ref} color="violet" leftSection={<Plus size={16} />} {...props} {...{ [SHORTCUT_ATTRIBUTE]: "primary" }} />
  );
});

export const PrimaryActionButton = createPolymorphicComponent<"button", ButtonProps>(PrimaryActionButtonBase);
