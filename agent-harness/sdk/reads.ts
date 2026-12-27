// API-Anything 0.12.0 read functions and argument types; regenerate with generate.mjs.
// Runtime import: owned local stdio. Result type: the original bridge envelope.
// Supply options.client. Exact upstream generation is retained in local evidence.


import { call, type CallOptions, type CallResult } from "./read-transport.ts";

export const SITE = "sims4-local";

export type ClientResult<_T, Options extends CallOptions = Record<never, never>> = CallResult;

function _args(values: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(values).filter(([, value]) => value !== undefined));
}

/**
 * Read the F11 overlay's availability, visibility and render verification.
 *
 * Operation `apex_overlay`.
 */
export async function apexOverlay<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "apex_overlay", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Inspect the running Apex F11 capability report.
 *
 * Operation `apex_overlay_capabilities`.
 */
export async function apexOverlayCapabilities<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "apex_overlay_capabilities", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Inspect Apex's installed CAS preservation boundary.
 *
 * Operation `apex_preservation`.
 */
export async function apexPreservation<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "apex_preservation", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ApexProfileStatusArgs {
  expectedPid: number;
}

/**
 * Read one exact paired game's bounded profiler status; source rows expose filenames only.
 *
 * Operation `apex_profile_status`.
 *
 * Args:
 *   expectedPid (expected_pid): Current pid from the preceding inspection.
 */
