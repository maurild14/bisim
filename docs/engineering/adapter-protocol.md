# Library adapter protocol

Two synthetic programs answer the same question. How many copies become available after the library processes the same return twice? Python counts distinct returned loans. Node.js reads a batch file and applies transitions to its loan map. The second operation should release zero additional copies.

## Trust and installation

The [local catalog](../../bisim/adapters.py) accepts only `python` and `node`. Each entry fixes the script name and SHA-256 of the reviewed bytes. Installation binds the script digest, runtime executable digest, protocol and required capabilities in a private local grant. It performs no download or build. Revocation removes the grant. The runner checks authorization before starting and again before returning evidence. It rejects altered source, stale plan digests and unrecognized adapter IDs. Reinstall after a trusted runtime update.

```sh
bisim project adapter install python --confirm
bisim project adapter install node --confirm
bisim project compare --case changed --confirm
bisim project adapter revoke node --confirm
bisim project adapter revoke python --confirm
```

The changed case deliberately exits with code 1. Revoke both grants when finished.

Use a trusted OS account, Python installation, Node.js 24 installation, absolute executable search directories and private state outside all project trees. These programs run with local account privileges. The process boundary does not isolate arbitrary code. An independent [isolation review](../security.md) remains required for other programs. Do not add a checkout to the executable search path.

## One invocation

1. The runner starts a new process in an empty temporary directory containing only the verified program and, for Node.js, `returns.txt`. The file holds one synthetic loan key per line, matching the request exactly. The runner supplies no project paths, credentials, inherited runtime options or shell commands.
2. Write one canonical ASCII JSON request of at most 1,024 bytes including the final LF to stdin, then close stdin. Keys are sorted, with no spaces outside strings. All fields are mandatory. The request below uses an illustrative deadline. Set a fresh Unix millisecond deadline and 32-character lowercase hexadecimal ID for each invocation.

```json
{"cancel":"terminate","capabilities":["reset","invoke","observe"],"case":"control","deadline_ms":1900000000000,"id":"11111111111111111111111111111111","operation":"library.return","returns":["north/17","north/17"],"schema":"adapter/v2"}
```

3. Check the version, deadline, inputs and all three required capabilities before invocation. Reset the fixture. On success, use the request ID as the reset receipt for this single-use process. On reset failure return a null receipt and no facts. Never perform the operation after a failed reset.
4. Write one UTF-8 JSON reply of at most 4,096 bytes including the final LF to stdout and exit with status zero. The runner discards stderr. A nonzero exit, extra reply, duplicate key, wrong ID, missing capability, unexpected field or unsupported value invalidates the observation.

```json
{"schema":"reply/v2","id":"11111111111111111111111111111111","operation":"library.return","capabilities":["reset","invoke","observe"],"reset":"11111111111111111111111111111111","facts":[{"rule":"available","type":"integer","value":1}]}
```

5. The runner enforces a monotonic deadline of five seconds by default, up to thirty seconds. Cancellation terminates the one-shot process. The runner waits for exit, closes pipes and removes scratch files on completion, cancellation, protocol failure and timeout. Adapters must never spawn descendants. This profile supports no persistent sessions, network operations, chunking or caller-selected file paths.

The packaged JSON Schema 2020-12 contract is `bisim/adapters_data/adapter.schema.json`. Both peers also enforce wire constraints outside JSON Schema. Examples include request canonicalization, integer tokens without decimals or exponents, matching IDs and byte limits. An empty fact list means missing evidence. A receipt covers only this fresh synthetic fixture and cannot prove persistence in a separate system.

## Conformance kit

Run the [adapter tests](../../tests/test_adapters.py) in a trusted checkout with Python and Node.js 24 on the search path.

```sh
python -m unittest discover -s tests -p test_adapters.py -v
```

| Case | Expected observation |
| --- | --- |
| `control` | One released copy |
| `changed` | Two released copies because the implementation mishandles a retry |
| `missing` | No observation of availability |
| `reset-failed` | No invocation or reusable state |

The kit exercises both programs independently. It also tests altered grants and binaries, cancellation before and during execution, deadlines, scratch cleanup, malformed frames, oversized output and failed processes. A skipped Node.js test leaves the cross-language check open. To develop a new implementation, use these fixtures in a separate trusted test environment. Treat any catalog change as an execution policy change subject to review.
