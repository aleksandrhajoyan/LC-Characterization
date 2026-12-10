# Decisions Log

> **The architecture is NOT approved.** v0.1 is a proposal awaiting professor
> review.

Statuses: **ACCEPTED** = a confirmed fact or scope boundary given by the
project. **PROVISIONAL** = a proposed design choice, open to change.
**OPEN** = a question that has not been resolved.

## Accepted facts and scope boundaries

| ID | Item |
|---|---|
| A1 | Project goal: a multi-agent AI system for automated optical characterization of a voltage-controlled LC scattering cell, treated as a black box. |
| A2 | Hardware: Meadowlark phase-only SLM 1920×1152; ALKERIA Celera camera; RIGOL DG812 signal generator (future PyVISA control); Coherent Viper-V5 532 nm laser; LC scattering cell. Remote access via RustDesk. |
| A3 | Optical setup conceptually similar to Fig. 2 of Rafayelyan et al., *Phys. Rev. X* 10, 041037 (2020). |
| A4 | **Transmission Matrix Retrieval is OUT OF SCOPE**; another student is responsible for it. |
| A5 | First deliverable: an architecture diagram (agents, communication, tools, workflow and feedback, human supervision, integration boundary). |
| A6 | The system must be integrable in the future with the lab's Chief Orchestrator platform. |
| A7 | Current phase is documentation only. No agents, code, or device integrations. |

## Provisional architectural decisions

| ID | Decision | Rationale |
|---|---|---|
| P1 | Nine components: Human, Local Orchestrator, Scientist, Experimentalist, Coder (optional), Executioner, Analyst, Scientific Reviewer, and Hardware Safety Gateway. | Separates scientific reasoning, planning, execution, analysis, and review. |
| P2 | The Local Orchestrator is deterministic (non-LLM) and is the hub for all agent communication. | Auditable routing, state, and approvals. |
| P3 | Agents exchange structured artifacts ([DATA_CONTRACTS.md](DATA_CONTRACTS.md)) rather than free chat. | Traceability and validation. |
| P4 | A deterministic Hardware Safety Gateway with a default-deny policy sits between the Executioner and all devices. | LLM output must never reach hardware unchecked. |
| P5 | Real execution stays disabled until specifications, safety rules, and approval workflows are validated. | Safety. |
| P6 | Mandatory human approval (H2) before any real-world execution, including after feedback loops. | Human supervision of physical actions. |
| P7 | The Coder is optional, sandboxed, and never controls devices. | Not on the initial critical path; limits risk. |
| P8 | The Local Orchestrator is the only integration point with the Chief Orchestrator. | A clean, replaceable boundary. |
| P9 | No orchestration framework, LLM provider, or SDK is chosen yet. | Avoids premature lock-in. |

## Open questions for professor review

1. Is the agent split right? For example, should the Scientist and
   Experimentalist merge, or should the Analyst and Reviewer merge, for a
   first prototype?
2. Which characterization metrics are the priority for the first study
   (response vs. voltage, switching dynamics, speckle statistics, or others)?
3. Which human checkpoints are mandatory beyond H2? Who may grant approvals?
4. Which devices may software control at all? In particular, the laser:
   should it be monitored only, or never controlled by software?
5. Who defines and validates the hardware safety limits (LC cell voltage and
   frequency, laser power, SLM, camera exposure)? Where are the device
   specifications documented?
6. What interface, protocol, and authority will the Chief Orchestrator
   integration have? May it approve execution?
7. Is a simulated or dry-run execution mode expected before real execution?
8. Data management: where are raw data stored, and what formats and
   retention rules apply?
9. Are there constraints on LLM providers or on running models locally?
10. How should operation over RustDesk (remote access) relate to on-site
    supervision during real experiments?
11. Is there an interface with the Transmission Matrix Retrieval work (shared
    data or setup time) that should be coordinated?
12. What is the expected minimum working prototype after architecture
    approval, and what observable, measurable criteria will determine whether
    that prototype is successful? The first requested deliverable is already
    the architecture diagram (A5); this question concerns the subsequent
    implementation phase. No MVP scope or evaluation criteria have been
    approved yet.

