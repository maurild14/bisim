import { useState } from "react";
import { ArrowRight, Check, ChevronLeft, Minus } from "lucide-react";
import { api, useAction } from "./api";
import { Button, Selector } from "./ui";
import { Modal, Choice, Alert, Busy } from "./parts";
const clients = ["Codex", "Claude Code"] as const;
type Client = (typeof clients)[number];
type Plan = {
  proof: string;
  changes: {
    target: string;
    action: string;
    access_change?: string;
    permissions?: string;
    command?: string[];
    revisions?: { reference: string; candidate: string };
  }[];
};
type Report = {
  client_version?: string;
  status: string;
  verified_call: boolean;
  registered: boolean;
  skill_installed: boolean;
  tools: string[];
  worker_ready: boolean;
  scope: string;
};
export function Agents({ close }: { close: () => void }) {
  const [client, select] = useState<Client>("Codex");
  const [skill, setSkill] = useState(true),
    [mcp, setMcp] = useState(true);
  const [shared, setShared] = useState(false),
    [readOnly, setRead] = useState(false);
  const [remove, setRemove] = useState(false);
  const [review, setReview] = useState<Plan>();
  const [check, setCheck] = useState<Report>();
  const { error, busy, perform, clear } = useAction();
  const id = client === "Codex" ? "codex" : "claude";
  const methods = [...(skill ? ["skill"] : []), ...(mcp ? ["mcp"] : [])];
  const params = {
    client: id,
    methods,
    shared: shared && mcp && id === "claude",
    read_only: readOnly && mcp && !remove,
    remove,
  };
  const diagnose = async () => {
    setCheck(await api<Report>("diagnose", { client: id }));
  };
  const pinNeeded = review?.changes.some(
    (c) => c.access_change === "requires_pinned_revisions",
  );
  const reset = () => {
    setReview(undefined);
    setCheck(undefined);
    clear();
  };
  const action = remove ? "Disconnect" : "Connect";
  return (
    <Modal
      close={() => {
        if (!busy) close();
      }}
      title={
        review
          ? "Review changes"
          : check
            ? "Connection test"
            : action + " an agent"
      }
      description={
        check
          ? client +
            " · " +
            (check.client_version ?? "Unavailable") +
            " · " +
            check.scope
          : review
            ? client + " · This project"
            : "This project only"
      }
    >
      {review ? (
        <>
          <div className="changes">
            {review.changes.map((c) => (
              <div key={c.target}>
                <code>{c.target}</code>
                <p>
                  {c.action}
                  {c.access_change
                    ? " · " + c.access_change.replaceAll("_", " ")
                    : ""}
                </p>
                {c.command && <code>{c.command.join(" ")}</code>}
                {c.revisions && (
                  <p>
                    {c.revisions.reference.slice(0, 8)} →{" "}
                    {c.revisions.candidate.slice(0, 8)}
                  </p>
                )}
                {c.permissions && <p>{c.permissions}</p>}
              </div>
            ))}
          </div>
          {pinNeeded && (
            <p className="notice">Pin revisions in the project first.</p>
          )}
          <div className="actions">
            <Button variant="ghost" onClick={reset} disabled={busy}>
              <ChevronLeft />
              Back
            </Button>
            <Button
              disabled={busy || pinNeeded}
              onClick={() =>
                perform(async () => {
                  await api("apply", { ...params, proof: review.proof });
                  reset();
                  await diagnose();
                })
              }
            >
              <Busy active={busy} connecting />
              Confirm {remove ? "removal" : "changes"}
            </Button>
          </div>
        </>
      ) : check ? (
        <>
          <div className="changes">
            {Object.entries({
              "Skill installed": check.skill_installed,
              "MCP installed": check.registered,
              "Tools detected": !!check.tools.length,
              "Test completed": check.verified_call,
              "Worker ready": check.worker_ready,
            }).map(([name, ok]) => (
              <div className="spread" key={name}>
                {name}
                {ok ? <Check aria-label="Yes" /> : <Minus aria-label="No" />}
              </div>
            ))}
          </div>
          <p className="notice">
            {check.status.replaceAll("_", " ")}
            {check.verified_call && !check.worker_ready && !readOnly && (
              <>
                {" "}
                · <code>bisim worker {id}</code>
              </>
            )}
          </p>
          <div className="actions">
            <Button
              variant="ghost"
              onClick={() => {
                setRemove(check.registered || check.skill_installed);
                reset();
              }}
            >
              Manage
            </Button>
            <Button onClick={close}>Done</Button>
          </div>
        </>
      ) : (
        <fieldset disabled={busy}>
          <Selector
            label="Agent"
            options={clients}
            value={client}
            change={(c) => {
              select(c);
              setShared(false);
              clear();
            }}
            panel={() => (
              <>
                <Choice checked={skill} change={setSkill}>
                  Agent skill
                </Choice>
                <Choice checked={mcp} change={setMcp}>
                  Local MCP server
                </Choice>
                {mcp && id === "claude" && (
                  <Choice checked={shared} change={setShared}>
                    Share .mcp.json
                  </Choice>
                )}
                {mcp && !remove && (
                  <Choice checked={readOnly} change={setRead}>
                    Read-only access
                  </Choice>
                )}
              </>
            )}
          />
          <Button
            className="full"
            disabled={!methods.length}
            onClick={() =>
              perform(async () => setReview(await api<Plan>("plan", params)))
            }
          >
            Review changes <ArrowRight />
          </Button>
          <div className="actions">
            <Button variant="muted" onClick={() => setRemove(!remove)}>
              {remove ? "Connect" : "Disconnect"}
            </Button>
            <Button variant="muted" onClick={() => perform(diagnose)}>
              <Busy active={busy} connecting />
              Check connection
            </Button>
          </div>
        </fieldset>
      )}
      <Alert text={error} />
    </Modal>
  );
}
