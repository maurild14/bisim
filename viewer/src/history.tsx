import { Command } from "cmdk";
import { Search } from "lucide-react";
import { useState, useEffect } from "react";
import { Modal, Alert } from "./parts";
import { api, go, type History } from "./api";
import { title } from "./model";

export function HistoryPanel({ close }: { close: () => void }) {
  const [info, set] = useState<History>(),
    [error, fail] = useState("");
  useEffect(() => {
    let live = true,
      timer: number;
    async function poll() {
      try {
        const current = await api<History>("history");
        if (!live) return;
        set(current);
        fail("");
      } catch (e) {
        if (!live) return;
        fail((e as Error).message);
      }
      timer = window.setTimeout(poll, 2500);
    }
    poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, []);
  return (
    <Modal
      title="Run history"
      description="This project only"
      style="drawer"
      close={close}
    >
      <Command label="Run history" data-slot="command">
        <div className="ref-input">
          <Search />
          <Command.Input
            aria-label="Search runs"
            placeholder="Search runs"
            autoFocus
          />
        </div>
        <Command.List>
          <Command.Empty>
            {info ? "No matching runs" : "Loading runs"}
          </Command.Empty>
          {info?.runs.map((r) => (
            <Command.Item
              key={r.id}
              value={[
                r.id,
                r.state,
                r.verdict,
                ...r.flows,
                r.repair ? "repair check" : "",
                r.migration ? "migration" : "",
              ].join(" ")}
              onSelect={() => {
                close();
                go("run/" + r.id);
              }}
            >
              <span>
                {r.repair && <small>Repair check</small>}
                {r.migration && <small>Migration check</small>}
                {r.flows.map(title).join(" + ")}
                <code>{r.id.slice(0, 8)}</code>
              </span>
              <span>
                {title(r.exit_code === null ? r.state : (r.verdict ?? r.stage))}
                <small>
                  {new Date(r.created_at * 1000).toLocaleString("en-GB", {
                    month: "short",
                    day: "numeric",
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </small>
              </span>
            </Command.Item>
          ))}
        </Command.List>
      </Command>
      <Alert text={error} />
    </Modal>
  );
}