## Operational decisions — 2026-11-26 (C07-STATE-CHECKPOINT)

The earlier entries are preserved as the historical v0.1 decision record.
The current architecture direction remains **PROPOSED v0.2** in
[docs/ARCHITECTURE_V02_DRAFT.md](docs/ARCHITECTURE_V02_DRAFT.md); positive
professor feedback is reported, not blanket implementation or experiment
approval. In particular, A7 describes the earlier documentation-only phase;
C04A has since added an offline validator and tests. P9 does not negate the
later vendor SDK inventory below or select a runtime framework. These dated
operational decisions do not migrate the historical architecture or contracts.
Laboratory facts below are supplied verified C07 evidence, not checks repeated
on the home PC. See [CURRENT_STATE.md](CURRENT_STATE.md) for the full boundary.

### C07-D1 — Preserve home/lab role separation

**Date:** 2026-11-26. **Status: ACCEPTED operational boundary.**

The home repository is the canonical project/documentation source. The lab
workspace is the bounded equipment/SDK execution environment. Codex (ALEX)
and Codex (LAB) are distinct executor contexts; evidence or authorization in
one does not imply unrestricted execution authority in the other.

Historical naming correction: `D:\Nikita\TM benchmark` was the earlier name
of the same workspace now named `D:\Nikita\LC characterization (Alex)`, not
a separate Mkrtich project. The old path is stale historical naming only.
The current lab folder contains only `AGENTS.md`, manually updated to the
current authorized path; separately supplied task examples are not canonical
files there.

### C07-D2 — Use isolated CPython 3.9 for the legacy ALKERIA binding

**Date:** 2026-11-26. **Status: ACCEPTED compatibility decision.**

The inspected vendor binding contains `_core.cp39-win_amd64.pyd` and was
classified `CP39_ONLY_BINARY_PACKAGE`. No compatible CP312 binary or
buildable native-extension source was found in the inspected package/archive.
Use the isolated lab environment `C:\Users\Dell\Envs\PhotonicsAI-LC-py39`
(verified CPython 3.9.25, Windows AMD64, NumPy 1.26.4); copied package hashes
matched the source.

Constraints: do not replace existing Python 3.12, do not modify Anaconda
base unnecessarily, and do not modify global PATH. Existing Python 3.12
installations were not intentionally modified, Anaconda base was not targeted,
and PATH was not modified during the supplied validation sequence. Native
module loading establishes software compatibility only, not camera operation.

### C07-D3 — Escalate camera access in separately approved stages

**Date:** 2026-11-26. **Status: ACCEPTED operational boundary.**

Completed sequence: OS/device visibility → SDK inventory → Python wrapper
inspection → isolated Python 3.9 compatibility environment → plain wrapper
import → native `_core` load. Plain `import alkusb3` did not load the native
module; controlled `import alkusb3._core` loaded it successfully. No vendor
function or class was invoked in that native-load test.

Camera construction, enumeration, and acquisition remain separately approved
stages, none performed. Before any further camera hardware call, the
Architect must define and the human must explicitly approve the minimum
camera-object construction test and its allowed observations. That test is
**not already approved**. Installation and import success grant no hardware
permission.

### C07-D4 — Stop C06A discovery before hardware

**Date:** 2026-11-26. **Status: ACCEPTED stop; future procedure OPEN.**

Static inspection found `device_interface.get_camera_list(self)` to be an
instance method delegating to `self._obj.get_camera_list()`, requiring an
existing native device/camera object in the ordinary wrapper path. A
sufficiently bounded discovery path without construction was not established.

C06A is `BLOCKED_BY_WRAPPER_BEHAVIOR`: discovery calls 0, camera classes
instantiated 0, acquisition 0, hardware query 0. This was an intentional
safety stop, not a software failure. Do not bypass this boundary without a
separately reviewed procedure and explicit human approval of its scope.

## Operational decisions — 2026-11-28 (C10A camera milestone reconciliation)

