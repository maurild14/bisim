// Adapted from shadcn/ui (MIT). Keep dialogs mounted only while in use.
import { useRef, useState, type ComponentProps, type ReactNode } from "react";
import { Dialog, Checkbox, Separator, Progress } from "radix-ui";
import { Check, Copy, X } from "lucide-react";
import { ThinkingOrb } from "thinking-orbs";
import { Button } from "./ui";
import { useDelay, useMotion } from "./api";

export function PrivateCommand({
  command,
  busy,
}: {
  command: string;
  busy: boolean;
}) {
  const [copied, setCopied] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setCopied("Command copied");
    } catch {
      setCopied("Select the command below and copy it.");
    }
  }
  return (
    <>
      <Button variant="outline" disabled={busy} onClick={copy}>
        <Copy /> Copy command
      </Button>
      <span role="status">{copied}</span>
      {copied && copied !== "Command copied" && (
        <pre tabIndex={0}>{command}</pre>
      )}
    </>
  );
}
export function Modal({
  title,
  close,
  children,
  description,
  style = "",
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  description: string;
  style?: string;
}) {
  const trigger = useRef(document.activeElement);
  return (
    <Dialog.Root
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="backdrop" />
        <Dialog.Content
          data-slot="dialog-content"
          className={"modal " + style}
          onCloseAutoFocus={(e) => {
            if (
              trigger.current instanceof HTMLElement &&
              trigger.current.isConnected
            ) {
              e.preventDefault();
              trigger.current.focus();
            }
          }}
        >
          <Dialog.Title>{title}</Dialog.Title>
          <Dialog.Description>{description}</Dialog.Description>
          {children}
          <Dialog.Close asChild>
            <Button
              aria-label="Close"
              className="close"
              variant="ghost"
              size="icon"
            >
              <X />
            </Button>
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
export function Choice({
  children,
  checked,
  change,
  disabled,
}: {
  children: ReactNode;
  checked: boolean;
  change: (next: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <label className="choice">
      {children}
      <Checkbox.Root
        data-slot="checkbox"
        checked={checked}
        disabled={disabled}
        onCheckedChange={(v) => change(v === true)}
      >
        <Checkbox.Indicator>
          <Check />
        </Checkbox.Indicator>
      </Checkbox.Root>
    </label>
  );
}
export const Line = () => (
  <Separator.Root data-slot="separator" className="line" decorative />
);
export const Input = (props: ComponentProps<"input">) => (
  <input
    data-slot="input"
    autoCapitalize="none"
    autoCorrect="off"
    spellCheck={false}
    {...props}
  />
);
export function Bar({
  completed,
  total,
}: {
  completed: number;
  total: number;
}) {
  return (
    <Progress.Root
      aria-label="Completed flows"
      data-slot="progress"
      value={completed}
      max={total}
      className="bar"
    >
      <Progress.Indicator
        style={{
          transform: "translateX(-" + (100 - (100 * completed) / total) + "%)",
        }}
      />
    </Progress.Root>
  );
}
export function Busy({
  active,
  connecting = false,
}: {
  active: boolean;
  connecting?: boolean;
}) {
  const enabled = useDelay(active, 2000),
    motion = useMotion();
  return enabled ? (
    <ThinkingOrb
      size={20}
      theme="dark"
      state={connecting ? "connecting" : "working"}
      paused={!motion}
      aria-hidden="true"
    />
  ) : null;
}
export function Alert({ text }: { text: string }) {
  return text ? (
    <p role="alert" className="notice">
      {text}
    </p>
  ) : null;
}