export async function apexProfileStatus<Options extends CallOptions = Record<never, never>>(
  values: ApexProfileStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "apex_profile_status", _args({
    expected_pid: values.expectedPid,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Check profile, binary and process ownership, independently of household readiness.
 *
 * Operation `apex_status`.
 */
export async function apexStatus<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "apex_status", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface BridgeCancelArgs {
  id: string;
}

/**
 * Cancel only a waiting operation in this process. Never interrupt a dispatched write.
 *
 * Operation `bridge_cancel`.
 *
 * Args:
 *   id: The dispatch ID returned by a previous operation.
 */
export async function bridgeCancel<Options extends CallOptions = Record<never, never>>(
  values: BridgeCancelArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "bridge_cancel", _args({
    id: values.id,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface BridgeReceiptArgs {
  id: string;
}

/**
 * Read a recorded write or pending intent by dispatch ID without resubmission.
 *
 * Operation `bridge_receipt`.
 *
 * Args:
 *   id: The dispatch ID returned by a previous operation.
 */
export async function bridgeReceipt<Options extends CallOptions = Record<never, never>>(
  values: BridgeReceiptArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "bridge_receipt", _args({
    id: values.id,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Read native build integrity, granted scopes and contract size without contacting the game.
 *
 * Operation `bridge_status`.
 */
export async function bridgeStatus<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "bridge_status", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface CasBankStatusArgs {
  simId: string;
}

/**
 * Read the exact CAS appearance transaction and preservation hashes after returning to Live.
 *
 * Operation `cas_bank_status`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function casBankStatus<Options extends CallOptions = Record<never, never>>(
  values: CasBankStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "cas_bank_status", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface CasChoicesArgs {
  simId: string;
  group: "catalog-state" | "hair-matching" | "occults" | "voices" | "walkstyles" | "detail-status";
}

/**
 * Read a typed native CAS choice list or control state.
 *
 * Operation `cas_choices`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   group: Choose one of catalog-state, hair-matching, occults, voices, walkstyles, detail-status.
 */
export async function casChoices<Options extends CallOptions = Record<never, never>>(
  values: CasChoicesArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "cas_choices", _args({
    sim_id: values.simId,
    group: values.group,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Inspect native CAS peers, transport and pending state.
 *
 * Operation `cas_diagnostics`.
 */
export async function casDiagnostics<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "cas_diagnostics", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * List the native CAS panel identifiers registered by Apex.
 *
 * Operation `cas_panels`.
 */
export async function casPanels<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "cas_panels", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface CasResultArgs {
  simId: string;
  requestId: string;
}

/**
 * Poll a previously returned native CAS UUID without resubmitting it.
 *
 * Operation `cas_result`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   requestId (request_id): Native request UUID from a prior action. Do not submit again.
 */
export async function casResult<Options extends CallOptions = Record<never, never>>(
  values: CasResultArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "cas_result", _args({
    sim_id: values.simId,
    request_id: values.requestId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface CasRoomVerifyReturnArgs {
  originId: string;
  originSha256: string;
  returnSha256: string;
}

/**
 * Adjudicate a previously submitted CAS exit from its retained game receipt and two native reads. No input.
 *
 * Operation `cas_room_verify_return`.
 *
 * Args:
 *   originId (origin_id): Exact origin id from the current selection.
 *   originSha256 (origin_sha256): Exact SHA-256 hex digest of origin.
 *   returnSha256 (return_sha256): Exact SHA-256 hex digest of return.
 */
export async function casRoomVerifyReturn<Options extends CallOptions = Record<never, never>>(
  values: CasRoomVerifyReturnArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "cas_room_verify_return", _args({
    origin_id: values.originId,
    origin_sha256: values.originSha256,
    return_sha256: values.returnSha256,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface CasStatusArgs {
  simId: string;
}

/**
 * Read the selected CAS Sim, form, outfit and revision for the next command.
 *
 * Operation `cas_status`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function casStatus<Options extends CallOptions = Record<never, never>>(
  values: CasStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "cas_status", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface FormDraftInspectArgs {
  sourceId: string;
}

/**
 * Check a pinned save and sealed export, including any forms absent from the native save.
 *
 * Operation `form_draft_inspect`.
 *
 * Args:
 *   sourceId (source_id): Exact source id from the current selection.
 */
export async function formDraftInspect<Options extends CallOptions = Record<never, never>>(
  values: FormDraftInspectArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "form_draft_inspect", _args({
    source_id: values.sourceId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface FormDraftRestoreArgs {
  sourceId: string;
  archive: Record<string, unknown>;
}

/**
 * Reopen a hashed journal and verify its full history, outfit identities and rows.
 *
 * Operation `form_draft_restore`.
 *
 * Args:
 *   sourceId (source_id): Exact source id from the current selection.
 *   archive: Archive for form draft restore.
 */
export async function formDraftRestore<Options extends CallOptions = Record<never, never>>(
  values: FormDraftRestoreArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "form_draft_restore", _args({
    source_id: values.sourceId,
    archive: values.archive,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Observe registered EA app and game readiness without launching, restarting, or submitting input.
 *
 * Operation `game_launch_health`.
 */
export async function gameLaunchHealth<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "game_launch_health", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Verify the signed registered install and the approved disposable layout. Does not launch.
 *
 * Operation `game_launch_plan`.
 */
export async function gameLaunchPlan<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "game_launch_plan", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Verify one outstanding signed Sims 4 handoff and the matching EA confirmation. Sends no input.
 *
 * Operation `game_pending_launch`.
 */
export async function gamePendingLaunch<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "game_pending_launch", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface GamePreviewStatusArgs {
  pid: number;
}

/**
 * Read the paired, opt-in game-only preview status without requesting any frame.
 *
 * Operation `game_preview_status`.
 *
 * Args:
 *   pid: Process ID from the current verified game_status result.
 */
export async function gamePreviewStatus<Options extends CallOptions = Record<never, never>>(
  values: GamePreviewStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "game_preview_status", _args({
    pid: values.pid,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface GameProofArgs {
  proofId: string;
}

/**
 * Read the top-level outcome of a bound QA receipt. Private logs and raw identities stay local.
 *
 * Operation `game_proof`.
 *
 * Args:
 *   proofId (proof_id): 32-character evidence ID from the preceding operation.
 */
export async function gameProof<Options extends CallOptions = Record<never, never>>(
  values: GameProofArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "game_proof", _args({
    proof_id: values.proofId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface GameSaveAdmissionArgs {
  pid: number;
  simId: string;
  saveGuid: string;
}

/**
 * Read native and Apex save locks and pending Sim identities without scheduling a save.
 *
 * Operation `game_save_admission`.
 *
 * Args:
 *   pid: Process ID from the current verified game_status result.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   saveGuid (save_guid): Native save lineage identifier, as decimal text.
 */
export async function gameSaveAdmission<Options extends CallOptions = Record<never, never>>(
  values: GameSaveAdmissionArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "game_save_admission", _args({
    pid: values.pid,
    sim_id: values.simId,
    save_guid: values.saveGuid,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Observe game state and active household if present. Menu state is distinct from Live.
 *
 * Operation `game_status`.
 */
export async function gameStatus<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "game_status", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface HistoryRecordArgs {
  simId: string;
  form: number;
  expectedRevision: string;
  nodeId: string;
}

/**
 * Read a retained native record from one exact Studio history node.
 *
 * Operation `history_record`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   form: Native form bit from the chosen Sim's observation.
 *   expectedRevision (expected_revision): Revision returned for this target immediately before the change.
 *   nodeId (node_id): Exact node id from the current selection.
 */
export async function historyRecord<Options extends CallOptions = Record<never, never>>(
  values: HistoryRecordArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "history_record", _args({
    sim_id: values.simId,
    form: values.form,
    expected_revision: values.expectedRevision,
    node_id: values.nodeId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface HistoryRecoveryArgs {
  simId: string;
  form: number;
}

/**
 * Inspect retained interrupted Studio records and legacy recovery evidence.
 *
 * Operation `history_recovery`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   form: Native form bit from the chosen Sim's observation.
 */
export async function historyRecovery<Options extends CallOptions = Record<never, never>>(
  values: HistoryRecoveryArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "history_recovery", _args({
    sim_id: values.simId,
    form: values.form,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface HouseholdFundsArgs {
  worldRevision: string;
}

/**
 * Read the selected household's native Simoleon balance and revision.
 *
 * Operation `household_funds`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 */
export async function householdFunds<Options extends CallOptions = Record<never, never>>(
  values: HouseholdFundsArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "household_funds", _args({
    world_revision: values.worldRevision,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface HouseholdListArgs {
  query?: string;
  offset?: number;
  count?: number;
}

/**
 * Find source households by name. Import keys identify complete file groups only.
 *
 * Operation `household_list`.
 *
 * Args:
 *   query: Name or identifier to match. Empty lists all available matches. Default "".
 *   offset: Zero-based position of the first row to return. Default 0.
 *   count: Maximum number of rows in this page. Default 30.
 */
export async function householdList<Options extends CallOptions = Record<never, never>>(
  values: HouseholdListArgs = {},
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "household_list", _args({
    query: values.query,
    offset: values.offset,
    count: values.count,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface InteractionChoicesArgs {
  worldRevision: string;
  simId: string;
  targetKind: "sim" | "object" | "inventory";
  targetId: string;
  offset?: number;
  limit?: number;
}

/**
 * Inspect available direct pie-menu choices for the active Sim and one exact target.
 *
 * Operation `interaction_choices`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   targetKind (target_kind): A Sim, an object on the active lot or an owned inventory item.
 *   targetId (target_id): Native ID of the observed Sim, object or inventory item.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 20.
 */
export async function interactionChoices<Options extends CallOptions = Record<never, never>>(
  values: InteractionChoicesArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "interaction_choices", _args({
    world_revision: values.worldRevision,
    sim_id: values.simId,
    target_kind: values.targetKind,
    target_id: values.targetId,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface InteractionStatusArgs {
  worldRevision: string;
  simId: string;
}

/**
 * Inspect the selected game's running and queued interactions with a revision.
 *
 * Operation `interaction_status`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function interactionStatus<Options extends CallOptions = Record<never, never>>(
  values: InteractionStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "interaction_status", _args({
    world_revision: values.worldRevision,
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface LinkCasObserveArgs {
  pid: number;
}

/**
 * Read a paired game CAS observation and its exact coverage. Never infer CAS from Live.
 *
 * Operation `link_cas_observe`.
 *
 * Args:
 *   pid: Process ID from the current verified game_status result.
 */
export async function linkCasObserve<Options extends CallOptions = Record<never, never>>(
  values: LinkCasObserveArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "link_cas_observe", _args({
    pid: values.pid,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Read the current identity through the paired External CAS mod, without Apex.
 *
 * Operation `link_selection`.
 */
export async function linkSelection<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "link_selection", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface LinkSnapshotArgs {
  simId: string;
}

/**
 * Read the exact selected Sim's supported opaque appearance fields from the paired mod.
 *
 * Operation `link_snapshot`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function linkSnapshot<Options extends CallOptions = Record<never, never>>(
  values: LinkSnapshotArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "link_snapshot", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface LinkToneStatusArgs {
  review: string;
}

/**
 * Read one reviewed tone transaction. Never resubmit an unresolved write.
 *
 * Operation `link_tone_status`.
 *
 * Args:
 *   review: Digest of the exact reviewed Live tone trial.
 */
export async function linkToneStatus<Options extends CallOptions = Record<never, never>>(
  values: LinkToneStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "link_tone_status", _args({
    review: values.review,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface MenuReceiptArgs {
  revision: string;
}

/**
 * Read the retained outcome and native UUID of a previous menu action.
 *
 * Operation `menu_receipt`.
 *
 * Args:
 *   revision: Exact revision from the matching native read.
 */
export async function menuReceipt<Options extends CallOptions = Record<never, never>>(
  values: MenuReceiptArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "menu_receipt", _args({
    revision: values.revision,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsConflictsArgs {
  profile?: string;
  kind?: string;
  query?: string;
  anchorPath?: string;
  resourceType?: string;
  fileOffset?: number;
  fileLimit?: number;
  offset?: number;
  limit?: number;
}

/**
 * Find repeated package keys or script import names. Anchor to one file for a multi-window comparison.
 *
 * Operation `mods_conflicts`.
 *
 * Args:
 *   profile: Profile binding: disposable test layout or protected original. Default "disposable".
 *   kind: Kind for mods conflicts. Default "package".
 *   query: Name or identifier to match. Empty lists all available matches. Default "".
 *   anchorPath (anchor_path): Anchor path for mods conflicts. Default "".
 *   resourceType (resource_type): Resource type for mods conflicts. Default "".
 *   fileOffset (file_offset): Zero-based package offset, or the previous continuation. Default 0.
 *   fileLimit (file_limit): Number of package identities to inspect in this window. Default 250.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 30.
 */
export async function modsConflicts<Options extends CallOptions = Record<never, never>>(
  values: ModsConflictsArgs = {},
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_conflicts", _args({
    profile: values.profile,
    kind: values.kind,
    query: values.query,
    anchor_path: values.anchorPath,
    resource_type: values.resourceType,
    file_offset: values.fileOffset,
    file_limit: values.fileLimit,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsInspectArgs {
  path: string;
  profile?: string;
  sha256?: boolean;
  offset?: number;
  limit?: number;
}

/**
 * Inspect a mod file, with DBPF index or TS4Script member metadata and optional SHA-256.
 *
 * Operation `mods_inspect`.
 *
 * Args:
 *   path: Relative path within the selected, configured input folder.
 *   profile: Profile binding: disposable test layout or protected original. Default "disposable".
 *   sha256: Exact SHA-256 hex digest of sha256. Default true.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 50.
 */
export async function modsInspect<Options extends CallOptions = Record<never, never>>(
  values: ModsInspectArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_inspect", _args({
    path: values.path,
    profile: values.profile,
    sha256: values.sha256,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsInstalledCasArgs {
  snapshot?: string;
}

/**
 * Verify the private CAS snapshot and compare effective UI keys and script names with the companion deployment.
 *
 * Operation `mods_installed_cas`.
 *
 * Args:
 *   snapshot: Snapshot for mods installed cas. Default "installed-current".
 */
export async function modsInstalledCas<Options extends CallOptions = Record<never, never>>(
  values: ModsInstalledCasArgs = {},
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_installed_cas", _args({
    snapshot: values.snapshot,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsLoadConfigArgs {
  profile?: string;
  path?: string;
  offset?: number;
  limit?: number;
}

/**
 * Read Resource.cfg rules and mod toggles. Optionally evaluate a Mods-relative file.
 *
 * Operation `mods_load_config`.
 *
 * Args:
 *   profile: Profile binding: disposable test layout or protected original. Default "disposable".
 *   path: Relative path within the selected, configured input folder. Default "".
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 50.
 */
export async function modsLoadConfig<Options extends CallOptions = Record<never, never>>(
  values: ModsLoadConfigArgs = {},
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_load_config", _args({
    profile: values.profile,
    path: values.path,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsMatrixArgs {
  profile?: string;
  perFamily?: number;
}

/**
 * Inventory named CAS and gameplay families with installed version and provenance evidence.
 *
 * Operation `mods_matrix`.
 *
 * Args:
 *   profile: Profile binding: disposable test layout or protected original. Default "disposable".
 *   perFamily (per_family): Maximum matches returned per creator or mod family. Default 16.
 */
export async function modsMatrix<Options extends CallOptions = Record<never, never>>(
  values: ModsMatrixArgs = {},
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_matrix", _args({
    profile: values.profile,
    per_family: values.perFamily,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsOverlapArgs {
  left: string;
  right: string;
  profile?: string;
  rightProfile?: string;
  resourceType?: string;
  offset?: number;
  limit?: number;
}

/**
 * Compare two installed packages by resource TGI or two TS4Scripts by import name.
 *
 * Operation `mods_overlap`.
 *
 * Args:
 *   left: Left for mods overlap.
 *   right: Right for mods overlap.
 *   profile: Profile binding: disposable test layout or protected original. Default "disposable".
 *   rightProfile (right_profile): Second bound profile. Empty uses the first profile. Default "".
 *   resourceType (resource_type): Resource type for mods overlap. Default "".
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 50.
 */
export async function modsOverlap<Options extends CallOptions = Record<never, never>>(
  values: ModsOverlapArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_overlap", _args({
    left: values.left,
    right: values.right,
    profile: values.profile,
    right_profile: values.rightProfile,
    resource_type: values.resourceType,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsProvidersArgs {
  tgi: string;
  profile?: string;
  query?: string;
  fileOffset?: number;
  fileLimit?: number;
  offset?: number;
  limit?: number;
  compareContents?: boolean;
}

/**
 * Find installed package providers of one exact resource TGI over a bounded Mods window.
 *
 * Operation `mods_providers`.
 *
 * Args:
 *   tgi: Native hexadecimal resource type, group and instance key.
 *   profile: Profile binding: disposable test layout or protected original. Default "disposable".
 *   query: Name or identifier to match. Empty lists all available matches. Default "".
 *   fileOffset (file_offset): Zero-based package offset, or the previous continuation. Default 0.
 *   fileLimit (file_limit): Number of package identities to inspect in this window. Default 500.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 50.
 *   compareContents (compare_contents): Set to true to enable compare contents for this operation. Default false.
 */
export async function modsProviders<Options extends CallOptions = Record<never, never>>(
  values: ModsProvidersArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_providers", _args({
    tgi: values.tgi,
    profile: values.profile,
    query: values.query,
    file_offset: values.fileOffset,
    file_limit: values.fileLimit,
    offset: values.offset,
    limit: values.limit,
    compare_contents: values.compareContents,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsResourcesArgs {
  path: string;
  profile?: string;
  resourceType?: string;
  tgi?: string;
  offset?: number;
  limit?: number;
}

/**
 * Page DBPF resource keys. Filter by exact TGI, hex type or known type name such as casp.
 *
 * Operation `mods_resources`.
 *
 * Args:
 *   path: Relative path within the selected, configured input folder.
 *   profile: Profile binding: disposable test layout or protected original. Default "disposable".
 *   resourceType (resource_type): Resource type for mods resources. Default "".
 *   tgi: Native hexadecimal resource type, group and instance key. Default "".
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 50.
 */
export async function modsResources<Options extends CallOptions = Record<never, never>>(
  values: ModsResourcesArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_resources", _args({
    path: values.path,
    profile: values.profile,
    resource_type: values.resourceType,
    tgi: values.tgi,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsSearchArgs {
  query?: string;
  profile?: string;
  kind?: string;
  family?: string;
  offset?: number;
  limit?: number;
}

/**
 * Search Mods-relative paths. Filter by kind or a named compatibility family.
 *
 * Operation `mods_search`.
 *
 * Args:
 *   query: Name or identifier to match. Empty lists all available matches. Default "".
 *   profile: Profile binding: disposable test layout or protected original. Default "disposable".
 *   kind: Kind for mods search. Default "".
 *   family: Family for mods search. Default "".
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 50.
 */
export async function modsSearch<Options extends CallOptions = Record<never, never>>(
  values: ModsSearchArgs = {},
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_search", _args({
    query: values.query,
    profile: values.profile,
    kind: values.kind,
    family: values.family,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ModsUiCompatibilityArgs {
  snapshot?: string;
  details?: boolean;
}

/**
 * Compare actual local CAS symbol bindings and feature paths under each reviewed provider order.
 *
 * Operation `mods_ui_compatibility`.
 *
 * Args:
 *   snapshot: Snapshot for mods ui compatibility. Default "installed-current".
 *   details: Set to true to enable details for this operation. Default false.
 */
export async function modsUiCompatibility<Options extends CallOptions = Record<never, never>>(
  values: ModsUiCompatibilityArgs = {},
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "mods_ui_compatibility", _args({
    snapshot: values.snapshot,
    details: values.details,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OccultCompareArgs {
  beforeId: string;
  beforeSha256: string;
  afterId: string;
  afterSha256: string;
}

/**
 * Compare retained owner contents across intentional switches or new PIDs, reporting Live/membership/projection changes separately.
 *
 * Operation `occult_compare`.
 *
 * Args:
 *   beforeId (before_id): Exact before id from the current selection.
 *   beforeSha256 (before_sha256): Exact SHA-256 hex digest of before.
 *   afterId (after_id): Exact after id from the current selection.
 *   afterSha256 (after_sha256): Exact SHA-256 hex digest of after.
 */
export async function occultCompare<Options extends CallOptions = Record<never, never>>(
  values: OccultCompareArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "occult_compare", _args({
    before_id: values.beforeId,
    before_sha256: values.beforeSha256,
    after_id: values.afterId,
    after_sha256: values.afterSha256,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OccultDriftStatusArgs {
  simId: string;
}

/**
 * Inspect recorded Drift Guard warnings, baselines and settings for a Sim.
 *
 * Operation `occult_drift_status`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function occultDriftStatus<Options extends CallOptions = Record<never, never>>(
  values: OccultDriftStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "occult_drift_status", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OccultHealthArgs {
  simId: string;
}

/**
 * Inspect current occult membership, existing forms and Apex's health report.
 *
 * Operation `occult_health`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function occultHealth<Options extends CallOptions = Record<never, never>>(
  values: OccultHealthArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "occult_health", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OccultNamedFormsArgs {
  simId: string;
  catalog?: boolean;
}

/**
 * Inspect the Sim's named appearances or the supported life-state catalog.
 *
 * Operation `occult_named_forms`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   catalog: Set to true to enable catalog for this operation. Default false.
 */
export async function occultNamedForms<Options extends CallOptions = Record<never, never>>(
  values: OccultNamedFormsArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "occult_named_forms", _args({
    sim_id: values.simId,
    catalog: values.catalog,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OccultOwnersArgs {
  simId: string;
  requirePaused?: boolean;
  expectedRevision?: string;
}

/**
 * Read direct membership, active Live and every native form once, retaining exact stable-boundary evidence; never switch or repair.
 *
 * Operation `occult_owners`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   requirePaused (require_paused): Set to true to enable require paused for this operation. Default true.
 *   expectedRevision (expected_revision): Revision returned for this target immediately before the change. Default "".
 */
export async function occultOwners<Options extends CallOptions = Record<never, never>>(
  values: OccultOwnersArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "occult_owners", _args({
    sim_id: values.simId,
    require_paused: values.requirePaused,
    expected_revision: values.expectedRevision,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OccultOwnersNativeArgs {
  simId: string;
  householdId: string;
  saveGuid: string;
  requirePaused?: boolean;
  expectedRevision?: string;
  fallbackLegacy?: boolean;
}

/**
 * Opt into one bounded native game-thread all-owner action; legacy fallback requires explicit consent and an exact unsupported-operation result.
 *
 * Operation `occult_owners_native`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   householdId (household_id): Current household ID as an unsigned decimal string.
 *   saveGuid (save_guid): Native save lineage identifier, as decimal text.
 *   requirePaused (require_paused): Set to true to enable require paused for this operation. Default true.
 *   expectedRevision (expected_revision): Revision returned for this target immediately before the change. Default "".
 *   fallbackLegacy (fallback_legacy): Set to true to enable fallback legacy for this operation. Default false.
 */
export async function occultOwnersNative<Options extends CallOptions = Record<never, never>>(
  values: OccultOwnersNativeArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "occult_owners_native", _args({
    sim_id: values.simId,
    household_id: values.householdId,
    save_guid: values.saveGuid,
    require_paused: values.requirePaused,
    expected_revision: values.expectedRevision,
    fallback_legacy: values.fallbackLegacy,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OccultWerewolfStyleArgs {
  simId: string;
}

/**
 * Read the exact Sim's legacy native EA or Human/CC Werewolf style selection.
 *
 * Operation `occult_werewolf_style`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function occultWerewolfStyle<Options extends CallOptions = Record<never, never>>(
  values: OccultWerewolfStyleArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "occult_werewolf_style", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OwnerLiveCacheReviewArgs {
  simId: string;
}

/**
 * Compare a detached Human-only Studio cache with the last observed active appearance and retain both versions.
 *
 * Operation `owner_live_cache_review`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function ownerLiveCacheReview<Options extends CallOptions = Record<never, never>>(
  values: OwnerLiveCacheReviewArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "owner_live_cache_review", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OwnerLiveCompareArgs {
  review: string;
}

/**
 * Compare a retained appearance review with the exact current Live selector.
 *
 * Operation `owner_live_compare`.
 *
 * Args:
 *   review: Digest of the exact reviewed Live tone trial.
 */
export async function ownerLiveCompare<Options extends CallOptions = Record<never, never>>(
  values: OwnerLiveCompareArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "owner_live_compare", _args({
    review: values.review,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OwnerLiveReceiptArgs {
  review: string;
}

/**
 * Inspect retained review or mutation evidence without resending a game operation.
 *
 * Operation `owner_live_receipt`.
 *
 * Args:
 *   review: Digest of the exact reviewed Live tone trial.
 */
export async function ownerLiveReceipt<Options extends CallOptions = Record<never, never>>(
  values: OwnerLiveReceiptArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "owner_live_receipt", _args({
    review: values.review,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface OwnerLiveTargetArgs {
  simId: string;
  form: number;
  outfitIndex: number;
  partIndex: number;
}

/**
 * Read a single exact row on the selected Live Sim and active outfit.
 *
 * Operation `owner_live_target`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   form: Native form bit from the chosen Sim's observation.
 *   outfitIndex (outfit_index): Zero-based outfit index within the selected context.
 *   partIndex (part_index): Zero-based position of the part in the native outfit.
 */
export async function ownerLiveTarget<Options extends CallOptions = Record<never, never>>(
  values: OwnerLiveTargetArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "owner_live_target", _args({
    sim_id: values.simId,
    form: values.form,
    outfit_index: values.outfitIndex,
    part_index: values.partIndex,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface PreviewLatestArgs {
  project: string;
  recipe?: string;
}

/**
 * Read the newest published bundle for a project without rendering.
 *
 * Operation `preview_latest`.
 *
 * Args:
 *   project: One native project folder name in the configured workspace.
 *   recipe: Name returned by preview_recipes. Default "".
 */
export async function previewLatest<Options extends CallOptions = Record<never, never>>(
  values: PreviewLatestArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "preview_latest", _args({
    project: values.project,
    recipe: values.recipe,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * List the native renderers and their capture formats.
 *
 * Operation `preview_recipes`.
 */
export async function previewRecipes<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "preview_recipes", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ProjectHistoryArgs {
  seat?: string;
}

/**
 * Show the current project, generation, parent and branches of one independent selection.
 *
 * Operation `project_history`.
 *
 * Args:
 *   seat: Independent project selection name. The default seat is 'default'. Default "default".
 */
export async function projectHistory<Options extends CallOptions = Record<never, never>>(
  values: ProjectHistoryArgs = {},
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "project_history", _args({
    seat: values.seat,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ProjectSlotsArgs {
  project: string;
  offset?: number;
  count?: number;
  simId?: string;
  formIndex?: number;
  outfitId?: string;
  category?: string;
  bodyType?: number;
}

/**
 * List bound outfit slots. Form -2 selects all, -1 the base, 0 or greater an exact stored form.
 *
 * Operation `project_slots`.
 *
 * Args:
 *   project: One native project folder name in the configured workspace.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   count: Maximum number of rows in this page. Default 20.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits. Default "".
 *   formIndex (form_index): Stored occult lane index, or -1 for base. Project listings also accept -2 for all. Default -2.
 *   outfitId (outfit_id): Native outfit identifier from the chosen form. Preserve all digits. Default "".
 *   category: Category for project slots. Default "".
 *   bodyType (body_type): Native part category number. Use the observed value. Default -1.
 */
export async function projectSlots<Options extends CallOptions = Record<never, never>>(
  values: ProjectSlotsArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "project_slots", _args({
    project: values.project,
    offset: values.offset,
    count: values.count,
    sim_id: values.simId,
    form_index: values.formIndex,
    outfit_id: values.outfitId,
    category: values.category,
    body_type: values.bodyType,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ProjectStatusArgs {
  project: string;
}

/**
 * Reopen a native project. Inspect source conflicts and actual Sim and occult lanes.
 *
 * Operation `project_status`.
 *
 * Args:
 *   project: One native project folder name in the configured workspace.
 */
export async function projectStatus<Options extends CallOptions = Record<never, never>>(
  values: ProjectStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "project_status", _args({
    project: values.project,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SaveBrowseArgs {
  source?: "test" | "original" | "copies";
  offset?: number;
  count?: number;
}

/**
 * List gameplay slots and backups or isolated save copies. Read only.
 *
 * Operation `save_browse`.
 *
 * Args:
 *   source: Choose one of test, original, copies. Default "test".
 *   offset: Zero-based position of the first row to return. Default 0.
 *   count: Maximum number of rows in this page. Default 25.
 */
export async function saveBrowse<Options extends CallOptions = Record<never, never>>(
  values: SaveBrowseArgs = {},
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "save_browse", _args({
    source: values.source,
    offset: values.offset,
    count: values.count,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SaveCompareArgs {
  before: string;
  after: string;
  source?: "test" | "original" | "copies";
  destination?: "test" | "original" | "copies";
}

/**
 * Compare record-level revisions, household membership and identities in two save files.
 *
 * Operation `save_compare`.
 *
 * Args:
 *   before: Source save filename.
 *   after: Second save filename.
 *   source: Choose one of test, original, copies. Default "test".
 *   destination: Choose one of test, original, copies. Default "copies".
 */
export async function saveCompare<Options extends CallOptions = Record<never, never>>(
  values: SaveCompareArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "save_compare", _args({
    before: values.before,
    after: values.after,
    source: values.source,
    destination: values.destination,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SaveInspectArgs {
  save: string;
  source?: "test" | "original" | "copies";
}

/**
 * Read the native save revision, household and Sim index.
 *
 * Operation `save_inspect`.
 *
 * Args:
 *   save: Save filename, including the .save or backup suffix.
 *   source: Choose one of test, original, copies. Default "test".
 */
export async function saveInspect<Options extends CallOptions = Record<never, never>>(
  values: SaveInspectArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "save_inspect", _args({
    save: values.save,
    source: values.source,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SaveNativeSimArgs {
  save: string;
  simId: string;
  source?: "test" | "original" | "copies";
}

/**
 * Return the verified original SimData wire bytes as base64, including unknown fields.
 *
 * Operation `save_native_sim`.
 *
 * Args:
 *   save: Save filename, including the .save or backup suffix.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   source: Choose one of test, original, copies. Default "test".
 */
export async function saveNativeSim<Options extends CallOptions = Record<never, never>>(
  values: SaveNativeSimArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "save_native_sim", _args({
    save: values.save,
    sim_id: values.simId,
    source: values.source,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SaveSearchArgs {
  save: string;
  query: string;
  source?: "test" | "original" | "copies";
}

/**
 * Find matching Sims or households by ID or name, preserving full-width identifiers.
 *
 * Operation `save_search`.
 *
 * Args:
 *   save: Save filename, including the .save or backup suffix.
 *   query: Name or identifier to match. Empty lists all available matches.
 *   source: Choose one of test, original, copies. Default "test".
 */
export async function saveSearch<Options extends CallOptions = Record<never, never>>(
  values: SaveSearchArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "save_search", _args({
    save: values.save,
    query: values.query,
    source: values.source,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SaveSimArgs {
  save: string;
  simId: string;
  source?: "test" | "original" | "copies";
}

/**
 * Read the selected Sim's base, occult forms, outfits, genetics and exact revisions.
 *
 * Operation `save_sim`.
 *
 * Args:
 *   save: Save filename, including the .save or backup suffix.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   source: Choose one of test, original, copies. Default "test".
 */
export async function saveSim<Options extends CallOptions = Record<never, never>>(
  values: SaveSimArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "save_sim", _args({
    save: values.save,
    sim_id: values.simId,
    source: values.source,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SaveValidateArgs {
  save: string;
  source?: "test" | "original" | "copies";
}

/**
 * Report DBPF and modeled Sim/appearance issues. A result with valid=false needs review.
 *
 * Operation `save_validate`.
 *
 * Args:
 *   save: Save filename, including the .save or backup suffix.
 *   source: Choose one of test, original, copies. Default "test".
 */
export async function saveValidate<Options extends CallOptions = Record<never, never>>(
  values: SaveValidateArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "save_validate", _args({
    save: values.save,
    source: values.source,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface ScreenReceiptArgs {
  revision: string;
}

/**
 * Observe an earlier game input without repeating it. Delivery and UI change are separate.
 *
 * Operation `screen_receipt`.
 *
 * Args:
 *   revision: Exact revision from the matching native read.
 */
export async function screenReceipt<Options extends CallOptions = Record<never, never>>(
  values: ScreenReceiptArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "screen_receipt", _args({
    revision: values.revision,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SeatweavePlanArgs {
  jobs: unknown[];
  parallelism?: number;
}

/**
 * Inspect ordering and conflicting resources without running any job or opening the game.
 *
 * Operation `seatweave_plan`.
 *
 * Args:
 *   jobs: Ordered jobs with unique id, seat, operation, arguments, optional after IDs and explicit execute_write for changes.
 *   parallelism: Maximum independent tasks. Seatweave also enforces available local capacity. Default 4.
 */
export async function seatweavePlan<Options extends CallOptions = Record<never, never>>(
  values: SeatweavePlanArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "seatweave_plan", _args({
    jobs: values.jobs,
    parallelism: values.parallelism,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Verify the local scheduler build and its supported protocol. No desktop permission is needed.
 *
 * Operation `seatweave_status`.
 */
export async function seatweaveStatus<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "seatweave_status", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimInventoryArgs {
  worldRevision: string;
  simId: string;
  offset?: number;
  limit?: number;
}

/**
 * Inspect exact visible native inventory objects and stack quantities for the selected Sim.
 *
 * Operation `sim_inventory`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 20.
 */
export async function simInventory<Options extends CallOptions = Record<never, never>>(
  values: SimInventoryArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_inventory", _args({
    world_revision: values.worldRevision,
    sim_id: values.simId,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimMotivesArgs {
  worldRevision: string;
  simId: string;
}

/**
 * Read the selected Sim's visible native motives with values, bounds and a revision.
 *
 * Operation `sim_motives`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function simMotives<Options extends CallOptions = Record<never, never>>(
  values: SimMotivesArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_motives", _args({
    world_revision: values.worldRevision,
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimNativeFormArgs {
  simId: string;
  form: 1 | 2 | 4 | 8 | 16 | 32 | 64;
}

/**
 * Inspect exact native appearance and owner identity for the requested existing form.
 *
 * Operation `sim_native_form`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   form: Native form bit from the chosen Sim's observation.
 */
export async function simNativeForm<Options extends CallOptions = Record<never, never>>(
  values: SimNativeFormArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_native_form", _args({
    sim_id: values.simId,
    form: values.form,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimNativeRecordArgs {
  simId: string;
}

/**
 * Inspect supported and runtime-discovered native fields for the exact loaded disposable Sim.
 *
 * Operation `sim_native_record`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function simNativeRecord<Options extends CallOptions = Record<never, never>>(
  values: SimNativeRecordArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_native_record", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimProgressionArgs {
  worldRevision: string;
  simId: string;
}

/**
 * Read the Sim's existing careers, levels, and active aspiration milestones and objectives.
 *
 * Operation `sim_progression`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function simProgression<Options extends CallOptions = Record<never, never>>(
  values: SimProgressionArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_progression", _args({
    world_revision: values.worldRevision,
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimRelationshipTracksArgs {
  worldRevision: string;
  simId: string;
  targetSimId: string;
  offset?: number;
  limit?: number;
}

/**
 * List the visible native relationship tracks already present between the selected Sims.
 *
 * Operation `sim_relationship_tracks`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   targetSimId (target_sim_id): Destination Sim's full decimal identifier.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 20.
 */
export async function simRelationshipTracks<Options extends CallOptions = Record<never, never>>(
  values: SimRelationshipTracksArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_relationship_tracks", _args({
    world_revision: values.worldRevision,
    sim_id: values.simId,
    target_sim_id: values.targetSimId,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimRelationshipsArgs {
  worldRevision: string;
  simId: string;
  offset?: number;
  limit?: number;
}

/**
 * List the exact Sim's existing relationship counterparts and default native track scores.
 *
 * Operation `sim_relationships`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 20.
 */
export async function simRelationships<Options extends CallOptions = Record<never, never>>(
  values: SimRelationshipsArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_relationships", _args({
    world_revision: values.worldRevision,
    sim_id: values.simId,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * List the Sims observed by the native Sim manager in the disposable session.
 *
 * Operation `sim_roster`.
 */
export async function simRoster<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_roster", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimSafetyArgs {
  simId: string;
}

/**
 * Inspect native autonomy, death prevention, sunlight and umbrella preferences.
 *
 * Operation `sim_safety`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function simSafety<Options extends CallOptions = Record<never, never>>(
  values: SimSafetyArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_safety", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimSkillCatalogArgs {
  worldRevision: string;
  simId: string;
  offset?: number;
  limit?: number;
}

/**
 * List installed native skill tunings and whether the selected Sim has each skill.
 *
 * Operation `sim_skill_catalog`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 20.
 */
export async function simSkillCatalog<Options extends CallOptions = Record<never, never>>(
  values: SimSkillCatalogArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_skill_catalog", _args({
    world_revision: values.worldRevision,
    sim_id: values.simId,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimSkillsArgs {
  worldRevision: string;
  simId: string;
  offset?: number;
  limit?: number;
}

/**
 * Inspect the selected Sim's native learned skills, levels and exact points.
 *
 * Operation `sim_skills`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 20.
 */
export async function simSkills<Options extends CallOptions = Record<never, never>>(
  values: SimSkillsArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_skills", _args({
    world_revision: values.worldRevision,
    sim_id: values.simId,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface SimStatusArgs {
  simId: string;
}

/**
 * Read the exact native Live Sim, save, household, clock, outfit, and revision.
 *
 * Operation `sim_status`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function simStatus<Options extends CallOptions = Record<never, never>>(
  values: SimStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_status", _args({
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface StudioShapeInspectArgs {
  simId: string;
  form: number;
}

/**
 * Read native face and body modifier rows with their observed values and indexes.
 *
 * Operation `studio_shape_inspect`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   form: Native form bit from the chosen Sim's observation.
 */
export async function studioShapeInspect<Options extends CallOptions = Record<never, never>>(
  values: StudioShapeInspectArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "studio_shape_inspect", _args({
    sim_id: values.simId,
    form: values.form,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface StudioStatusArgs {
  simId: string;
  form: number;
}

/**
 * Read the exact Live Studio appearance, outfit inventory, forms and history revision.
 *
 * Operation `studio_status`.
 *
 * Args:
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   form: Native form bit from the chosen Sim's observation.
 */
export async function studioStatus<Options extends CallOptions = Record<never, never>>(
  values: StudioStatusArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "studio_status", _args({
    sim_id: values.simId,
    form: values.form,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Verify configured installed tool pins and report supported workflows and gaps.
 *
 * Operation `tools_status`.
 */
export async function toolsStatus<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "tools_status", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface TransferInspectArgs {
  document: Record<string, unknown>;
  simId: string;
}

/**
 * Read exact Sim, form, and outfit selectors from a named native copy.
 *
 * Operation `transfer_inspect`.
 *
 * Args:
 *   document: Document for transfer inspect.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 */
export async function transferInspect<Options extends CallOptions = Record<never, never>>(
  values: TransferInspectArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "transfer_inspect", _args({
    document: values.document,
    sim_id: values.simId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface UiReceiptArgs {
  revision: string;
}

/**
 * Read a prior workflow outcome without resubmitting any native input.
 *
 * Operation `ui_receipt`.
 *
 * Args:
 *   revision: Exact revision from the matching native read.
 */
export async function uiReceipt<Options extends CallOptions = Record<never, never>>(
  values: UiReceiptArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "ui_receipt", _args({
    revision: values.revision,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * List implemented measured-label recipes and their independently checked destinations.
 *
 * Operation `ui_workflows`.
 */
export async function uiWorkflows<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "ui_workflows", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface VerifiedFormsExportArgs {
  sourceId: string;
  simId: string;
  householdId: string;
  saveGuid: string;
  slotId: number;
}

/**
 * Verify/export seven sealed canonical appearances from pinned offline copies, with no runtime/write authority.
 *
 * Operation `verified_forms_export`.
 *
 * Args:
 *   sourceId (source_id): Exact source id from the current selection.
 *   simId (sim_id): Exact Sim ID from the selected context. Preserve all digits.
 *   householdId (household_id): Current household ID as an unsigned decimal string.
 *   saveGuid (save_guid): Native save lineage identifier, as decimal text.
 *   slotId (slot_id): Existing normal save slot number. Excludes autosave.
 */
export async function verifiedFormsExport<Options extends CallOptions = Record<never, never>>(
  values: VerifiedFormsExportArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "verified_forms_export", _args({
    source_id: values.sourceId,
    sim_id: values.simId,
    household_id: values.householdId,
    save_guid: values.saveGuid,
    slot_id: values.slotId,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface WorldHouseholdsArgs {
  worldRevision: string;
  offset?: number;
  limit?: number;
}

/**
 * List native households and current roster identities in the loaded save.
 *
 * Operation `world_households`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 20.
 */
export async function worldHouseholds<Options extends CallOptions = Record<never, never>>(
  values: WorldHouseholdsArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "world_households", _args({
    world_revision: values.worldRevision,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface WorldObjectsArgs {
  worldRevision: string;
  offset?: number;
  limit?: number;
}

/**
 * List native object and resource identities available in the loaded zone.
 *
 * Operation `world_objects`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 20.
 */
export async function worldObjects<Options extends CallOptions = Record<never, never>>(
  values: WorldObjectsArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "world_objects", _args({
    world_revision: values.worldRevision,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

export interface WorldSimsArgs {
  worldRevision: string;
  selection?: "household" | "zone" | "save";
  offset?: number;
  limit?: number;
}

/**
 * List managed Sims by active household, loaded zone or selected save.
 *
 * Operation `world_sims`.
 *
 * Args:
 *   worldRevision (world_revision): Current save, household and zone revision from world_status.
 *   selection: Choose one of household, zone, save. Default "zone".
 *   offset: Zero-based position of the first row to return. Default 0.
 *   limit: Maximum records to return for this request. Default 20.
 */
export async function worldSims<Options extends CallOptions = Record<never, never>>(
  values: WorldSimsArgs,
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "world_sims", _args({
    world_revision: values.worldRevision,
    selection: values.selection,
    offset: values.offset,
    limit: values.limit,
  }), { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

/**
 * Read the loaded zone, active lot, client, clock and household roster with a world revision.
 *
 * Operation `world_status`.
 */
export async function worldStatus<Options extends CallOptions = Record<never, never>>(
  options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "world_status", {}, { ...options, allowWrites: false }) as Promise<ClientResult<unknown, Options>>;
}

// Union conveniences use indexed authoritative input types; no second schema or network runtime.
import type { InputByOperation } from "./contracts.ts";
function _unionArgs(values: object, mapping: Record<string, string>): Record<string, unknown> {
  if (!values || typeof values !== "object" || Array.isArray(values)
      || ![Object.prototype, null].includes(Object.getPrototypeOf(values))) throw new TypeError("Read arguments must be a plain object.");
  const object = values as Record<string, unknown>;
  for (const key of Object.keys(object)) if (!Object.hasOwn(mapping, key)) throw new TypeError("Unknown read argument: " + key);
  return Object.fromEntries(Object.entries(mapping).filter(([key]) => object[key] !== undefined).map(([key, wire]) => [wire, object[key]]));
}
export type FormDraftRebaseReviewArgs = {
  "sourceId": InputByOperation["form_draft_rebase_review"]["source_id"];
  "current": InputByOperation["form_draft_rebase_review"]["current"];
  "incoming": InputByOperation["form_draft_rebase_review"]["incoming"];
  "scope": InputByOperation["form_draft_rebase_review"]["scope"];
  "choices": InputByOperation["form_draft_rebase_review"]["choices"];
};
/** Compare two detached branches with their verified base. Pass an empty choice list to inspect conflicts. Operation form_draft_rebase_review. Union input types come from the exact local contract. */
export async function formDraftRebaseReview<Options extends CallOptions = Record<never, never>>(
  values: FormDraftRebaseReviewArgs, options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "form_draft_rebase_review", _unionArgs(values, {"sourceId":"source_id","current":"current","incoming":"incoming","scope":"scope","choices":"choices"}), { ...options, allowWrites: false });
}
export type FormDraftReviewArgs = {
  "sourceId": InputByOperation["form_draft_review"]["source_id"];
  "archive": InputByOperation["form_draft_review"]["archive"];
  "edits": InputByOperation["form_draft_review"]["edits"];
};
/** Preview exact affected rows and obtain a proof for one, several or all rows of an outfit. Operation form_draft_review. Union input types come from the exact local contract. */
export async function formDraftReview<Options extends CallOptions = Record<never, never>>(
  values: FormDraftReviewArgs, options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "form_draft_review", _unionArgs(values, {"sourceId":"source_id","archive":"archive","edits":"edits"}), { ...options, allowWrites: false });
}
export type SaveDraftArgs = {
  "save": InputByOperation["save_draft"]["save"];
  "selection"?: InputByOperation["save_draft"]["selection"];
  "ids"?: InputByOperation["save_draft"]["ids"];
  "source"?: InputByOperation["save_draft"]["source"];
  "offset"?: InputByOperation["save_draft"]["offset"];
  "count"?: InputByOperation["save_draft"]["count"];
};
/** Open all Sims, a household or selected Sims as one native draft. Return a page of slot selectors. Operation save_draft. Union input types come from the exact local contract. */
export async function saveDraft<Options extends CallOptions = Record<never, never>>(
  values: SaveDraftArgs, options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "save_draft", _unionArgs(values, {"save":"save","selection":"selection","ids":"ids","source":"source","offset":"offset","count":"count"}), { ...options, allowWrites: false });
}
export type SimRelationshipTrackArgs = {
  "worldRevision": InputByOperation["sim_relationship_track"]["world_revision"];
  "simId": InputByOperation["sim_relationship_track"]["sim_id"];
  "targetSimId": InputByOperation["sim_relationship_track"]["target_sim_id"];
  "trackId"?: InputByOperation["sim_relationship_track"]["track_id"];
};
/** Read one exact existing visible relationship track and revision for a pair of Sims. Operation sim_relationship_track. Union input types come from the exact local contract. */
export async function simRelationshipTrack<Options extends CallOptions = Record<never, never>>(
  values: SimRelationshipTrackArgs, options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "sim_relationship_track", _unionArgs(values, {"worldRevision":"world_revision","simId":"sim_id","targetSimId":"target_sim_id","trackId":"track_id"}), { ...options, allowWrites: false });
}
export type StudioItemsArgs = {
  "simId": InputByOperation["studio_items"]["sim_id"];
  "form": InputByOperation["studio_items"]["form"];
  "expectedRevision": InputByOperation["studio_items"]["expected_revision"];
  "cursor"?: InputByOperation["studio_items"]["cursor"];
  "limit"?: InputByOperation["studio_items"]["limit"];
  "outfitIndex"?: InputByOperation["studio_items"]["outfit_index"];
};
/** Read a bounded page of equipped Studio parts with exact resource and outfit identities. Operation studio_items. Union input types come from the exact local contract. */
export async function studioItems<Options extends CallOptions = Record<never, never>>(
  values: StudioItemsArgs, options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "studio_items", _unionArgs(values, {"simId":"sim_id","form":"form","expectedRevision":"expected_revision","cursor":"cursor","limit":"limit","outfitIndex":"outfit_index"}), { ...options, allowWrites: false });
}
export type StudioPartInspectArgs = {
  "simId": InputByOperation["studio_part_inspect"]["sim_id"];
  "form": InputByOperation["studio_part_inspect"]["form"];
  "outfitIndex": InputByOperation["studio_part_inspect"]["outfit_index"];
  "bodyType": InputByOperation["studio_part_inspect"]["body_type"];
  "partIndex"?: InputByOperation["studio_part_inspect"]["part_index"];
  "color"?: InputByOperation["studio_part_inspect"]["color"];
};
/** Read an equipped part's exact resource and replacement or numeric color metadata. Operation studio_part_inspect. Union input types come from the exact local contract. */
export async function studioPartInspect<Options extends CallOptions = Record<never, never>>(
  values: StudioPartInspectArgs, options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "studio_part_inspect", _unionArgs(values, {"simId":"sim_id","form":"form","outfitIndex":"outfit_index","bodyType":"body_type","partIndex":"part_index","color":"color"}), { ...options, allowWrites: false });
}
export type TransferReviewArgs = {
  "source": InputByOperation["transfer_review"]["source"];
  "current": InputByOperation["transfer_review"]["current"];
  "base"?: InputByOperation["transfer_review"]["base"];
};
/** Review field-by-field copy or three-way merge and return its pinned revision. Operation transfer_review. Union input types come from the exact local contract. */
export async function transferReview<Options extends CallOptions = Record<never, never>>(
  values: TransferReviewArgs, options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "transfer_review", _unionArgs(values, {"source":"source","current":"current","base":"base"}), { ...options, allowWrites: false });
}
export type VisualCompareArgs = {
  "gameFrame": InputByOperation["visual_compare"]["game_frame"];
  "externalRun": InputByOperation["visual_compare"]["external_run"];
  "regions"?: InputByOperation["visual_compare"]["regions"];
};
/** Compare pinned native game/editor frames and named pixel regions; never assert visual parity. Operation visual_compare. Union input types come from the exact local contract. */
export async function visualCompare<Options extends CallOptions = Record<never, never>>(
  values: VisualCompareArgs, options?: Options,
): Promise<ClientResult<unknown, Options>> {
  return call(SITE, "visual_compare", _unionArgs(values, {"gameFrame":"game_frame","externalRun":"external_run","regions":"regions"}), { ...options, allowWrites: false });
}