Source: supplied verified, Architect-reviewed C08A-R1, C08B, C09A pre-flight,
and C09A-R2 evidence; not laboratory checks repeated by Codex (ALEX).
The C07 decisions above are preserved as historical knowledge and approval
status at that checkpoint. C10A-D1 and C10A-D2 supersede C07-D3's assumptions
about construction/discovery separation and its pending construction test.
No historical decision is rewritten as if these findings were already known.

### C10A-D1 — Treat native construction and discovery as coupled

**Date:** 2026-11-28. **Status: ACCEPTED implementation-specific finding.**

C08B static disassembly established a conditional reachable path from
`ICeleraCamera::Create()` through native construction/global initialization
to OS device discovery/enumeration via Windows SetupAPI. Construction and
enumeration are not separate stages for the exact inspected implementation.
The inspected `CAlkUSB3-64.dll` (file/product version `2.5.24.0`) had SHA-256
`93f4aa39752bcf60d9352d59fd9f8a184deda2e3246aa9d9a5f45d48d5184adf`;
the package DLL hash matched. Previously observed Installed Apps version
MaestroUSB3 `2.7.10` is a separate observation; the difference is unexplained.

This is a reachable OS discovery path, not evidence that every construction
opens a physical camera, transfers USB data, accesses settings/registers,
starts acquisition, or creates a camera device handle. Complete native
destruction side effects also remain unverified. C08B executed no vendor DLL,
imported no `alkusb3`, invoked no vendor constructor, and took no hardware action.

### C10A-D2 — Record the completed, narrowly approved C09A runtime action

**Date:** 2026-11-28 (records execution on 2026-11-26).
**Status: ACCEPTED completed action within approved scope.**

Explicit human approval was:

> APPROVE C09A exactly as specified. Construction + implicit discovery +
> ordinary process teardown are approved. No enumeration method calls,
> settings access, camera open, or acquisition.

The initial C09A pre-flight stopped because the expected `Scripts\python.exe`
path did not exist; no Python process, import, constructor, or hardware action
occurred. C09A-PREFLIGHT-R1 found
`C:\Users\Dell\Envs\PhotonicsAI-LC-py39\python.exe` (Python `3.9.25`) and
the environment's `Lib\site-packages\alkusb3` by filesystem check, without
vendor import or hardware action. These pre-flights are not physical experiments.

C09A-R2 used that interpreter with `PYTHONDONTWRITEBYTECODE=1` and Python
`-B`: one vendor Python process, one `celera_camera` constructor attempt,
`CONSTRUCTION_SUCCEEDED`, wrapper type `alkusb3.celera_camera.celera_camera`,
no stderr, exit code `0`. Ordinary process teardown completed; explicit vendor
cleanup calls were `0`. All reported explicit enumeration, open, settings,
acquisition, frame, other-device, retry, and environment/system-change counts
were `0`. See [EXPERIMENT_LOG.md](EXPERIMENT_LOG.md) for the one runtime-action
entry; no measurement was produced.

### C10A-D3 — Keep further camera escalation separately reviewed and approved

**Date:** 2026-11-28. **Status: ACCEPTED approval boundary; next step OPEN.**

Successful construction does not authorize or establish an explicit
`get_camera_list` result, list contents/count, Master/Slave identity through
the SDK, SetCamera / camera selection/open, settings access, acquisition,
frame capture, or validated camera operating limits. Future camera escalation
remains separately reviewed by the Architect and explicitly human-approved.

The next open decision is Architect definition + explicit human approval of
the minimum explicit read-only camera-list observation, if scientifically/
technically justified, with no SetCamera/open/settings/acquisition. This C10A
documentation task grants no approval for that step or any hardware action.

## Operational decisions — 2026-11-28 (C12A C11A/C11B canonical reconciliation)

Source: supplied completed C11A static audit and approved C11B runtime report;
neither was independently repeated by Codex (ALEX). The earlier decisions
remain the historical record of knowledge and approval at their checkpoints.
C11B completes only the success/type/length observation described below,
superseding C10A-D3's pending status for that narrow action. It does not
approve further runtime work or change the proposed architecture.

