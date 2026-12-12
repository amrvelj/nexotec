// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { SendMessageDialog, type SendMessageChannel, type SendMessageDialogLabels } from "./SendMessageDialog";
import { testTheme } from "../test/testTheme";

// KAN-217 PR-6 — the one send dialog: chips of the offered channels, the
// preferred one pre-selected, the text as it will be sent, a refusal with its
// reason, and a send that passes the author's text only when they changed it.

const wrap = (ui: ReactNode) => render(<MantineProvider theme={testTheme}>{ui}</MantineProvider>);

const LABELS: SendMessageDialogLabels = {
  title: "Envoyer le document",
  channels: "Canal",
  text: "Texte",
  textFixed: "Modèle approuvé",
  noChannel: "Aucun canal connecté",
  chooseChannel: "Choisissez un canal",
  textMissing: "Saisissez le texte du message.",
  send: "Envoyer",
  cancel: "Annuler",
  close: "Fermer",
};

const EMAIL: SendMessageChannel = {
  channel: "email", label: "E-mail", recipientLine: "À : anna@example.ch", note: "PDF joint",
  text: "Madame, voici votre offre.", textEditable: true, blockedMessage: null,
};
const SMS: SendMessageChannel = {
  channel: "sms", label: "SMS", recipientLine: null, text: "Votre offre", textEditable: true,
  blockedMessage: "Aucun numéro de mobile utilisable",
};
const WHATSAPP: SendMessageChannel = {
  channel: "whatsapp", label: "WhatsApp", recipientLine: null, text: "Madame, votre offre", textEditable: false, blockedMessage: null,
};

function dialog(overrides: Partial<Parameters<typeof SendMessageDialog>[0]> = {}) {
  const onSend = vi.fn();
  wrap(
    <SendMessageDialog
      opened
      onClose={() => {}}
      recipientName="Anna Muster"
      channels={[EMAIL, SMS, WHATSAPP]}
      preselectedChannel="email"
      onSend={onSend}
      labels={LABELS}
      {...overrides}
    />,
  );
  return onSend;
}

describe("SendMessageDialog", () => {
  it("opens on the preselected channel with its text, and an unchanged text is not sent back", async () => {
    const user = userEvent.setup();
    const onSend = dialog();
    expect(screen.getByRole("textbox", { name: "Texte" })).toHaveValue("Madame, voici votre offre.");
    expect(screen.getByText("À : anna@example.ch")).toBeInTheDocument();
    expect(screen.getByText("PDF joint")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Envoyer" }));
    expect(onSend).toHaveBeenCalledWith("email", undefined);
  });

  // KAN-1130 (§ Keyboard): ⌘↵ in the dialog sends by the «Senden» button's own path, once a press,
  // and not while a send is in flight.
  it("⌘↵ sends as the button does, and not while a send is in flight", async () => {
    const user = userEvent.setup();
    const onSend = dialog();
    await user.click(screen.getByRole("textbox", { name: "Texte" }));
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    expect(onSend).toHaveBeenCalledTimes(1);
    expect(onSend).toHaveBeenCalledWith("email", undefined);
    cleanup();
    const busy = dialog({ sending: true });
    await user.click(screen.getByRole("textbox", { name: "Texte" }));
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(busy).not.toHaveBeenCalled();
  });

  it("passes the author's own wording when they changed the text", async () => {
    const user = userEvent.setup();
    const onSend = dialog();
    const text = screen.getByRole("textbox", { name: "Texte" });
    await user.clear(text);
    await user.type(text, "Bonjour Anna");
    await user.click(screen.getByRole("button", { name: "Envoyer" }));
    expect(onSend).toHaveBeenCalledWith("email", "Bonjour Anna");
  });

  it("an edit typed back to the original text counts as unchanged", async () => {
    const user = userEvent.setup();
    const onSend = dialog({ channels: [{ ...EMAIL, text: "Hallo" }] });
    const text = screen.getByRole("textbox", { name: "Texte" });
    await user.type(text, "!");
    await user.type(text, "{backspace}");
    await user.click(screen.getByRole("button", { name: "Envoyer" }));
    expect(onSend).toHaveBeenCalledWith("email", undefined);
  });

  it("a refused channel says why and cannot be sent", async () => {
    const user = userEvent.setup();
    const onSend = dialog();
    await user.click(screen.getByText("SMS"));
    expect(screen.getByText("Aucun numéro de mobile utilisable")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Envoyer" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Envoyer" }));
    expect(onSend).not.toHaveBeenCalled();
  });

  it("a fixed text is read-only, says so, and is sent without a text of its own", async () => {
    const user = userEvent.setup();
    const onSend = dialog();
    await user.click(screen.getByText("WhatsApp"));
    const text = screen.getByRole("textbox", { name: "Texte" });
    expect(text).toHaveAttribute("readonly");
    expect(screen.getByText("Modèle approuvé")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Envoyer" }));
    expect(onSend).toHaveBeenCalledWith("whatsapp", undefined);
  });

  // KAN-847: «Envoyer» is never held back for an incomplete form; it says what is missing.
  it("without a preselected channel nothing is chosen, and a send says to choose one and sends nothing", async () => {
    const user = userEvent.setup();
    const onSend = dialog({ preselectedChannel: null });
    expect(screen.getByText("Choisissez un canal")).toBeInTheDocument();
    const send = screen.getByRole("button", { name: "Envoyer" });
    expect(send).toBeEnabled();
    await user.click(send);
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByText("Choisissez un canal")).toHaveStyle({ color: "var(--mantine-color-red-text)" });
  });

  it("a preselected channel that is not offered opens with none chosen", () => {
    dialog({ preselectedChannel: "whatsapp", channels: [EMAIL] });
    expect(screen.getByText("Choisissez un canal")).toBeInTheDocument();
  });

  it("with no channel connected it says so", () => {
    dialog({ channels: [], preselectedChannel: null });
    expect(screen.getByText("Aucun canal connecté")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Envoyer" })).toBeDisabled();
  });

  it("an empty editable text says it is missing on send and sends nothing, then the author's own is sent", async () => {
    const user = userEvent.setup();
    const onSend = dialog({ channels: [{ ...EMAIL, text: null, note: "Aucun texte standard" }] });
    const send = screen.getByRole("button", { name: "Envoyer" });
    expect(send).toBeEnabled();
    await user.click(send);
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByText("Saisissez le texte du message.")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "Texte" }), "Bonjour");
    await user.click(screen.getByRole("button", { name: "Envoyer" }));
    expect(onSend).toHaveBeenCalledWith("email", "Bonjour");
  });

  it("names its close button and shows the loading and the load error instead of the channels", () => {
    const { unmount } = render(
      <MantineProvider theme={testTheme}>
        <SendMessageDialog opened onClose={() => {}} recipientName="Anna" channels={[EMAIL]} preselectedChannel="email" onSend={() => {}} labels={LABELS} loadError="Options illisibles" />
      </MantineProvider>,
    );
    expect(screen.getByRole("button", { name: "Fermer" })).toBeInTheDocument();
    expect(screen.getByText("Options illisibles")).toBeInTheDocument();
    expect(screen.queryByText("E-mail")).toBeNull();
    expect(screen.getByRole("button", { name: "Envoyer" })).toBeDisabled();
    unmount();
  });

  it("shows the send's refusal", () => {
    dialog({ error: "Refusé" });
    expect(screen.getByText("Refusé")).toBeInTheDocument();
  });
});
