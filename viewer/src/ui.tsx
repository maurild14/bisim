// Adapted from shadcn/ui's New York registry (MIT, see LICENSE.shadcn).
// Sliding selection adapted from Elia Kuratli's Animated Tabs (LICENSE.arc).
import { LayoutGroup, motion, useReducedMotion } from "motion/react";
import { useId, useRef } from "react";
import type { ComponentProps, ReactElement, ReactNode } from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { clsx } from "clsx";
import { Slot, Tabs, Tooltip, DropdownMenu as Dropdown } from "radix-ui";
import { Ellipsis } from "lucide-react";

const variants = cva("button", {
  variants: {
    variant: {
      default: "primary",
      ghost: "ghost",
      outline: "outline",
      muted: "muted",
    },
    size: { default: "", icon: "icon", large: "large" },
  },
  defaultVariants: { variant: "default", size: "default" },
});
export function Button({
  className,
  variant,
  size,
  asChild = false,
  ...props
}: ComponentProps<"button"> &
  VariantProps<typeof variants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot.Root : "button";
  return (
    <Comp
      data-slot="button"
      className={variants({ variant, size, className })}
      {...props}
    />
  );
}

export function IconButton({
  label,
  children,
  ...props
}: ComponentProps<typeof Button> & { label: string; children: ReactElement }) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>
        <Button variant="ghost" size="icon" aria-label={label} {...props}>
          {children}
        </Button>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content sideOffset={6} className="tooltip">
          {label}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}
export function Selector<T extends string>({
  label,
  options,
  value,
  change,
  panel,
  className,
}: {
  label: string;
  options: readonly T[];
  value: T;
  change: (value: T) => void;
  panel?: (value: T) => ReactNode;
  className?: string;
}) {
  const identity = useId();
  const reduced = useReducedMotion();
  return (
    <LayoutGroup id={identity}>
      <Tabs.Root
        data-slot="tabs"
        className={clsx("tabs", className)}
        value={String(options.indexOf(value))}
        onValueChange={(v) => change(options[Number(v)])}
      >
        <Tabs.List
          data-slot="tabs-list"
          aria-label={label}
          className="tab-list"
        >
          {options.map((v, i) => (
            <Tabs.Trigger key={v} data-slot="tabs-trigger" value={String(i)}>
              {value === v && (
                <motion.span
                  className="selection"
                  layoutId="selection"
                  layoutDependency={value}
                  transition={
                    reduced
                      ? { duration: 0 }
                      : { type: "spring", stiffness: 460, damping: 36 }
                  }
                  aria-hidden="true"
                />
              )}
              {v}
            </Tabs.Trigger>
          ))}
        </Tabs.List>
        {options.map((v, i) => (
          <Tabs.Content value={String(i)} key={v} tabIndex={panel ? 0 : -1}>
            {panel?.(v)}
          </Tabs.Content>
        ))}
      </Tabs.Root>
    </LayoutGroup>
  );
}
export function More({ items }: { items: [string, () => void][] }) {
  // A dialog opened from a menu must restore focus to its persistent trigger.
  const selected = useRef<(() => void) | null>(null);
  return (
    <Dropdown.Root>
      <Dropdown.Trigger asChild>
        <Button size="icon" variant="outline" aria-label="More options">
          <Ellipsis />
        </Button>
      </Dropdown.Trigger>
      <Dropdown.Portal>
        <Dropdown.Content
          onCloseAutoFocus={() => {
            if (selected.current) queueMicrotask(selected.current);
            selected.current = null;
          }}
          className="dropdown"
          align="end"
          sideOffset={8}
        >
          {items.map(([name, run]) => (
            <Dropdown.Item
              key={name}
              onSelect={() => {
                selected.current = run;
              }}
            >
              {name}
            </Dropdown.Item>
          ))}
        </Dropdown.Content>
      </Dropdown.Portal>
    </Dropdown.Root>
  );
}