### C12A-D1 — Bound C11A's safe value-data finding to post-return observation

**Date:** 2026-11-28. **Status: ACCEPTED implementation-specific static finding.**

C11A verdict: **A. `LIST_RESULT_IS_SAFE_VALUE_DATA`**.
`device_interface.get_camera_list(self)` returns
`self._obj.get_camera_list()`; the native signature is
`virtual Array<String> GetCameraList()`. Its owning array of string values is
converted by the binding into a built-in Python `list` of built-in Python
`str` entries. After return, result/entry types, length, iteration,
positional indices, and reading/printing the returned display-name strings
are local Python observations requiring no additional vendor SDK call.
Vendor examples show `GetCameraList` / count / names before `SetCamera`.

This finding neither establishes nor authorizes all activity inside
`GetCameraList`. Device serial number, device camera property, name/device
properties, `active_interfaces`, `super_speed`, and similar properties are
separate native accesses outside the approved boundary. Static safety of
post-return string observation is not runtime approval to perform it.

### C12A-D2 — Record the explicitly approved, completed C11B observation

**Date:** 2026-11-28. **Status: ACCEPTED completed action within approved scope.**

The exact human approval was:

> APPROVE C11B exactly as specified: one celera_camera construction, one get_camera_list call, observe only return/exception, Python result type, and list length; no camera names, SetCamera/open, properties/settings, or acquisition. Ordinary process teardown approved. No retry.

C11B used `C:\Users\Dell\Envs\PhotonicsAI-LC-py39\python.exe`, Python
`3.9.25`, `PYTHONDONTWRITEBYTECODE=1`, and `-B`. One Python process, one
explicit import, one constructor attempt (succeeded), and one
`get_camera_list` call (returned successfully) produced **`builtins.list`,
length `1`**. Stderr: none; exit code: `0`; ordinary process teardown: yes;
explicit cleanup calls and retries: `0`. No names, camera open/selection,
property/settings access, acquisition, or frame capture occurred, according
to the supplied report. See the single C11B entry in
[EXPERIMENT_LOG.md](EXPERIMENT_LOG.md) for stdout, counts, deviations, and
monitoring limitations. This was a hardware-adjacent runtime action; no
optical measurement was produced.

### C12A-D3 — Keep SDK list length separate from physical-device identification

**Date:** 2026-11-28. **Status: ACCEPTED interpretation boundary.**

`RESULT_LENGTH=1` means only:

> During this exact approved GetCameraList invocation, the SDK returned one Python list entry.

It does not establish physical-camera count, connected-Celera count, Master
or Slave identity, an error in prior OS visibility of two Celera device
entries, camera defect/unavailability, or successful selection/open.
**No Master/Slave mapping is established.** The relationship between the
previous OS device entries and this SDK result length remains **UNKNOWN**.
The returned display-name string was not inspected.

### C12A-D4 — Keep display-name observation and later stages separately approved

**Date:** 2026-11-28. **Status: ACCEPTED approval boundary; next decision OPEN.**

The next open decision is Architect definition + explicit human approval of
whether to observe the already-materialized display-name string from one
future controlled `GetCameraList` result. That runtime step remains **OPEN
and unapproved**. C11A's static finding and C11B's completed approval grant
no permission for the future call or display-name observation.

SetCamera/select/open, serial/model/device properties, settings reads,
settings writes, acquisition, and frame capture remain separate later
stages requiring their own review and explicit human approval. Hotplug/list
behavior and validated hardware operating limits remain unknown/not tested.
C12A authorizes no runtime step or laboratory action.

## Operational decision — 2026-11-28 (C14A C13A canonical reconciliation)

### C14A-D1 — Record C13A display-name observation within its approved boundary

**Date:** 2026-11-28. **Status: ACCEPTED completed action within approved scope.**

