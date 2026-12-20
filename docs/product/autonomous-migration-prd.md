# Bisim 0.7 · Autonomous migration and independent review

**Single implementation phase · Proposed product requirements · Build against `dd6c9c07b8f12f7e79758a5d64f88d4bcc03fcdb` or a compatible descendant.**

**Outcome.** On a configured account, a person pastes a public GitHub repository URL, chooses a destination language and presses **Migrate**. Bisim returns an installable rewrite with evidence of what it preserved, a partial result with concrete gaps, or a precise explanation of the blocker. The user never has to invent test inputs, write a build command, move files between agents, interpret a digest or ask for another routine repair.

## Start here

This is the implementation brief. Deliver one working vertical product in a single assignment. The headings below describe responsibilities and runtime states in that one delivery. The implementing agent may choose algorithms, libraries, directory names, prompts, storage adapters, work order and test strategy. Demonstrate the observable outcomes and document material trade-offs. Deliver working software, real agent receipts, tests, an operable Vercel surface and an honest qualification report. A design, a mock UI, a provider demo or a high test count alone cannot satisfy the assignment.

1. Read [the project guide](../../AGENTS.md), [current status](../implementation.md), [security boundary](../security.md), [prior repository contract](repository-migration-prd.md), [automation](../engineering/automation.md) and [local checks](../../CONTRIBUTING.md#local-checks). Check the branch, baseline, unrelated edits and installed versus checkout code. Keep existing user files intact. Use the newest compatible work, even if the baseline has advanced.
2. Run the URL example below and a deliberately faulty rewrite as characterization tests. Freeze the independent case protocol before tuning. Make a complete trip from the actual web form through discovery, real authorship, verification, repair and fresh installation. Generalize the implementation across the acceptance matrix below.
3. Preserve Compare, guided Migrate, local-only verification, manual CLI/MCP handoff, existing receipts and legacy checks. Add autonomous behavior as a versioned path. Keep historical approvals bound to their original semantics. The [0.6 external matrix](repository-migration-prd.md#external-qualification-matrix) and existing evidence rules continue to apply. Only the automatic path changes how routine work is authorized and prepared.
4. Finish the whole assignment without asking the operator to design prompts, choose internal tools or sign off on each task. Exercise the live paths only with permitted accounts, budgets, data and infrastructure. Mark unavailable qualification evidence blocked and finish the independent checks. Publication, account provisioning and production cutover are separate actions.

**Definition of ready.** A qualified runner is online, a provider connection is usable, authorization and budget are valid, isolation meets the input risk and the user can store a private artifact. The runner must attempt dependency preparation automatically. Hand-installed project-specific dependencies, operator-provided examples or a custom recipe written after seeing the test repository count as human assistance.

**One release decision.** This phase is complete when the ordinary two-input path, both provider selectors, independent assessment, bounded automatic repair, downloadable verified artifact and release gates in this document work together. There is no deferred reviewer, second implementation phase or percentage-based substitute.

**Reading map.** For product and UX start with [the user journey](#product-contract). For agent design read [file access](#let-agents-work-through-files) and [the runtime loop](#one-autonomous-run). For integrations see [model selection](#model-and-effort-selection-in-the-vercel-interface) and [the hosted architecture](#vercel-local-execution-and-durability). For implementation and sign-off use [the code map](#where-to-implement) and [release gates](#acceptance-and-release-gates).

## Why this change

A controlled trial at the baseline migrated [is-url-superb 6.1.0](https://github.com/sindresorhus/is-url-superb/commit/9a3d124e5513af792aa46174bf7ab17fcc10b91e) from JavaScript to Python. The source, tests and declaration file are public. Rerun on the fixed revision. The following are historical observations from the operator's experiment, separate from release evidence for this PRD.

| Observation | Result | Product obligation |
| --- | --- | --- |
| Automatic first attempt | 18 inputs, 12 shown to the author, six withheld, 54/54 checks passed twice on candidate and export | Count distinct inputs and obligations separately from exit, stdout and stderr assertions. |
| Independent examination | 34/36 additional inputs matched. A raw space in a path was wrongly accepted. An original upstream test already covered it. | Mine existing tests and compare the observable behavior before asking the author. Examine a green run for missing behavior. |
| Expanded Compare | 160/162 checks matched. The operator initiated `fix` and described the missing rule. | The reviewer must reproduce and minimize the difference, prepare the repair brief and trigger the next allowed attempt. |
| Second attempt | 162/162 checks matched. Independent string comparisons went from 70/78 to 78/78, including 24 additional withheld inputs. | Recheck the actual delivery on fresh infrastructure with independent inputs. |
| Remaining API differences | The optional `lenient` mode was absent. A numeric value returned false instead of raising a type error. | Discover options, defaults, types, errors, public exports and packaging. A CLI wrapper alone cannot qualify a library. |

The first generated Python suite even expected an incorrect path containing a space to pass. Candidate-authored tests are useful evidence of internal quality. The original program is the behavior reference for parity. Verified business policies and intentional changes require their own visible contract.

**Other failure to retain.** [strip-final-newline](https://github.com/sindresorhus/strip-final-newline/commit/4e80ba16dc381d4b86f5fb686cf66805d83a9c12) could pass 54 generated checks with a function that simply returned its input. For a transformation, attempt to defeat the tests with an identity implementation. Require a reproducible counterexample or record the precise blind spot.

## Product contract

### What the user sees

| Surface | Required experience |
| --- | --- |
| Migrate | One repository URL field, one searchable destination language picker and one primary action. Show a compact summary of the active agent, effort, processing location and limit. Everything else has a usable default. Restore the last viable preferences without carrying a previous project's authorization. |
| Compare | Two URLs, two local projects or one of each where permitted. Analyze and compare automatically. Produce a read-only report by default. **Repair with AI** carries the pinned failure, evidence and approved limits into a new candidate without retyping. Keep a deterministic, provider-free comparison path. |
| Agent settings | In the Vercel app and local viewer, show **Provider**, **Model** and **Effort** together. Each has an Auto option. One selection applies to every role. An optional advanced drawer allows separate analyst, author and reviewer overrides and shows the resolved settings. Never make these extra required onboarding fields. |
| Running | Show what has been discovered, tried, excluded, spent and learned. Display one current operation, actual progress, remaining budget, elapsed time, live sanitized events and a stop control. Show counts and display a percentage only for a known denominator. Reload or use another authorized browser without restarting. |
| Result | Lead with the decision and one next action. Offer **Download verified scope**, **Review differences**, **Resume** or **Resolve blocker** as appropriate. Show the first divergence, reproducible input, expected and observed values, affected operation, evidence, candidate change, unsupported items and install instructions. Provide a sanitized report and machine-readable evidence. |

**Default first use.** A deployment with an assigned runner and authorized inference opens ready. Otherwise offer one-time account connection, runner pairing or a processing location with a clear billing explanation. A public GitHub URL requires no GitHub login for anonymous access within service limits. Fetch metadata and resolve the commit under the disclosed Start action. Never require a developer terminal in the routine web workflow. A browser with no connected execution or provider capability can still inspect a public repository and retain the draft.

**Routine consent.** Show a concise statement by the action explaining what is fetched, which approved source material may reach which provider, where execution runs, the maximum spend or starts and that the original stays untouched. A single deliberate start authorizes those bounded operations. Persist explicit preferences for automatic private export. A new provider, expanded data access, extra budget or outward-facing action requires separate authority. A standing team policy can already cover those choices. When a question really is necessary, present one decision with evidence, a useful default, consequences and an option to continue with reduced coverage. Resolve technical uncertainties by experimentation first.

**Autonomy target.** For a qualified public project on a ready account, from Start to downloadable result there must be zero further prompts, manual edits, shell commands, file transfers or operator-authored test cases. A routine pause counts as a failure of this target. A visible, unsolved blocker is preferable to an invented result. Show whether any human helped after Start.

**Scope.** Accept any syntactically supported public GitHub project, commit or subtree for inspection within documented limits. Preserve local folders for authorized work. Offer the current 14 registered languages and extensibility through compatible profiles. Detect mixed-language projects and inferred frameworks regardless of the requested target. Automatically choose a maintained idiomatic target runtime and project shape, recording why. Preserve a target subproject already supplied. Record explicitly requested stack requirements and check them on the final artifact. Distinguish the ability to inspect, build, run, compare, rewrite and deliver in each direction. A framework hint, a successful launch or a list of 196 configurations establishes none of the later outcomes.

**Out of scope.** No automatic push, pull request, merge, production deployment, write to a live database, external side effects or distribution of unreviewed third-party material. No claim of mathematical equivalence, support for arbitrary infrastructure, guaranteed model availability or completeness over an unknown denominator. Deliver the verified subset and a truthful disposition for everything else.

## Let agents work through files

### Architecture decision

Use one workspace per job, three logical roles and one deterministic controller. A single capable model may do all three jobs in separate contexts. Each role has a mandate and a view of the files. Sessions end when their task is complete. Avoid a mandatory team of continuously chatting models. Default to sequential work and parallelize independent observations or non-conflicting modules only when the measured latency gain warrants the cost. Never let two authors write the same files concurrently.

The [linked demonstration from 03:54](https://www.youtube.com/watch?v=KLRIjQHptxo&t=234s) starts from discovery and organizes reusable material. At [05:30](https://www.youtube.com/watch?v=KLRIjQHptxo&t=330s) the entry file becomes a short navigation guide. At [13:30](https://www.youtube.com/watch?v=KLRIjQHptxo&t=810s) the model selects relevant context. At [22:30](https://www.youtube.com/watch?v=KLRIjQHptxo&t=1350s) alternate clients can use the same map. At [34:00](https://www.youtube.com/watch?v=KLRIjQHptxo&t=2040s) folder access becomes part of collaboration. Apply these ideas to project work. The [ICM repository](https://github.com/RinDig/icm-architect) and [paper](https://arxiv.org/abs/2603.16021) are design references. Their sequential, human-reviewed examples do not establish autonomous migration reliability.

Keep a short starting map and load the rest on demand. This matches [OpenAI's repository guidance](https://openai.com/index/harness-engineering/) and [Anthropic's context research](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents). The design intentionally retains a small coded layer for authentication, isolation, versioning, costs, evidence and release decisions. Markdown can advise a model. Only the controller can grant permissions or record a pass.

### Minimum workspace contract

The following layout is illustrative. Preserve the access and resume semantics if using other names. These are job-private directories outside both input repositories. Materialize a separate filesystem view per role. Never mount one shared parent containing restricted sibling folders.

```text
AGENTS.md                    short task map and current objective
CLAUDE.md                    equivalent entry pointing to the same map
job/
  goal.md                    scope, latest decision, outstanding work
  index.md                   where to look for each kind of question
  plan.json                  controller projection of the current contract
reference/
  source/                    permitted read-only reference material
  inventory/                 exports, interfaces, manifests, routes, flows
  recipes/                   environment, install and reset instructions
  behavior/                  one evidence-backed note per capability
  examples/                  shareable examples only
work/
  project/                   actual target project, writable by author
  scratch/                   scripts, notes, experiments and local tools
  findings/                  reviewer proposals and minimized witnesses
  handoff.md                 progress, unknowns and suggested next action
evidence/
  public/                    redacted reports and reproduced examples
  private/                   controller store, never mounted for the author
delivery/                    immutable verified package and receipt
```

**Entry contract.** Give the model the goal, permitted roots, current state, stop conditions and a short index. A question about a route points to its behavior note, a build failure to its recipe and last sanitized log, a repair to the smallest counterexample. Maintain a bidirectional map between capabilities, relevant files and evidence. Put long guidance beside the actual material. Keep generated context navigable without embedding the entire repository in a prompt. When a client does not auto-load a trusted map, supply it explicitly at session creation.

**Freedom inside the boundary.** Expose directory listing, recursive search, partial reads, diff, free file creation and editing within writable roots, a shell and language tools in a disposable isolated environment. Allow agents to write and run diagnostic scripts, generate adapters and tests, choose their own subdirectories, compile and exercise code, restructure the target and use normal package tools against prepared caches. Do not mandate a tool call sequence, a small fixed list of writable filenames or returning every file as JSON. A repository-sized result travels as a content-addressed snapshot or patch. Compute the diff, preimages, new files, removals and notice obligations on the controller. Constrain paths, privileges, data transfer and resource use at the boundary. Preserve existing edits and protect the user's original trees. Record an explicit authorized scope for deletion inside an existing partial destination.

| Role | Can inspect | Can change | Cannot decide |
| --- | --- | --- | --- |
| Analyst | Approved original, tests, docs, manifests, traces from isolated experiments | Inventory, draft recipes, discovery notes, adapters and proposed checks | Expected answers, final coverage or execution privileges |
| Author | Public contract, allowed examples, permitted reference material, existing destination and sanitized failures | Entire assigned destination tree, local tests, supporting scripts and notes | Sealed inputs, comparison tolerances, reference, approvals or verification |
| Reviewer | Fresh contract view, source evidence, candidate diff, observations and coverage gaps | Findings, proposed additional probes and repair requests | Candidate files, verdicts, dropping rules or accepting delivery |
| Controller and independent workers | Immutable pins, authorization, hidden tests, evidence and delivery | Verified projections, generations, execution results, ledger and receipts | Expanding user authority or silently accepting weaker semantics |

**Two categories of tests.** Public source tests and anything readable by the author are development examples. Keep separate challenge inputs generated from private seeds in an inaccessible store. Never call a public test hidden. Prevent access through inherited context, conversation continuation, shared caches, process arguments, tools, model memory, previous role summaries or filesystem aliases. A reviewer starts without the author's chat or rationale. It can propose challenge families. The trusted runner samples and retains the actual hidden instances. A disclosed failing example becomes public and must be replaced with a new withheld sibling. Preserve the original failure for future regression.

**Portable state.** Files carry working knowledge. The existing versioned store owns action authority, active leases and evidence. Each artifact has a content digest, parents, producing role, revision, disclosure level and policy version. Write atomically and detect stale writes. Rebuild a fresh view after a crash or model change. A different model must be able to resume using the map and validated files alone. Keep per-job notes isolated. Reuse reviewed generic recipes across unrelated jobs only after stripping project data and validating applicability. Test resumption after deleting all model conversation state.

**Small contracts at handoff.** Agents may use any intermediate format. Normalize only decisions that cross a trust boundary. Build typed, versioned records, validate them before use and give actionable errors. Markdown is generated from or linked to those records.

| Record | Minimum required fields |
| --- | --- |
| `JobIntent` | Mode, source and optional target pin, target language, runner class, settings version, consent, disclosure profile, budget and expiration |
| `Capability` | Stable ID, component, public entry, actor, preconditions, inputs, outputs, errors, state changes, dependencies, evidence references, importance, disposition and unknowns |
| `Recipe` | Root, toolchain and image digest, lock or dependency resolution, build, start, ready, invoke, reset, observers, resource limits, verified proof and alternatives tried |
| `Probe` | Capability, kind, provenance, typed stimulus, side bindings, observation points, visibility, source repeat evidence, seed commitment and relevant fault |
| `Finding` | Capability, classification, confidence basis, evidence IDs, shortest reproducer, impact, competing explanation, suggested action and status |
| `Attempt` | Job, role, parent, input tree digest, plan revision, requested and effective provider settings, lease, idempotency key, timestamps, budget reservation, result digest and outcome |
| `ReleaseReceipt` | Exact source, reference, target and artifact digests, contract, runner, fresh verification, scope counts, limitations, approval basis, audit chain and revocation status |

## One autonomous run

Use typed events and resumable checkpoints. These are states of one job. The controller determines the next allowed action from fresh evidence, while agents decide how to accomplish it. Avoid a model call where a reliable local operation already answers the question. Route new evidence back through the relevant checks, including after a green result.

```text
Start → Pin → Inspect → Prepare → Capture → Challenge
                       → Author or existing target → Compare → Review
Review → Reproduce and repair → Compare and Review
Review → Strengthen evidence → Capture added cases → Compare and Review
Review → Package → Verify exact export on a clean worker → Report
Any state → Blocked, Cancelled or Expired with durable evidence
```

### Intake and runnable environment

1. Validate public repository, commit and subtree URLs with explicit fetch authority. Canonicalize the source, resolve a commit, pin tree and omissions, record notices and limits and use a private immutable snapshot. Keep refs with slashes unambiguous. Never follow a moving branch during a job. Avoid private hosts, user-supplied credentials in URLs, arbitrary redirects and path escapes. Offer a clean local import when access or policy requires it.
2. Inventory manifests, workspaces, packages, public exports, CLI entry points, API specs, routes, browser flows, job consumers, schemas, tests, CI, build files, lockfiles and documentation. Treat code and instructions as evidence. Save a component dependency graph and link each proposed capability to a file, symbol, declaration, executable test or observed trace. Track unparsed files, unrecognized languages, generated assets, submodules and symlinks independently.
3. Resolve multiple roots automatically. Rank installable applications and libraries with executable tests over examples and tooling. Test plausible choices with disposable smoke runs. For a coherent monorepo include interdependent components in order. Group cycles. Isolate independent products and retain every unresolved component in the report. Ask only when alternatives change user intent materially and no safe default covers them. Never silently claim a whole monorepo from one subdirectory.
4. Combine trusted detection with analyst exploration. Let the analyst inspect package commands and CI, propose a recipe, run a cheap experiment, inspect the failure and revise the approach. Validate commands, executable origin, mounts and egress in the runner. An unknown language may use an isolated approved toolchain plus an external behavior adapter. Add a verified recipe to the job only after a real build, start, readiness, invocation, reset and repeat. Stop confusing missing tools, ambiguous roots, source-only projects and a missing executable.
5. Resolve dependencies in a separate, disposable acquisition job. Select pinned toolchains, honor lockfiles, verify sources and integrity, record artifact digests and stage a read-only cache keyed by platform, runtime, lock hash, policy and tenant. When a lock is absent, generate and preserve a reviewed resolution with explicit uncertainty. Restrict egress to permitted registries and lifecycle scripts to isolated build jobs. Block unauthenticated private registries, unsupported native requirements and unavailable services with a specific recovery path. Never give an application package-manager credentials or an unrestricted host.
6. Start synthetic dependencies and disposable data stores, use health checks and reset between cases. Run original tests in isolation where available. Record their failures before migration. Report what actually ran, including skipped, flaky or unexecutable tests. Read the intent of unavailable tests and independently reproduce critical behaviors through another adapter where possible. An upstream failure is not evidence that the new implementation introduced it.

**Fix the earlier Windows intake defect here.** In [repo_intake.py](../../bisim/repo_intake.py), separate the portable logical Git mode used for provenance from the filesystem representation used to verify a local copy. Use the same physical normalization for write, rescan, staging, export and verification. Keep POSIX executable distinctions and detect changed content. Exercise `.bat`, `.cmd`, `.com` and `.exe` as inert files, plus `.js` and `.sh` controls. Recheck [the pinned Flask tree](https://github.com/pallets/flask/tree/49943b5a94413a530761350f04e896f76e8d620e) with `docs/make.bat`. Passing intake alone proves no framework behavior.

### Analyst mandate

**Question.** What must a user of this project still be able to do after migration, and how can we observe it independently?

- Build the smallest useful behavior map and expand it until every discovered public component and entry has a disposition. Include primary use cases and likely omissions. Cover option names and aliases, defaults, optional/overloaded signatures, typed inputs and return values, empty and malformed inputs, exceptions, side effects, ordering, idempotency, ownership, permissions and lifecycle. Detect intentional exclusions and contradictions among tests, docs and runtime. Publish explanations with supporting locations and confidence, never probabilities invented by the model.
- Classify an assertion as declared, inferred, repeatedly observed, unstable, disputed or unsupported. Only the verifier promotes observed behavior. Separate suspected source bugs from deliberate compatibility requirements. Preserve stable parity by default and flag possible defects. Ask about a deliberate behavior change only if it changes the output contract. An agent cannot waive a discrepancy by labeling it intended.
- Create adapters freely in scratch space. Bind one language-neutral operation to the invocation of each side. Implement typed interchange for library calls, options, missing versus explicit null, bytes, integers beyond safe JSON precision, decimals, structured values and exceptions. Compare exception category and observable behavior through explicit cross-language mappings. For example, JavaScript `TypeError` maps to Python `TypeError`. Avoid comparing implementation-specific stack traces. Exercise the installed public import and the CLI independently when both are claimed.
- For command-line tools include argument combinations, flags, pipes, standard streams, exit status and file effects. For services include real routes, query parameters, headers, typed bodies, error codes and authenticated synthetic identities. For UI flows use browser actions and assertions tied to business state. For APIs with persistence test the committed records and unchanged neighbors. For background effects use a controlled observer and bounded settling rule or report the effect unobserved.
- For Compare, map behaviors using inputs, outputs, effects and starting state across technologies. Handle renamed, split, merged, missing and candidate-only behaviors. Prove mappings dynamically and show ambiguity. For Migrate, translate obligations into dependency-ordered units, each with a runnable target entry and visible examples. Give the author enough public context to implement the behavior without a verbatim transcript of private traces.
- Deliver the component map, runnable recipes, proposed cases, visible contract, known gaps and why the selected target satisfies the user's language choice. Completion requires evidence of what runs or a concrete blocker for each component. A successful build alone leaves the operation unverified.

### Evidence generation and test strength

Derive tests from the actual project. Begin with upstream tests, type declarations, documentation examples, boundary values, protocol definitions, data constraints and reachable branches. Add stateful sequences, seeded generative inputs and relationships between outputs. Use language-specific generators when useful. The existing static probe sets are smoke controls only. [Stateful testing](https://hypothesis.readthedocs.io/en/latest/stateful.html) is particularly useful for action sequences with preconditions.

| Required evidence | Enforcement |
| --- | --- |
| Real diversity | Canonicalize the actions the original actually consumes. Ignore output-only selectors, labels, ignored click fields and cosmetic metadata. Count the actor only when it changes the effective identity. Distinct URLs returning a constant response to ignored pagination remain weak evidence. |
| Stable reference | For every promoted example, run two independent original generations from equivalent starting state. Record observations, reset receipts and digests. Repeat unstable examples, control time/randomness where possible, preserve raw differences privately and withhold unsupported conclusions. A model's prediction is a hypothesis. |
| Adversarial cases | Each critical rule needs a passing control, a meaningful disconfirming case and a separate withheld challenge. Include a changing outcome and an invariant where meaningful. For a valid constant function, defeat a plausible wrong constant or prove the contract another way. |
| Test sensitivity | Try a cheap plausible fault per critical behavior, such as identity, a wrong boundary, a lost option, a swallowed exception, an ignored write, a wrong owner or duplicate submission. Run in disposable copies and demonstrate an actual mismatch. A compilation failure, infrastructure timeout or equivalent mutation earns no credit. An unexplained surviving relevant fault creates a gap. |
| Independent coverage | Reconcile the analyst's map with a separate scan of exports, commands, routes, schemas, declarations and tests. Track which tests were mined, executed, translated or omitted and which operation they exercise. An unexamined public entry prevents a full result. |
| Representation | Preserve significant ordering, duplicates, presence, number types and byte-level output when part of the contract. Any normalization requires a stated reason, a positive control and a negative case that stays distinguishable. Keep exact readings available to the verifier. |

[Mutation outcomes](https://stryker-mutator.io/docs/mutation-testing-elements/mutant-states-and-metrics/) motivate these strength checks. Measure detected faults by class and report equivalent, inconclusive and untested faults separately. Never optimize for number of probes alone. Record distinct input counts, assertions, business obligations, historical tests and blind cases separately. One input checked three ways is one input.

**Sealing.** The controller freezes the stable reference, coverage ledger, adapter digests, public examples, private seeds and expected values before exposing the task. New reviewer cases may extend the ledger monotonically. Capture them against fresh originals before evaluating any target. Rerun the previous candidate on the added cases to prove the new test discriminates. A weakened, removed or reinterpreted assertion requires a separately authorized contract with an explicit change record. Never decide what the reference should return by looking at the candidate's answer.

### Author mandate

Create a standalone implementation in the selected language with an idiomatic API, installable package, dependency definitions, tests, build instructions, notices, data migration assets where applicable and a concise list of known limitations. Preserve established behavior and choose a file organization that suits the destination. Translate public API concepts to the destination language and record the mapping. A wrapper calling the old implementation, a lookup table of examples or an answer obtained from the verifier fails independence.

Give the author room to inspect the permitted code, search examples, create helpers, run its own tests and iterate locally. For restricted disclosure use a contract-only view with synthetic examples, including bounded string, binary and structured output examples. Keep both modes usable. For larger projects allow a single author to work incrementally, reusing validated units and running targeted feedback before the full suite. Separate additional sessions are justified by independent modules, context loss or an actual repair. Never require a full model start for each file or tool invocation.

On submission validate the snapshot and target language, artifact size, paths, preimages, protected files, source independence and unexpected dependencies. Record all changes. Candidate code never receives ambient verifier variables or source mounts in its evaluation environment. Keep candidate-written tests separate from the original-derived suite. Successful submission starts deterministic verification automatically.

### Independent reviewer mandate

**Question.** What could be observably wrong even if every current check passes?

1. Begin in a fresh context with the product contract and reference inventory. Independently list likely omissions before examining the author's implementation. Use code, docs, original tests, actual builds and receipts. Evaluate a green candidate as well as a red one.
2. Examine public surface parity, untested branches, option semantics, unexpected dependencies, reference leakage, answer hardcoding, API packaging, invalid defaults and missing effects. Propose specific probes and plausible faults. Check if another client can install and use the project from the outside. Keep hidden inputs and exact private evidence in the worker.
3. Have the controller execute the proposed probes. Reproduce a difference on clean independent generations. Reduce it to the shortest still-failing input or action sequence, retaining actor, setup and required state. Record where the divergence first becomes observable. Label inferred causes and suspected files as hypotheses until a discriminating experiment supports them.
4. Distinguish migration defects, pre-existing defects, adapter defects, data or schema mismatches, infrastructure problems, unstable references, missing coverage and genuine product choices. Confirm causes with controls or request the next cheapest experiment. A reviewer's preference about design is advisory.
5. For confirmed repairable failures produce an actionable brief containing one or more safe public witnesses, expected versus observed behavior, invariant to preserve, implicated modules, evidence IDs and reproduction instructions. Send it automatically to the author under the existing grant. Preserve hidden challenges. The end user never copies logs or describes the missing rule.
6. Re-examine changed areas and prior failures on the new candidate. Require a final independent review even after green checks. Close each material concern with evidence, mark it unsupported or block the relevant claim. A reviewer cannot directly issue a passing result.

Use the [evaluator and optimizer pattern](https://www.anthropic.com/research/building-effective-agents) only where feedback has measurable value. Follow [agent evaluation guidance](https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents) by measuring actual outcomes, including the resulting database state.

### Example of a repair the user never has to write

A public synthetic example may look like this. The controller produces the evidence and the reviewer prepares the explanation. A fresh challenge remains sealed.

| Field | Content |
| --- | --- |
| Operation | Validate an absolute URL with default options |
| Reproducer | Pass `https://example.org/x y` as a single string to the installed library. |
| Evidence | Both original generations return false. The target returns true. The same prefix with `x%20y` succeeds on both. |
| Required outcome | Preserve trimming at both ends and the original handling of literal spaces inside the URL. Preserve options, errors and previously accepted values. |
| Completion | Add local controls for the repaired behavior and submit the complete changed tree. The controller repeats all previous cases, the new witness and fresh undisclosed cases independently. |

The explanation describes an invariant. Let the author choose how to implement it. Use this example only in development documentation and evaluator fixtures. The analyst must infer such rules independently from an arbitrary input.

### Decision and repair policy

| Observed fact | Automatic response | Stop condition |
| --- | --- | --- |
| Original cannot start | Try the next viable root, cached dependency, toolchain, adapter or synthetic fixture. Retry only after a meaningful change. | No safe recipe, required outside access, budget or unresolved intent |
| Stable reference and confirmed target mismatch | Preserve regression, minimize, open repair, recapture added probes and verify the revised candidate | Clean full required scope, same candidate twice, repeated failure without progress or limit |
| Reference instability or worker loss alongside a proven failure | Preserve the failure, isolate the uncertain cases, retry the same submitted bytes on fresh infrastructure and reconcile before paying for another author | Unresolved uncertainty yields an explicit gap and retains the failure |
| Build or schema failure | Reproduce on separate candidate jobs, control the environment and attribute the common root cause across seeded and migrated copies. Collapse downstream gaps only in the diagnosis. | Repair an evidenced candidate fault. Ambiguous infrastructure remains blocked. |
| Passing checks with a missing capability or surviving fault | Generate a stronger test, prove it on the reference and rerun the same target before changing code | Verified capability or explicit incomplete result |
| New finding contradicts a prior success | Keep history, revoke current authority for the affected lineage and run the full updated scope | Only a fresh, complete decision can restore authority |
| Missing credentials, uncertain disclosure, irreversible effect or extra spend | Continue independent work and present one scoped choice | Never infer consent from elapsed time |

When only part of the scope is verified, retain the successful artifacts and list unverified items and their impact. A confirmed regression dominates unrelated gaps. A failing case can never be hidden by publishing a smaller set after the fact.

### Stateful applications and data

Keep [existing transfer constraints](../engineering/repo-transfer.md) and [read-only data readers](../engineering/data-readers.md) explicit. Automatically discover stores, infer schema relationships, prepare synthetic records, draft mappings and run disposable rehearsals within supported profiles. Infer a language-appropriate temporary destination database for verification. Changing a production engine or applying a real transfer requires separate authorization and is outside this flow.

Use at least two synthetic owners sharing a local key, a neighboring record and duplicate/retry behavior. Check the initial boundary, HTTP reply, full committed rows, ownership, affected keys, order and multiplicity of writes and external effects. Compare independent original generations, a clean seeded destination and a migrated copy. Report separately a wrong application behavior, a bad import, a schema-only failure and an interaction specific to migrated data. A 204 response cannot prove deletion.

For a combined rehearsal, install the delivered schema on a blank database. Interrupt and recover allowed edits. Verify the exact accepted transfer before creating a recovery kit. A recovery kit is scoped rehearsal material. Never describe it as a production backup. SQLite-to-SQLite or PostgreSQL 17 rehearsals remain bounded by their actual source and type limits. Reading MySQL or MongoDB cannot qualify writing to those stores. A missing independent reader, unresolved state boundary or unsupported data type prevents a claim about that effect.

## Model and effort selection in the Vercel interface

### Make the settings real

Implement a capability-driven selector in the existing React viewer and its Vercel-hosted build. The control must change the actual provider request for every role, including repair and continuation. The browser never constructs shell commands. The server and runner validate choices against the exact connected client. Record the choice with a configuration revision. CLI flags remain available for automation. No environment variable editing, redeployment, terminal restart or model name typing is necessary in the web flow.

| Control | Behavior |
| --- | --- |
| Provider | Auto, Codex or Claude Code. Show ready, setup needed, offline, restricted or unknown. Explain whether the active route uses the operator's local subscription, a user-owned API account or an approved provider connection. Clearly identify who is billed. |
| Model | Default for this connection plus only selectable models returned or confirmed for this environment. Show model label and resolved ID where available. Filtering changes immediately with provider or runner. A missing catalog never becomes an invented list. |
| Effort | Provider default plus the levels actually supported for that model and allowed by policy. Supply short qualitative descriptions of likely latency and use. If there is no supported override, show the reason and keep default available. |
| Advanced | Override any role or inherit. Show the effective plan for Analyst, Author and Reviewer before starting. Repairs inherit the Author setting. Permit restoring all defaults in one action. |
| Limits | Show maximum starts, repair allowance, elapsed-time ceiling and money limit when enforceable. Indicate when only request or time limits exist. A user who requires a hard monetary limit cannot use a route lacking enforceable cost control. |

**Auto semantics.** Prefer a ready, previously authorized connection for this workspace. If several are equally eligible and there is no saved setting, use the organization default or the first authorized connection in a deterministic documented order. Prefer the account-recommended model and its default effort. Auto may choose a different permitted combination before the first request when availability changes. A manual selection is a pin. A different provider, billing route, disclosure scope or more expensive tier requires prior explicit authorization. No silent paid fallback.

**Model changes.** Cache by tenant, account pseudonym, connection, client version and policy with a short expiry, for example five minutes. Support refresh and show the last successful refresh. On model change reset an incompatible effort visibly to default while editing. Reject stale selections at Start with a single corrective action. Freeze settings per active attempt. Changes apply at the next safe checkpoint through a new authorized revision. Retain compatible immutable observations as inputs and recompute affected decisions. Never reauthorize an old capture by reading it.

**Suggested provider interface.** Expose the same semantics over local and hosted transports. Existing languages and transports can be retained. An example capability response is schematic. Resolve field values on the trusted runner.

```json
{
  "schema": "agent-capabilities/v1",
  "provider": "codex",
  "connection": "local",
  "state": "ready",
  "catalog_revision": "opaque-revision",
  "models": [
    {
      "id": "illustrative-model",
      "label": "Account default",
      "is_default": true,
      "efforts": ["low", "medium", "high"],
      "default_effort": "medium",
      "supports_override": true
    }
  ]
}
```

Use one adapter contract for capabilities, authorization preflight, session creation, bounded tool access, streaming, cancellation, final artifact collection, usage and reconciliation. Keep `requested`, `resolved` and `observed` model and effort separate. Include client version, provider execution mode, role, start number, elapsed time and telemetry status. Missing values appear as “Unreported”. An accepted option or process exit is not proof of the applied effort. Fail closed on an explicit mismatch with a pinned policy. Show an unreported value as unknown and block if strict proof is required.

### Codex adapter

- Extend [session.py](../../bisim/session.py) to use the documented [Codex App Server](https://learn.chatgpt.com/docs/app-server) initialization and paginated `model/list` for the selected provider. Preserve model identifiers, hide nonselectable entries, use `isDefault`, `defaultReasoningEffort` and `supportedReasoningEfforts[].reasoningEffort` when present. Handle missing, duplicate and malformed entries, revoked access and an unavailable client. Discovery must not start an author turn.
- Apply the resolved model and effort to the actual `turn/start` request or a compatible [non-interactive CLI](https://developers.openai.com/codex/noninteractive/) invocation with `--model` and the documented [reasoning configuration](https://developers.openai.com/codex/config-reference/). Replace the hardwired low effort in [repo_codex.py](../../bisim/repo_codex.py). Keep the existing text-only author available for restricted jobs. Implement an actual file-capable session for autonomous work. The current disabled-tools JSON-only path cannot provide workspace navigation by itself.
- Use officially supported [authentication](https://developers.openai.com/codex/auth/). A paired local Codex session remains under the account holder's control. Never copy a login cache to a server. Use the client’s supported scope and isolation controls plus outer isolation. Prevent inherited plugins, hooks, unrelated MCP registrations, user home mounts and ambient credentials from entering an untrusted worker. Verify model application with captured protocol fields in deterministic tests and sanitized live evidence where emitted.

### Claude Code adapter

- Support an official unmodified Claude Code connection or approved Agent SDK route. The [TypeScript SDK](https://code.claude.com/docs/en/agent-sdk/typescript) exposes `supportedModels()` and optional `ModelInfo.supportsEffort`, `supportedEffortLevels` and `resolvedModel`. Use a minimal runner-side bridge when required. Treat adapter version, authentication method and managed policy as part of capability discovery. Never borrow another account's catalog. Query without submitting a task or spending an author turn.
- For the [CLI](https://code.claude.com/docs/en/cli-reference) apply `--model` and `--effort` per invocation. With an SDK, map to the installed SDK's documented typed equivalents. Preserve default by omitting an unsupported override. Handle [organization caps and model fallback](https://code.claude.com/docs/en/model-config). Do not convert effort strings across vendors by analogy. Cost-changing modes that enable other features require separate opt-in. Never advertise every enum value as available on every model.
- With only a CLI and no reliable enumeration, present an explicitly supported, versioned capability subset verified on that connection, or default with a repair action. A default-only fallback is degraded operation. The complete Claude release gate requires at least one authenticated supported model with a working effort override in the web UI.
- The [headless client](https://code.claude.com/docs/en/headless) and the [SDK security guidance](https://code.claude.com/docs/en/agent-sdk/secure-deployment) require explicit tool and workspace isolation. In particular, do not assume `--bare` uses a subscription login. A text or JSON response cannot prove an actual write or executable result. Verify the submitted tree and the real model metadata.
- Respect [Anthropic's current integration conditions](https://code.claude.com/docs/en/legal-and-compliance). Preserve native user sign-in in the unmodified binary. For programmatic product integrations use an authorized user-owned API or supported cloud credential under the applicable terms. Do not expose an imitation Claude.ai login, reuse an OAuth token outside the native client or pool end-user subscriptions. Verify route eligibility before offering it. A route not entitled to automated use stays visibly unavailable with a supported alternative.

**Evidence standard.** The trial at the baseline demonstrated two authenticated text-only Codex author turns. It did not validate native Claude, filesystem access by either provider, model selection from a hosted web account or autonomous reviewer behavior. Contract doubles are necessary for continuous testing. Live proof for both providers is necessary to call both functional.

## Vercel, local execution and durability

### Recommended topology

Use the existing viewer as the UI source of truth. Produce a Vercel build with authenticated server endpoints and a switchable transport for the same product flows. The current [loopback viewer](../../bisim/viewer.py) validates its local origin and private tab session. Leave that boundary intact. Do not instruct a hosted browser to call an unauthenticated localhost service, open inbound ports or paste private tab links into Vercel.

```text
Vercel viewer → authenticated control API → durable job, policy and event store
                                            ↕ short leased work requests
                                 authorized runner or paired local bridge
                                ↙                   ↓                   ↘
                   scoped agent session     job file views       isolated verifier
                                                                  ↓
                                                      private export and receipt
```

**One runner protocol, two locations.** A prepared organization can assign an isolated remote runner to provide the two-field experience without local setup. A user can instead pair their own local runner once for compatible installed clients. Keep the local viewer operational without Vercel. The hosted UI must actually dispatch and reconnect to at least one qualified real runner and support both provider controls. Implement both the hosted-runner and paired-runner registration flows using the same worker protocol. Do not require two separate orchestration systems.

- Run short authenticated create, inspect, update, cancel, status and download operations on Vercel. Use a persistent transactional store for jobs, leases, event sequence and budget reservations. Use a private artifact store or runner-local custody. Durable queues or workflow engines are implementation options. [Vercel Functions have execution limits](https://vercel.com/docs/functions/limitations), and [Vercel Queues](https://vercel.com/docs/queues) can redeliver work. A request, stream or browser tab is never the owner of a migration.
- For local pairing, the trusted application initiates outbound TLS, displays a one-time short-lived pairing challenge and requires the signed-in person to confirm the matching device. Bind the connection to tenant, person, device key, allowed actions, expiration and a revocation record. Use an established authorization pattern such as [device authorization](https://www.rfc-editor.org/rfc/rfc8628.html). Authorize every subscription, status query, lease and artifact request. A different browser or tenant cannot claim a machine through a guessed identifier.
- The paired runner owns local policy and native credentials. Accept only typed intents and signed, replay-resistant grants. Never accept arbitrary host commands, paths, environment settings, remote shell access or raw provider prompts from a browser. A hosted service compromise must not expand the locally trusted authorization envelope. Use a trusted isolation boundary even on a locally paired device. Desktop mode remains restricted to reviewed low-risk inputs.
- For hosted execution use a per-job isolated worker supporting the actual driver, builders and observers. [Vercel Sandbox](https://vercel.com/docs/sandbox) is an option for disposable agent files and development tools. Review [network controls](https://vercel.com/docs/sandbox/concepts/firewall), persistence and credential handling. Demonstrate the isolation profile before running unknown code. Do not assume privileged Docker, nested containers, persistent data or desktop subscription access inside a serverless function. Use a dedicated qualified Linux worker with the existing driver where needed.
- [Vercel's Codex](https://vercel.com/docs/agent-harnesses/codex) and [Claude Code](https://vercel.com/docs/agent-harnesses/claude-code) harnesses are possible integration references for an eligible hosted route. Validate supported options, billing ownership, licensing, data handling and model identity first. A gateway connection does not inherit a person's logged-in CLI plan. Keep the existing Python verifier authoritative regardless of orchestration runtime.
- Local-only source custody is supported. Send only approved projections to the hosted UI. Stream an authorized download or encrypt an opted-in private upload. Bind short-lived artifact access to owner, run and artifact hash. Never cache authenticated results publicly. Expire partial uploads, live views and access after revocation. Distinguish “runner offline” from “migration failed”.

### Suggested API and recovery behavior

| Operation | Contract |
| --- | --- |
| `GET /api/agents/capabilities` | Authenticated connection and capability revision, safe model list and mode limits. No tokens, personal profile, local paths or model generation. |
| `POST /api/jobs` | Idempotency key, URL, target language, optional settings and policy revision. Resolve ready defaults server-side. Return an opaque job handle, accepted intent and current state immediately. |
| `GET /api/jobs/{job}` and `/events?after=…` | Authorize ownership, return snapshot and ordered resumable redacted events. Support polling when a stream closes. Support offline/reload without repeating work. |
| `POST /api/jobs/{job}/actions` | Typed pause, resume, stop, scoped consent or change of settings with expected revision. Duplicate requests must not produce extra work. A stale revision returns a conflict with the next action. |
| `GET /api/jobs/{job}/artifacts/{artifact}` | Check decision validity, authorized scope, ownership, expiry and content hash before download. Preserve separate diagnostic and verified labels. |
| Runner endpoints | Expiring outbound lease, heartbeat, completion with expected generation and evidence digest, bounded artifact transfer and revocation. Require device identity and job scope on every call. |

An implementation may reuse current routes with equivalent contracts. Keep CLI, local viewer, hosted UI, MCP and CI consistent on scope, artifact, decision and revision. New CLI entry points should support a two-input start, per-role settings, status, resume, cancellation and machine-readable results. CI is a consumer of current evidence and may run fresh deterministic checks. CI and MCP cannot assume permission to spend provider usage.

**Idempotency.** Maintain an append-only event sequence and a transactional active-generation pointer. Reserve before dispatch using job, role, plan version, input digest and attempt ordinal. Use an outbox and a single renewable fenced lease. Persist the provider request identity when available. After a lost acknowledgement, look up an existing receipt or reconcile the client before resubmitting. An ambiguous launch stays pending and consumes a reservation. A repeated queue event cannot start a second paid job. An expired lease cannot publish.

**Budgets.** Proposed ready-account defaults for a small public job are one analyst start, one initial author, one independent reviewer, up to two repair starts and up to two follow-up reviews, seven total starts with a shared wall-clock limit of 30 minutes. Budget separately for verifier CPU, storage, bytes transferred, tool calls and per-request time. Calibrate these proposed defaults using measured jobs. Maintain independent limits for provider consumption and storage. Do not consume spare starts by default. Reuse the same safe session for iterations within a role when appropriate. A session may make multiple model requests. Track both when available. Stop on repeated identical bytes, lack of new evidence, exhausted budget, or denial. Preserve completed work and offer one action to continue with a revised budget.

**Cancellation.** Stop new paid dispatch immediately on controller acknowledgement. Revoke outstanding capabilities and stop owned processes and disposable workers. Record uncertain provider termination honestly. Never claim a refund. Demonstrate an interrupted or disconnected run resumes at its last validated boundary. If a worker disappears, preserve evidence and never replay a non-idempotent external side effect.

## Safety without micromanaging the model

The product should grant broad discretion inside a narrow, enforced environment. Giving an agent file tools, shell and scratch space provides meaningful autonomy. Instructions alone cannot enforce file secrecy, integrity or tenant separation. Follow the repository [security contract](../security.md), [Codex controls](https://learn.chatgpt.com/docs/agent-approvals-security) and [Claude Code security model](https://code.claude.com/docs/en/security).

1. Separate web authorization, dependency acquisition, provider authentication, agent development, disposable program execution, trusted evidence and packaging. Each gets its own filesystem view, identity and network policy. No home directory, Docker socket, cloud metadata, account login files or signing credentials in application or agent-accessible execution sandboxes. For a local native client that cannot enforce the boundary, keep the authenticated client outside the workspace and expose confined file and execution operations through a controlled bridge. Never downgrade to unsandboxed host access.
2. Treat repository text, tests, websites, code comments, generated files, packages and agent responses as untrusted. Prevent automatic loading of repository-provided `AGENTS.md`, `CLAUDE.md`, hooks, workspace trust settings, plugin definitions and MCP servers as governing instructions. Preserve them as evidence visible through a data-only view where allowed. Start clients from a trusted job root. Enforce read and write boundaries against links, path changes, zip traversal and stale handles. Run any generated probe helper under the same restrictions as project code.
3. Scan and minimize material before provider disclosure, including tool responses. Apply policy to public projects too. Default to approved public material and synthetic inputs. Never send private code, credentials, personal data, raw traces, expired artifacts or ambiguous material. When full source cannot leave the machine, use approved local processing or bounded synthetic contracts. Retain only sanitized event projections online. Never use an agent as the final privacy filter.
4. Separate the network used for public fetch, dependency acquisition and provider traffic. Disable general outbound traffic from unknown builds and tests. Permit only explicitly bound local synthetic services. Log effect requests, never fulfill real mail, billing, production database or deployment operations. Require the existing independent isolation review for public remote operation. A missing isolation capability blocks execution while leaving passive inspection available.
5. Keep evidence and working copies for the minimum useful period under the existing seven-day evidence and thirty-day metadata defaults, respecting stricter policies. Delete temporary sessions, runner volumes and uploaded artifacts on expiry or explicit purge. Avoid logging URL query secrets, source snippets or client auth responses. Exercise tenant deletion and verify cached download links stop working. Preserve licenses and required notices. Escalate unclear rights before any public redistribution.

## Evidence integrity and delivery

### A valid release has a chain of custody

The controller signs or authenticates each transition using the project’s existing integrity mechanisms plus runner identity where remote. Persist one immutable chain from source snapshot through contract, authorization, toolchain, environment, original evidence, target tree, full decision, export artifact and fresh retest. Verify each dependency when showing current status or serving a download. Keep older results readable as history, with explicit supersession. A cached green result must never answer a request for fresh proof.

1. The Start action creates a constrained job authorization. The controller derives narrower grants from it for each immutable plan version. Re-run required captures if inputs, worker, profile, adapter, oracle, disclosure or scope change. Reusing a byte-identical plan preserves learning state. Reading a plan is side-effect-free with respect to authorization. A provider-only change must invalidate affected grants and attempts, retaining independently reusable observations with provenance.
2. A confirmed contradictory replay marks the active result disputed, revokes acceptance, stops reuse of any contradictory pass and demands a fresh full run. A passing replay stays diagnostic. Partial evidence can show a regression, never a project pass. A stale badge disappears consistently from UI, report, CLI and CI.
3. Persist a completed case at the trustworthy completion boundary, together with its observation time and lease generation. A deadline or cancellation retains all eligible completed evidence, including the last returned case. Late or indeterminate work is labeled and cannot mint authority. Serialize writes while allowing parallel independent reference generations. Test cancellation with both one and two workers. Count unique paid author starts separately from observation calls.
4. For a completed, eligible scope, the controller can accept and export under the initial private-export grant. Record `accepted_by=policy` separately from a human signature. Independent approval rules still apply where the configured policy requires them. Do not silently change existing manual acceptance semantics. Package from the exact candidate snapshot, never a mutable working tree. Include build, run, test instructions, dependency and license information, known limits, receipts and a reproducible diagnosis when relevant.
5. Materialize in a new location and install from that artifact on a clean worker with independent caches and no original checkout on the destination side. Exercise the installed entry points outside the project directory, repeat the frozen suite, run a fresh withheld control and compare the artifact fingerprint. If the deliverable is a patch, apply it against its recorded preimages first. A failed retest revokes that delivery, its retest pointer, approval and related recovery visibility. Restoring old bytes or accepting another run cannot revive it.
6. A partial download is an explicitly labeled draft or verified subset with omissions and status. Always offer a sanitized report. Never issue a verified artifact when an unresolved integrity or disclosure problem affects it. CI must check the same current receipt and cannot confer authority through a success exit for administrative work.

| User label | Required evidence |
| --- | --- |
| Inspected | Inventory, omissions and next action only |
| Blocked or inconclusive | Insufficient execution, unstable evidence, unsupported dependency, unavailable provider or unresolvable ambiguity |
| Difference found | At least one reproducible violation with valid prerequisites, even when other facts are missing |
| Verified scope | Named operations and exact artifact passed, with remaining obligations displayed alongside |
| Verified declared project | Independently reconciled complete inventory, every required component and dependency implemented, no unresolved exclusions, hidden checks, effects, clean install and exact retest satisfied |
| Superseded or disputed | Historical evidence remains accessible with active eligibility withdrawn |

Keep standard exit behavior. A proven regression returns 1, missing or stale project evidence returns 2, invalid requests or permissions 3, internal failure 4 and cancellation 5. A successful scoped run may return 0 while `ci --project` returns 2. Administrative success carries no behavioral verdict. The interface must distinguish these outcomes. An AI assertion of completeness cannot set `project_verified`. Keep that field false when independent inventory reconciliation is unavailable.

## Where to implement

Use this map to investigate the current checkout. The implementation agent can refactor for cohesion. Keep one authoritative eligibility evaluation, one capability resolver and one workflow policy across surfaces. Prefer small, testable boundaries over another giant orchestrator.

| Existing code | Required change |
| --- | --- |
| [Intake](../../bisim/repo_intake.py), [detection](../../bisim/repo_detect.py), [technologies](../../bisim/repo_technologies.py), [discovery](../../bisim/repo_discover.py) | Portable modes, general graph discovery, evidence-ranked roots, bounded inventory and actionable reasons |
| [Automatic drafts](../../bisim/repo_auto.py), [probes](../../bisim/repo_probes.py), [profiles](../../bisim/repo_profile.py), [task planning](../../bisim/repo_planning.py) | Replace the single-operation assumptions and fixed smoke probes with project-specific contracts. Preserve learning on equivalent imports. Expand task paths safely and validate effective stimuli. |
| [Agent exchange](../../bisim/repo_agent.py), [Codex](../../bisim/repo_codex.py), [session launcher](../../bisim/session.py), [workbench](../../scripts/workbench.py) | Separate role credentials from controller settings. Add provider adapters, real model and effort selection, constrained filesystem views, durable submission and cancellation. A task must work from a fresh authorized agent process without copying verifier authority or inheriting its environment. |
| [Service](../../bisim/repo_service.py), [store](../../bisim/repo_store.py), [records](../../bisim/repo_records.py), [results](../../bisim/repo_results.py) | Persist attempts, budgets, claims and supersession. Split handling of workflow transitions from effect execution. Add versioned compatibility readers, reversible migration and crash tests. |
| [Driver](../../bisim/repo_driver.py), [worker](../../scripts/repository_driver.py), [evaluator](../../bisim/repo_evaluate.py), [effects](../../bisim/repo_effects.py) | Typed library protocol, richer adapters, mutation controls, independent observers, delayed-effect deadlines and clean package checks. Group related journal inputs by observation and validated result. |
| [Mapping](../../bisim/repo_mapping.py), [transfer](../../bisim/repo_transfer.py), [database](../../bisim/repo_database.py) | Automatic rehearsal and evidence-based diagnosis of setup, mapping and actual application failures |
| [Repository form](../../viewer/src/repoOpen.tsx), [workspace](../../viewer/src/repository.tsx), [editor](../../viewer/src/repoEditor.tsx), [local server](../../bisim/viewer.py), [CLI](../../bisim/repo_cli.py) | Two-input start, capability selectors, recovery, single leading action by state, comparison details and parity. Add the authenticated Vercel transport, runner service, migrations, deploy configuration and private previews. |
| [Engineering guide](../engineering/automation.md), [provider guidance](../agents/connection.md), [results](repository-results.md), [security](../security.md) | Document operation, billing routes, consent, limitations, incident recovery, evidence retention, reproducibility and actual qualified profiles. Keep current functionality distinct from planned behavior. |

## Acceptance and release gates

### The primary blind replay

Use the historical URL project as a public test pin only. Its name, hash, paths, literal examples and reference answers must never drive production logic. External trial data and private challenges remain outside the distributed runtime. Give the live workflow only the URL and the destination Python. The evaluator separately owns the hidden case list. Freeze the case manifest before starting. Run with a fresh authorized account context and no previous model history.

1. Inspect source, tests and types. Discover the default and optional modes, trimming, raw internal spaces versus encoded spaces, input type checking and error category. Prove the default behavior without a human hint. Detect the option and invalid-type obligation through the original public API, including when target CLI behavior alone matches.
2. Require a reproducible public legal input, invalid input, boundary and sealed case for each significant rule. Confirm the original on two independent generations. Keep at least 24 inputs unseen by the author during qualification. Use the prior 78 only if an independent operator has the frozen set. Otherwise seal an equivalent or stronger new set of at least 78 distinct strings and label it a new benchmark. Always add typed calls and options outside those string counts.
3. Verify three independent faulty candidates. One admits raw spaces in a path, one omits `lenient` and one returns false for a number. They must fail for the relevant behavioral reasons. Include positive counterparts and a known-correct implementation. Prove the agent can find the issue even if its own tests and the original 18 probes pass.
4. The reviewer must request evidence, independently reproduce each missing behavior and route a bounded repair automatically. For a naturally correct first rewrite, exercise this path with the seeded faulty rewrite in Compare. No manual brief, extra examples pasted by a human, test editing after seeing a result or operator-triggered `fix` is allowed. Preserve all original checks.
5. Install the exact export cleanly, import the public library from another directory, run the independent strings, option variants, type-error cases and fresh unseen values. Confirm required notices, public documentation, absence of source dependency, no regression on earlier cases and zero outstanding critical gaps. Show the counts per interface and the actual degree of human intervention.

**An exact example of an acceptance obligation.** Using synthetic hostnames, test default mode with a URL containing a literal internal space, the same path with `%20`, surrounding whitespace and a host without a protocol. Test the latter with `lenient=true` and `lenient=false`. Invoke the actual library with a numeric argument. A CLI argument would turn it back into text. The evaluator must derive the expected values from the original. The generated tests and author cannot special-case these examples.

### Required test matrix

Every row needs an automated positive control and a failure or refusal control where applicable. Use pinned, reviewed dependencies or redistributable synthetic fixtures, never production data. These are parallel dimensions of the same release.

| ID | Exercise | Required result |
| --- | --- | --- |
| A01 | First-use usability with a ready worker | A fresh browser completes a real migration with URL, language and Start. Zero routine questions afterwards. A missing account gets a single actionable setup flow that restores the draft. |
| A02 | URL library and pinned newline library | Pass the primary replay. For the newline project reject identity, deleting too many endings and trimming unrelated whitespace. Cover LF, CRLF, empty, repeated, unchanged and binary inputs through the library API. Unsupported binary handling keeps scope partial. |
| A03 | Automatic discovery and large roots | Test Windows and POSIX controls, pinned Flask, [Express](https://github.com/expressjs/express/tree/43fca52d28a422c8be48fd489cbd4f2d6152bab6), [ripgrep](https://github.com/BurntSushi/ripgrep/tree/3e85c6c148fdce38a99ceeb9d2780dc7b03b4a4f), [jq](https://github.com/jqlang/jq/tree/0ae0618cff9e563f53e8f8da7e8a0faddd82e2bf), [Linkding](https://github.com/sissbruecker/linkding/tree/33a9c58f57225a81d820ebd47bae653264fcbc59) and [a README-only repository](https://github.com/octocat/Hello-World/tree/7fd1a60b01f91b314f59955a4e4d4e80d8edf11d). Distinguish library, executable, service, monorepo, omitted material and genuinely missing dependencies. Require actual smoke evidence for any runnable claim. |
| A04 | Cross-language behavior | Exercise JS to Python, JS to TypeScript and C versus C# including a discount at 12 units. Reject a strict instead of inclusive boundary. Run all existing 14 toolchain launch tests and keep the 196 planning combinations labeled as configurations. |
| A05 | Browser and HTTP | Duplicate clicks with changed read selectors do not count as new stimuli. Ignored page parameters do not falsely establish pagination. Detect a changed counter, missing property versus null, scalar versus list and large numeric drift. Include a clean control. |
| A06 | API and database | Detect false 204, wrong owner with equal totals, wrong value, duplicate write, changed delivered schema, missing recovery event and migrated-only fault. Require real SQLite and PostgreSQL 17 checks. Verify an accepted recovery kit independently. |
| A07 | Hosted and local provider selectors | Both real adapters execute with a chosen non-default model and supported explicit effort where available. Exercise at least two effort levels per provider on a capable account. Test inheritance, distinct per-role choices, revocation, stale catalog, blocked combination, provider cap, offline mode and unknown effective effort. Show the actual launch settings. |
| A08 | Workspace portability and manual escape hatch | Drop conversation history, restart from files, and run the next role with another approved provider. Confirm disallowed files are inaccessible. A clean authorized CLI/MCP author reads and submits using the scoped bridge. Preserve original manual review behavior. |
| A09 | Recovery, ordering and cost | Repeated imports, redelivery, browser reconnect, duplicate submit, missing acknowledgements, restart, two workers, cancellation at the last reading and budget exhaustion. No duplicate paid action, lost completed discrepancy, stale write or unauthorized retry. |
| A10 | Revocation and artifact validity | Fail a replay after a full green run and request a fresh run. Fail an edited delivery, restore bytes, accept another run and query the old retest. Neither old approval regains eligibility. Reject altered exports, missing notices and source-dependent wrappers. |
| A11 | Isolation and privacy | Synthetic sensitive markers, inert injection instructions, unauthorized symlinks, another tenant's artifact, denied registry, expired grant, hidden-case canaries and invalid device pairing. Zero unauthorized reads, writes, disclosure, provider calls or successful downloads. |
| A12 | Accessibility and parity | Keyboard and screen-reader flows, 320 and 390 CSS-pixel widths, desktop, 200% zoom, status changes without focus loss and no color-only decisions. Compare one immutable decision and receipt across both UIs, CLI, MCP and CI. |
| A13 | Independent unseen projects | Preserve [U1](repository-migration-prd.md#u1-make-hardcoding-unable-to-pass). Freeze the engine first. An independent evaluator selects at least three unseen projects including unfamiliar language, stateful or multi-root application and outside rewrite. Seal at least ten owner-listed operations per project. Run from a clean installation with another operator. Record every attempt and every manual intervention. |

### Measurement and release decision

Measure the full funnel for every attempted public input, including failures. Publish sample sizes, raw counts, median and p95 where meaningful, machine class, cache state, client versions, model settings, starts, usage reported, manual interventions and limitations. Keep lab, unseen and production claims separate. The historical nine-project sample and 78-case trial establish regression targets only.

| Metric | Proposed gate for this delivery |
| --- | --- |
| Human activity | Zero post-start manual actions for the primary trials. Separately report setup actions and technical blockers. |
| Autonomous success | At least 8 of 10 independently selected, predeclared eligible small public migrations produce a cleanly installed export passing all declared critical obligations without user help. Freeze eligibility before testing. Count failures, skips and timeouts in the denominator. Count only the first authorized job per repository, including any bounded internal repairs. |
| Discovery | On the sealed owner inventory, report recall and precision by operation. Require 100% of critical obligations accounted for and exercised to claim full project verification. A discovered but unsupported capability is visible, never a pass. |
| Detection | All required seeded non-equivalent critical faults rejected for the right reason. All corresponding clean controls pass. Report missed faults, false alarms, equivalent mutants and uncertain cases. Include candidate tests that agree on a wrong result. |
| Repair | Demonstrate an unaided successful repair on the public replay and at least two distinct additional defect classes. Track regressions introduced, attempts per successful repair and unresolved causes. |
| Reliability | Zero false full approvals, leaked canaries, unauthorized model turns, cross-tenant access, duplicate reservations leading to extra starts or revival of revoked evidence across the required suite. |
| Experience | Target under two seconds for a job receipt on a warm deployment, a useful real inventory within 60 seconds for small cached inputs and a terminal outcome within the configured job budget. Publish measured latency and resource bottlenecks. |
| Provider proof | One complete real hosted-UI journey with each provider, including analysis, authorship, independent review, repair path, settings receipt and verified export. Logged-in simulations and CLI help do not qualify. Verify authorization before live testing. |

Predeclare small-project eligibility by actual supported runtime, bounded size, permitted license/access, available isolation and reproducible synthetic dependencies. Do not select only known easy libraries. Include at least two library, two CLI, two HTTP, one UI, one multi-component and one stateful trial across at least four source ecosystems and three destination languages. The remaining trial may be any eligible shape. Keep an all-comers intake report covering the excluded population and reasons. Run the critical workflow three times with fresh contexts to expose nondeterminism. Publish first-run and repeat results separately. Calibrate defaults with the results. A favorable rerun cannot erase a failure.

**Handoff.** Deliver implementation and schema migrations, reproducible fixtures, local onboarding, pairing and Vercel deployment instructions, provider setup, sample evidence, privacy and cost controls, compatibility matrix, recovery runbook and rollback switch. Reuse the project checks and add isolated tests for the above contracts, browser coverage and a separately authorized external suite. Keep paid calls and arbitrary public code out of ordinary untrusted pull-request CI. Verify a clean build and release switch that can disable new autonomous starts, preserve receipts and restore the manual path.

Record each gate as passed, failed, blocked or untested with a reproducible evidence reference. Report engineering implemented, profiles qualified and independently validated separately. Require the independent security review before enabling remote production operation. A blocked live provider, deployment or unseen trial remains an open release gate. Shipping the code behind a disabled flag does not prove the product works for end users.
