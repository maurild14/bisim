# Inspect a project without running it

Use a trusted Bisim installation **outside** the folders under inspection. Work on stable, local copies with no concurrent writers. Inspecting a folder reads its metadata. It cannot install dependencies, run a build, contact an endpoint or authorize a replay.

```sh
bisim project inspect --source .
bisim project inspect --source library --source-component services/returns --target rewrite --save
bisim project show RECORD_ID
```

Omit the target to collect the source alone. Supply a relative directory with either component flag to limit that side to a subtree. `--save` writes a private record separate from both folders. Keep IDs and fingerprints local. They can link repeated observations.

## Choosing the input

| Input | Identity and scope |
| --- | --- |
| Directory | A digest of the selected marker names and bytes within the subtree. Changes to other files stay invisible. Never use this fingerprint as a build identity. |
| Directory with `--source-rev` or `--target-rev` | A full lowercase 40-digit Git commit ID and its selected metadata. Bisim reads verified objects through a temporary bare Git directory. The trusted Git client receives no repository configuration or filters. Only local, self-contained SHA-1 clones with a real `.git` directory qualify. |
| `image:sha256:HEX` | An immutable digest with 64 lowercase hex digits. No daemon access, pull or unpack. The stack remains unknown. |
| `image:description.json` | An operator declaration with a required `digest` of the same form. |
| `endpoint:description.json` | An operator declaration with an HTTP or HTTPS `url` and optional SHA-256 `release`. Missing release identity stays visible. No health check runs. |

An example endpoint description follows. Use synthetic data only. Omit credentials, query strings and fragments. Neither description accepts extra fields or commands. Both allow an optional ecosystem, numeric version string and up to 64 known dependencies from the [detector](../../bisim/inventory.py).

```json
{
  "url": "https://library.invalid",
  "ecosystem": "python",
  "version": "3.12",
  "dependencies": ["flask", "psycopg"]
}
```

## Reading the graph

Each directory with recognized metadata becomes a component. IDs follow sorted directory order within this inventory. Ambiguous or invalid inputs remain `conflict` or `unknown`. A declaration has status `declared`. A `detected` marker indicates a hypothesis only. Review its evidence and the proposed lifecycle before planning a run. None of these states proves readiness or grants execution.

The inventory exposes marker types, restricted numeric versions, curated dependency names and hints for workers, stores, tests and entry points. `versions` lists package or operator versions. `runtime_versions` lists supported runtime constraints such as a Node engine range or a Go version. Other dependency names become a count. A directed edge connects a dependent component to a uniquely named package in the same ecosystem, with the declaring marker as evidence. Private names, directories, raw scripts, URLs and arbitrary manifest values stay out of the record. A name match can still refer to an external package. Confirm bindings independently.

The scan skips links, known generated and vendored directories, submodules and external includes. It stops on more than 8 levels, 8,192 entries, 128 markers, 64 KiB per marker or 2 MiB of marker data. Git also limits tree bytes to 2 MiB, commit size to 64 KiB and object store inspection to 65,536 entries. Use a smaller subtree or a clean local copy when a limit blocks inspection. On Python 3.10, TOML markers remain unresolved without the agents extra.

## Synthetic X1 exercise

Run `python -m unittest discover -s tests -p test_inventory.py -v`. The [labeled corpus](../../tests/test_inventory.py) exercises eight ecosystems across 24 synthetic repositories, including monorepos and misleading metadata. The test blocks subprocesses, name resolution and sockets for the directory scan. A second test creates a pinned commit in each repository, corrupts its checkout configuration and requires the same inventory from Git objects. Results count required components per ecosystem and per repository. Two unsupported services remain in the denominator. Both modes find 31 of 33 required components (93.9% recall) with 31 correct detections out of 31 predictions (100% precision). These are metadata fixtures. Real project qualification and runtime isolation review remain open.