Source: supplied completed C13A runtime report; not independently repeated
by Codex (ALEX). **C13A PASS:** one `celera_camera` construction succeeded,
one `get_camera_list` call returned `builtins.list`, length `1`, and exactly
`result[0]` was observed under the approved length-equals-`1` condition.
The exact SDK list display name was **`CELERA C12SX-M s/n A0805E3B`**.
Ordinary teardown completed; no retry; no deviations. C13A completed within
the human-approved scope recorded in [EXPERIMENT_LOG.md](EXPERIMENT_LOG.md).
This hardware-adjacent runtime action produced no optical measurement.

The verified fact is:

> During the approved C13A invocation, get_camera_list returned one entry whose exact display-name string was 'CELERA C12SX-M s/n A0805E3B'.

This establishes neither Master/Slave mapping nor camera operability. It
does not establish that only one physical camera exists, that the other
previously observed Windows device node is absent or broken, or that
SetCamera/open, settings, or acquisition will succeed. The mapping between
the SDK entry and the previously observed Windows Master/Slave entries,
and the reason for one SDK entry versus two Windows entries, remain **UNKNOWN**.

C13A supersedes only C12A-D4's pending status for this narrow display-name
observation. Earlier decisions remain the historical record at their
checkpoints. Camera open/select remains separately reviewed and requires
explicit human approval, as do property reads, settings reads/writes,
acquisition, and frame capture.

The next open technical step is read-only OS/device-metadata reconciliation
to determine whether serial `A0805E3B` can be mapped to the previously
observed Windows Master or Slave device node, without opening/selecting the
camera. This next LAB step remains **OPEN and unapproved** and must be
separately bounded by the Architect and explicitly human-approved.
C14A records evidence only and authorizes no laboratory action.

## Operational decisions — 2026-11-28 (C16A C15A OS-metadata reconciliation)

Source: supplied completed C15A read-only Windows/OS metadata inspection;
not independently repeated by Codex (ALEX). Earlier decisions remain the
historical record at their checkpoints. C15A completes the OS-metadata
reconciliation proposed in C14A-D1, without resolving the SDK-to-node mapping
or granting approval for camera selection/open.

### C16A-D1 — Accept ambiguous mapping and reject a unique serial discriminator

**Date:** 2026-11-28. **Status: ACCEPTED evidence and interpretation boundary.**

**C15A COMPLETE; verdict C. `AMBIGUOUS_MAPPING`.** Both Windows nodes were
present and started in the supplied inspection:

- Master: `USB\VID_297B&PID_D7F7\A0805E3B`.
- Slave: `USB\VID_297B&PID_EF35\A0805E3B`.

`A0805E3B` occurs in both InstanceIds and the corresponding registry key
names. It must **not** be used as a unique Master/Slave discriminator.
It was not found as a distinguishing value in the inspected hardware IDs,
compatible IDs, display names/descriptions, parent IDs, container IDs, or
direct registry values. Serial-based unique mapping therefore failed.

The nodes have distinct PIDs, ContainerIds, and USB location paths, share
the same root-hub parent, and are listed as siblings. Two present Windows
nodes do not by themselves establish two independent physical cameras;
the inspection also did not establish that they are parts/functions/
connections of one camera assembly. Physical camera count remains **UNKNOWN**.

The relationship between C13A's one logical SDK entry,
`CELERA C12SX-M s/n A0805E3B`, and the two Windows nodes remains **UNKNOWN**,
including which node corresponds to it and why `GetCameraList` returned one
entry. Full node metadata, inspection limitations, and zero-action counts
are recorded in [CURRENT_STATE.md](CURRENT_STATE.md).

### C16A-D2 — Inspect vendor SDK semantics statically before camera selection

**Date:** 2026-11-28. **Status: ACCEPTED approval boundary; static task OPEN.**

No SetCamera/open decision should be based solely on OS node names. Vendor
SDK semantics should be inspected statically before camera selection:
determine from installed ALKERIA SDK documentation, headers, examples, and
binding/native evidence how Celera Master/Slave nodes relate to one logical
camera entry and how `GetCameraList` / `SetCamera` treat this topology.
This is the **OPEN / PROPOSED** next technical task, requiring separate
authorization; C16A does not perform it.

C15A performed read-only OS metadata inspection only, with no `alkusb3`
runtime or hardware action. Get-PnpDevice/CIM access errors and denied
Master-node subkey enumeration were not bypassed; no elevation or
access-policy changes were attempted. PnPUtil supplied the required
read-only properties, and direct registry values were readable. C15A is not
a physical experiment entry; [EXPERIMENT_LOG.md](EXPERIMENT_LOG.md) remains
unchanged in C16A.

Neither C15A nor this reconciliation establishes that `SetCamera`/open is
safe or successful, or that acquisition works. SetCamera/open/select,
camera SDK property reads, settings reads/writes, acquisition, and frame
capture remain separately reviewed stages requiring explicit human
approval. C16A authorizes no camera call, LAB access, or hardware action.

## Operational decisions — 2026-11-28 (C18A C17A topology and SetCamera boundary)

Source: supplied completed C17A static vendor semantics audit, not an audit
repeated by Codex (ALEX). **C17A COMPLETE**, strictly static/read-only.
Earlier decisions remain historical records of their checkpoints. C17A
completes the static SDK semantics task proposed in C16A-D2 and resolves
the SDK-level topology ambiguity; C15A's finding that the serial alone does
not uniquely distinguish Master and Slave remains valid.

### C18A-D1 — Record one logical Celera camera with Master/Slave USB connections

**Date:** 2026-11-28. **Status: ACCEPTED implementation-specific static finding.**

**Topology verdict: A. `ONE_LOGICAL_CAMERA_WITH_MASTER_SLAVE_INTERFACES`.**
Installed vendor evidence establishes the SDK-level model of one logical
Celera camera associated with multiple USB connections.

Master PID `D7F7` is the logical enumeration anchor accepted by
`GetCameraList`; Slave PID `EF35` is excluded from the camera-list entry
set. Both observed Windows nodes have serial suffix `A0805E3B`.
`SetCamera` traverses the same accepted logical-camera ordering and
subsequently finds additional same-serial/different-PID USB descriptors,
attaching matching connections. Thus the Slave connection is associated
during selection rather than independently listed. This explains two
present Windows Master/Slave nodes versus one SDK display entry,
`CELERA C12SX-M s/n A0805E3B`. This describes static selection logic; no
selection was executed.

`GetActiveInterfaces()` counts connected USB cables to one device, and
vendor documentation allows multiple USB3 connectors on a device. No public
Master/Slave-specific selection API was found in the inspected evidence.
The finding does not establish two independent physical cameras, two
sensors, internal physical board topology, or exact synchronization
architecture. Those remain unknown; C17A establishes no runtime operability.

### C18A-D2 — Treat SetCamera(index) as a hardware-action boundary

**Date:** 2026-11-28. **Status: ACCEPTED static safety finding and approval boundary.**

**SetCamera verdict: S3. `SELECTION_HAS_ADDITIONAL_HARDWARE_SIDE_EFFECTS`.**
For valid nonnegative `SetCamera(index)`, static evidence establishes logical
index selection in `GetCameraList` ordering, physical USB-device opening,
creation/storage of an OS device handle/session, device communication, and
configuration/register reads. Attaching additional same-serial/different-PID
connections and reaching hardware-register write paths are conditional.
These are static findings, not actions performed in C17A.

SetCamera(index) must NOT be treated as a selection-only software operation.
It crosses the hardware-action boundary and requires a separately defined
procedure and explicit human approval. **SetCamera remains NOT EXECUTED /
NOT APPROVED.** No runtime SetCamera is approved until its initialization/
register-write behavior is further bounded and explicit human approval is
given. No SetCamera/open decision should be based solely on OS node names.

### C18A-D3 — Bound register-control behavior before considering runtime approval

**Date:** 2026-11-28. **Status: ACCEPTED approval boundary; next static task OPEN.**

The **OPEN / PROPOSED** next technical step is static analysis of the
SetCamera initialization/register-control path, especially register
`0xF0F00000` and the exact predicates controlling conditional writes, before
considering runtime SetCamera approval. This future LAB step remains
unapproved and requires separate task authorization; C18A does not perform it.

Whether the conditional register writes execute in the current hardware
state, the exact register semantics, and written control values/bits remain
unknown. Complete SetCamera transitive effects, full transitive acquisition
side effects, acquisition-buffer lifecycle, worker-thread start boundary,
and whether synchronization setup is performed there also remain unknown.
The settings-read safety boundary, acquisition behavior, frame capture, and
validated camera operating limits remain unresolved; limits are `TBD`.
Acquisition uses separate APIs and remains a separate later stage; it is
not synonymous with SetCamera and has not been shown to work.

C17A involved zero `alkusb3` imports, vendor DLL executions, constructors,
`GetCameraList` runtime calls, `SetCamera` calls, camera opens, settings
accesses, acquisitions, frames, or hardware actions. It is not an experiment
entry; [EXPERIMENT_LOG.md](EXPERIMENT_LOG.md) remains unchanged in C18A.
C18A records supplied evidence only and authorizes no runtime call, LAB
access, or hardware action.

## C20A checkpoint — 2026-12-10

### C19A static evidence and priority

**C19A COMPLETE, verdict R2**, from the static findings supplied for C20A.
`SetCamera` passes a zero initialization flag. The count-mismatch
register-write path remains reachable. Hardware semantics and whether a
write would occur on the current hardware remain **UNKNOWN**. C19A involved
no hardware execution. Further register reverse engineering is deprioritized,
superseding the next-step priority recorded in C18A-D3. The approval
boundary for runtime camera selection continues to apply.

### Nikita's Codex consultation

**REPORTED:** The consultation identified existing laboratory camera adapters
and historical camera datasets. Historical camera selection failures included
error `#119`. Later historical captures reportedly completed. The recovery
procedure remains **UNKNOWN**. Reuse is a **PROPOSED** candidate pending
approval. No dataset or source code transfer occurred. Voltage-dependent
scattering data remain unconfirmed.

### C20A offline numerical implementation

**IMPLEMENTED:** A Python array API and separate read-only NPY CLI report
raw digital-number statistics for two-dimensional `uint8` and `uint16`
images. The CLI preserves the declared data origin and source-record
reference. A source-record reference is required for `real_measurement`.
The hash and decoder use the same input bytes. The Measurement Input v1 API,
CLI, and PNG contract retain their existing behavior.

**VERIFIED:** On CPython 3.12.10 and NumPy 2.5.2, the existing validator
suite had 34 passes and 2 Windows symlink privilege skips. The new offline
analysis suite had 19 passes. Combined totals were 53 passes, 0 failures,
0 errors, and 2 skips. C20A exercised synthetic `test_fixture` images and
generated a JSON CLI report from one of them. See the
[NPY analysis usage guide](docs/NPY_ANALYSIS.md).

## C25C checkpoint — 2026-12-11

**Standing isolation decision.** Use our own repository and environment,
installed vendor SDKs, official documentation, and explicitly authorized
data. Other researchers' repositories, scripts, and environments are outside
scope. This supersedes historical suggestions to reuse those resources.
Historical fixed-drive data remain on LAB.

**Offline analysis and camera authorization.** LAB's offline-analysis
interpreter is separate from the project's isolated Python 3.9 candidate for
future camera SDK work. Camera operation requires separate authorization
regardless of either environment's availability. The supplied C23A review
covered a camera-only procedure and involved zero hardware actions. Runtime
remains unapproved pending resolution of ownership, bench interlocks,
operator-approved settings, and failure recovery.

**Evidence boundary.** C21A/C22A and C24B are LAB-reported offline checks on
four authorized historical fixed-drive Mono8 frames. C25A/B is ALEX-verified
software behavior using synthetic fixtures. That workflow returns
`awaiting_human_review`. See the [current handoff](CURRENT_STATE.md#current-objective)
for the reported endpoint occupancies and fixture test totals.
