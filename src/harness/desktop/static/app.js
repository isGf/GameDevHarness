
const byId = id => document.getElementById(id);
const chat = byId("chat");
const stream = byId("stream");
const emptyState = byId("emptyState");
const composerArea = byId("composerArea");
const conversation = composerArea.parentElement;
const emptyComposerSlot = byId("emptyComposerSlot");

function setEmptyState(isEmpty) {
  const destination = isEmpty ? emptyComposerSlot : conversation;
  const restoreFocus = document.activeElement === promptInput;
  emptyState.hidden = !isEmpty;
  if (composerArea.parentElement !== destination) {
    destination.append(composerArea);
    resizeComposer();
    if (restoreFocus) promptInput.focus({ preventScroll: true });
  }
}
const promptInput = byId("promptInput");
const sendBtn = byId("sendBtn");
const resumeRunBtn = byId("resumeRunBtn");
const stopBtn = byId("stopBtn");
const newSessionBtn = byId("newSessionBtn");
const agentSelect = byId("agentSelect");
const agentMenu = byId("agentMenu");
const agentPickerAvatar = byId("agentPickerAvatar");
const agentPickerName = byId("agentPickerName");
const agentSettingsBtn = byId("agentSettingsBtn");
const createAgentBtn = byId("createAgentBtn");
const workspaceButton = byId("workspaceButton");
const agentSettings = byId("agentSettingsDialog");
const historyDialog = byId("historyDialog");
const localDialogs = {
  create_agent: byId("createAgentDialog"),
  save_agent: agentSettings,
  save_agent_mcp: agentSettings,
  rename_agent: agentSettings,
  remove_agent: agentSettings,
  add_memory_entry: agentSettings,
  update_memory_entry: agentSettings,
  delete_memory_entry: agentSettings,
  import_agent_skill: agentSettings,
  update_agent_skill: agentSettings,
  remove_agent_skill: agentSettings,
  set_workspace: byId("workspaceDialog"),
  rename_workspace: historyDialog,
  rename_session: historyDialog,
  delete_session: historyDialog,
};
const sessionList = byId("sessionList");
const sessionError = byId("sessionError");
const runStatus = byId("runStatus");
const adjustBudgetBtn = byId("adjustBudgetBtn");
const agentTaskLimitMode = byId("agentTaskLimitMode");
const agentTaskLimit = byId("agentTaskLimit");
const editTaskBtn = byId("editTaskBtn");
const settings = byId("settings");
const skillPoolForm = byId("skillPoolForm");
const removeSkillDialog = byId("removeSkillDialog");
const removeSkillForm = byId("removeSkillForm");
const chatSkillSelect = byId("chatSkillSelect");
const chatSkillMenu = byId("chatSkillMenu");
const selectedSkills = new Set();
const directoryButtons = [...document.querySelectorAll("[data-open-skill-directory]")];
let directoryStatusScope;
const appearanceForm = byId("appearanceForm");
const appearanceFields = byId("appearanceFields");
const saveAppearanceBtn = byId("saveAppearanceBtn");
const appearanceStatus = byId("appearanceStatus");
const narrowSettings = matchMedia("(max-width: 560px)");
const applyConfigBtn = byId("applyConfigBtn");
const applyPermissionsBtn = byId("applyPermissionsBtn");
const profileSelect = byId("profileSelect");
const deleteProfileBtn = byId("deleteProfileBtn");
const deleteProfileDialog = byId("deleteProfileDialog");
const deleteProfileForm = byId("deleteProfileForm");
const profileName = byId("profileName");
const providerSelect = byId("providerSelect");
const modelInput = byId("modelInput");
const profileModels = byId("profileModels");
const contextBudgetSelect = byId("contextBudgetSelect");
const contextBudgetInput = byId("contextBudgetInput");
const CONTEXT_BUDGET_PRESETS = new Set(["24000", "32000", "64000", "128000", "200000", "256000", "512000", "1000000", "2000000"]);
const contextBudgetByModel = new Map();

function parseContextBudgetText(raw) {
  const cleaned = String(raw || "").trim().replace(/,/g, "").replace(/\s+/g, "");
  if (!cleaned) return null;
  const match = /^(\d+(?:\.\d+)?)([km])?$/i.exec(cleaned);
  if (!match) return NaN;
  const num = Number(match[1]);
  const unit = (match[2] || "").toLowerCase();
  const mult = unit === "m" ? 1000000 : unit === "k" ? 1000 : 1;
  return Math.round(num * mult);
}
const reasoningLabels = { none: "关闭", minimal: "极低", low: "低", medium: "中", high: "高", xhigh: "极高" };
const reasoningDescriptions = {
  "": "不覆盖参数，按模型默认策略",
  none: "关闭深度思考，响应最快",
  minimal: "极简思考，低延迟",
  low: "轻量思考，适合简单问答",
  medium: "平衡速度与推理深度",
  high: "深度推理，适合复杂编码与排错",
  xhigh: "最高推理投入，耗时会更长",
};
const addModelBtn = byId("addModelBtn");
const removeModelBtn = byId("removeModelBtn");
const addCatalogModels = byId("addCatalogModels");
const baseUrlInput = byId("baseUrlInput");
const apiKeyInput = byId("apiKeyInput");
const keyEnvInput = byId("keyEnvInput");
const clearKeyCheck = byId("clearKeyCheck");
const fetchModelsBtn = byId("fetchModelsBtn");
const modelResults = byId("modelResults");
const modelFetchStatus = byId("modelFetchStatus");
const checkConnectivityBtn = byId("checkConnectivityBtn");
const checkVisionBtn = byId("checkVisionBtn");
const modelCheckStatus = byId("modelCheckStatus");
const defaultProfileCheck = byId("defaultProfileCheck");
const autoApproveCheck = byId("autoApproveCheck");
const configStatus = byId("configStatus");
const permissionStatus = byId("permissionStatus");
const workspaceBadge = byId("workspaceBadge");
const currentModel = byId("currentModel");
const modelMenu = byId("modelMenu");
const modelMenuList = byId("modelMenuList");
const modelMenuEffort = byId("modelMenuEffort");
const modelMenuEffortModel = byId("modelMenuEffortModel");
const modelMenuEffortPills = byId("modelMenuEffortPills");
const detailsBtn = byId("detailsBtn");
const fileReviewBtn = byId("fileReviewBtn");
const fileReviewPanel = byId("fileReview");
const reviewTask = byId("reviewTask");
const reviewFiles = byId("reviewFiles");
const reviewDiff = byId("reviewDiff");
let reviewRequestId = 0;
const traceBtn = byId("traceBtn");
const tracePanel = byId("tracePanel");
const unityPanel = byId("unityPanel");
const blenderPanel = byId("blenderPanel");
const traceRun = byId("traceRun");
const traceSummary = byId("traceSummary");
const traceSkills = byId("traceSkills");
const traceError = byId("traceError");
const traceTimeline = byId("traceTimeline");
let traceRequestId = 0;
let cacheRequestId = 0;
let cacheReviewData = null;
const memorySearchInput = byId("memorySearchInput");
const memorySearchClear = byId("memorySearchClear");
const newMemoryInput = byId("newMemoryInput");
const memoryListStatus = byId("memoryListStatus");
const memoryEntriesList = byId("memoryEntriesList");
let memorySearchRequestId = 0;
let memorySearchTimer = null;
let editingMemoryId = null;
const sessionSearchInput = byId("sessionSearchInput");
let sessionSearchRequestId = 0;
let sessionSearchTimer = null;
const chatDetails = byId("chatDetails");
const workspaceBody = byId("workspaceBody");
const inspector = byId("inspector");
const inspectorTitle = byId("inspectorTitle");
const closeInspectorBtn = byId("closeInspectorBtn");
const toggleRailBtn = byId("toggleRailBtn");
const permissionPill = byId("permissionPill");
const unityStatusPill = byId("unityStatusPill");
const unityUpdateBadge = byId("unityUpdateBadge");
const blenderStatusPill = byId("blenderStatusPill");
let blenderLiveConnected = false;
let blenderLaunchPollTimer = 0;
const scrollBottomBtn = byId("scrollBottomBtn");
const removeAgentDialog = byId("removeAgentDialog");
const removeAgentForm = byId("removeAgentForm");
const dataPath = byId("dataPath");

const toolCards = new Map();
const dateFormat = new Intl.DateTimeFormat("zh-CN", {
  month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
});
let ws;
let reconnectAttempts = 0;
let ready = false;
let pending = "";
let running = false;
let stopping = false;
let sessionId = null;
let reopenId = null;
let canResume = false;
let sessions = [];
let modelState;
let conversationUsage;
let modelFetch;
let modelCheck;
const visionProofs = new Map();
let replaying = false;
let following = true;
let assistant = null;
let textPart = null;
let bufferedText = "";
let liveActivity = null;
let liveTurn = 1;
let activeThinking = null;
let activeToolGroup = null;
let queuedDraft = null;
let completedRunCount = 0;
let renderedUserMessageCount = 0;
let pendingRecallUserIndex = null;
let requiredBudget = null;
let taskLimitReached = false;
let lastTask = null;
let mcpConnections = [];
let mcpBusy = false;
let agentMcpLoaded = false;
let draftAttachments = [];
let attachmentRead = null;
let submittedDraft = false;
let submittedFromQueue = false;
const attachmentLimit = 4 * 1024 * 1024;
const imageTypes = new Set(["image/png", "image/jpeg", "image/webp"]);
const composer = byId("composer");
const attachBtn = byId("attachBtn");
const attachmentInput = byId("attachmentInput");
let budgetSettingsRequested = false;
const availableDuringRun = new Set([
  "inspect_agent", "save_agent", "save_agent_mcp", "install_pool_skill", "open_skill_directory",
  "open_session", "new_session", "select_agent", "create_agent", "rename_session", "delete_session", "fork_session",
  "rename_workspace", "open_workspace_folder",
  "open_unity_worklog", "check_unity_connection", "audit_unity_missing", "find_unity_references",
  "check_blender_connection", "audit_blender_mesh", "install_blender_plugin", "launch_blender",
  "set_full_auto",
]);
const permissionMenu = byId("permissionMenu");
const permModeNormalBtn = byId("permModeNormalBtn");
const permModeFullAutoBtn = byId("permModeFullAutoBtn");
const permModeNormalDesc = byId("permModeNormalDesc");
const openPermissionSettingsBtn = byId("openPermissionSettingsBtn");
let fullAutoEnabled = false;
let approvalTitleTimer = 0;
let baseDocumentTitle = document.title || "GameDevHarness";
let approvalAudioCtx = null;

function playApprovalChime() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    if (!approvalAudioCtx) approvalAudioCtx = new AudioCtx();
    if (approvalAudioCtx.state === "suspended") approvalAudioCtx.resume().catch(() => {});
    const now = approvalAudioCtx.currentTime;
    for (const [freq, start, dur] of [[660, 0, 0.11], [880, 0.12, 0.14]]) {
      const osc = approvalAudioCtx.createOscillator();
      const gain = approvalAudioCtx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, now + start);
      gain.gain.setValueAtTime(0.001, now + start);
      gain.gain.exponentialRampToValueAtTime(0.08, now + start + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.001, now + start + dur);
      osc.connect(gain);
      gain.connect(approvalAudioCtx.destination);
      osc.start(now + start);
      osc.stop(now + start + dur + 0.02);
    }
  } catch {}
}

function clearApprovalAlert() {
  if (approvalTitleTimer) {
    clearInterval(approvalTitleTimer);
    approvalTitleTimer = 0;
  }
  if (document.title !== baseDocumentTitle) document.title = baseDocumentTitle;
}

function notifyApprovalNeeded(label) {
  playApprovalChime();
  clearApprovalAlert();
  const alertTitle = `【等待确认】${label} - ${baseDocumentTitle}`;
  let toggle = true;
  document.title = alertTitle;
  approvalTitleTimer = setInterval(() => {
    toggle = !toggle;
    document.title = toggle ? alertTitle : baseDocumentTitle;
  }, 900);
  if (document.hidden && typeof Notification !== "undefined") {
    if (Notification.permission === "granted") {
      try { new Notification("GameDevHarness 等待确认", { body: `需要你确认操作：${label}` }); } catch {}
    } else if (Notification.permission === "default") {
      Notification.requestPermission().then(perm => {
        if (perm === "granted" && document.hidden) {
          try { new Notification("GameDevHarness 等待确认", { body: `需要你确认操作：${label}` }); } catch {}
        }
      }).catch(() => {});
    }
  }
}

function renderFullAutoPill() {
  renderPermissionPill();
}
function positionPermissionMenu() {
  if (!permissionMenu || !permissionPill) return;
  const rect = permissionPill.getBoundingClientRect();
  const menuW = Math.min(290, window.innerWidth - 24);
  const left = Math.max(12, Math.min(rect.left, window.innerWidth - menuW - 12));
  permissionMenu.style.left = left + "px";
  permissionMenu.style.top = (rect.bottom + 6) + "px";
}
if (permissionMenu) {
  permissionMenu.addEventListener("beforetoggle", event => {
    const opening = event.newState === "open";
    permissionPill?.setAttribute("aria-expanded", String(opening));
    if (opening) positionPermissionMenu();
  });
}
if (permModeNormalBtn) {
  permModeNormalBtn.onclick = () => {
    permissionMenu?.hidePopover();
    if (ready && fullAutoEnabled) send({ type: "set_full_auto", enabled: false });
  };
}
if (permModeFullAutoBtn) {
  permModeFullAutoBtn.onclick = () => {
    permissionMenu?.hidePopover();
    if (ready && !fullAutoEnabled) send({ type: "set_full_auto", enabled: true });
  };
}
if (openPermissionSettingsBtn) {
  openPermissionSettingsBtn.onclick = () => {
    permissionMenu?.hidePopover();
    if (modelState?.agent) {
      budgetSettingsRequested = true;
      requestSession({ type: "inspect_agent" });
    } else {
      openSettings(byId("permissionsTab"));
    }
  };
}
let textFrame = 0;
let scrollFrame = 0;

function element(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function setConfigStatus(text, error = false) {
  configStatus.textContent = text;
  configStatus.classList.toggle("error", error);
}

function setPermissionStatus(text, error = false) {
  permissionStatus.textContent = text;
  permissionStatus.classList.toggle("error", error);
}

function setRunStatus(text) {
  runStatus.textContent = text;
  runStatus.dataset.running = String(running);
}

function updateControls() {
  const unavailable = !ready || Boolean(pending);
  const hasDraft = Boolean(promptInput.value.trim() || draftAttachments.length);
  const canQueue = running && !unavailable && !attachmentRead && hasDraft;
  const sendBtnIcon = byId("sendBtnIcon");
  sendBtn.hidden = running && !hasDraft;
  sendBtn.disabled = running ? !canQueue : (unavailable || Boolean(attachmentRead));
  const steerQueuedBtn = byId("steerQueuedBtn");
  if (steerQueuedBtn) steerQueuedBtn.disabled = !ready || Boolean(pending);
  sendBtn.setAttribute("aria-label", running ? "加入队列" : "发送");
  sendBtn.title = running ? "加入队列，本轮结束后自动发送（Enter）" : "发送消息（Enter）";
  if (sendBtnIcon) {
    sendBtnIcon.innerHTML = running
      ? '<path d="M4 6h10M4 12h7M4 18h7M17 11v8M13 15h8"/>'
      : '<path d="M12 19V5m-7 7 7-7 7 7"/>';
  }
  attachBtn.disabled = unavailable || Boolean(attachmentRead);
  for (const button of byId("attachmentChips").querySelectorAll("button")) button.disabled = attachBtn.disabled;
  promptInput.readOnly = submittedDraft;
  if (byId("attachmentStatus").dataset.visionHint === "true" && canSendImages()) setAttachmentStatus("");
  const noticeActions = stream.querySelector(".run-notice .approval-actions");
  const canContinue = canResume && !running && !requiredBudget && !taskLimitReached;
  const canEdit = canResume && !running && Boolean(requiredBudget) && Boolean(lastTask);
  const canAdjust = canResume && !running && taskLimitReached && Boolean(modelState?.agent);
  resumeRunBtn.hidden = Boolean(noticeActions) || !canContinue;
  resumeRunBtn.disabled = unavailable || running;
  editTaskBtn.hidden = Boolean(noticeActions) || !canEdit;
  adjustBudgetBtn.hidden = Boolean(noticeActions) || !canAdjust;
  editTaskBtn.disabled = adjustBudgetBtn.disabled = unavailable;
  if (noticeActions) {
    for (const [action, visible] of Object.entries({ resume: canContinue, edit: canEdit, budget: canAdjust })) {
      const button = noticeActions.querySelector(`[data-recovery="${action}"]`);
      button.hidden = !visible;
      button.disabled = unavailable;
    }
  }
  stopBtn.hidden = !running;
  stopBtn.disabled = !ready || stopping;
  newSessionBtn.disabled = unavailable;
  agentSelect.disabled = unavailable;
  if (agentSelect.disabled && agentMenu.matches(":popover-open")) agentMenu.hidePopover();
  createAgentBtn.disabled = agentSettingsBtn.disabled = workspaceButton.disabled = unavailable;
  const isUnityWorkspace = isCurrentUnityWorkspace();
  unityStatusPill.disabled = !ready;
  if (!isUnityWorkspace && !unityPanel.hidden) setUnityPanelOpen(false);
  const showBlender = shouldShowBlenderUi();
  blenderStatusPill.disabled = !ready;
  if (!showBlender && !blenderPanel.hidden) setBlenderPanelOpen(false);
  const installBlenderBtn = byId("installBlenderPluginBtn");
  if (installBlenderBtn) {
    const bStatus = modelState?.blender_plugin?.status || "";
    const bUpdate = bStatus === "update_available";
    const launchBtn = byId("launchBlenderBtn");
    if (launchBtn) {
      launchBtn.hidden = blenderLiveConnected;
      launchBtn.disabled = unavailable;
    }
    installBlenderBtn.disabled = unavailable;
    installBlenderBtn.textContent = modelState?.agent
      ? (bUpdate ? "更新 Blender MCP" : "安装 Blender MCP")
      : (bUpdate ? "更新 Blender 插件" : "安装 Blender 插件");
    installBlenderBtn.classList.toggle("warn-btn", bUpdate);
    byId("checkBlenderConnectionBtn").disabled = unavailable;
    byId("auditBlenderMeshBtn").disabled = unavailable;
    byId("chooseBlenderExeBtn").disabled = unavailable;
  }
  const installUnityPluginBtn = byId("installUnityPluginBtn");
  installUnityPluginBtn.disabled = unavailable || running || !isUnityWorkspace;
  byId("checkUnityConnectionBtn").disabled = unavailable || !isUnityWorkspace;
  byId("refreshUnityBtn").disabled = unavailable || !isUnityWorkspace;
  byId("auditUnityMissingBtn").disabled = unavailable || !isUnityWorkspace;
  byId("chooseUnityAssetBtn").disabled = unavailable || !isUnityWorkspace;
  byId("findUnityRefsBtn").disabled = unavailable || !isUnityWorkspace || !byId("unityRefAssetInput").value.trim();
  byId("openUnityWorklogBtn").disabled = unavailable || !isUnityWorkspace;
  const unityUpdate = modelState?.unity_plugin_status === "update_available";
  installUnityPluginBtn.textContent = modelState?.agent
    ? (unityUpdate ? "更新 Unity MCP" : "安装 Unity MCP")
    : (unityUpdate ? "更新 Unity 插件" : "安装 Unity 插件");
  installUnityPluginBtn.classList.toggle("warn-btn", unityUpdate);
  installUnityPluginBtn.title = modelState?.agent
    ? "为当前 Agent 安装或更新 Unity 查询、预览和改动工具，执行改动仍需审批"
    : "将插件安装或更新到当前项目。使用 Unity 工具需要自建 Agent";
  unityUpdateBadge.hidden = !modelState?.unity_available || !unityUpdate;
  renderUnityPluginState();
  for (const dialog of new Set(Object.values(localDialogs))) {
    for (const button of dialog.querySelectorAll('[type="submit"]')) {
      button.disabled = dialog === historyDialog || dialog === localDialogs.create_agent
        || (dialog === agentSettings && !button.closest("#agentMemoryPanel")) ? unavailable : (unavailable || running);
    }
  }
  byId("installPoolSkillBtn").disabled = unavailable;
  for (const button of byId("skillPoolList").querySelectorAll("[data-pool-skill-update]")) button.disabled = unavailable;
  byId("saveAgentMcpBtn").disabled = unavailable || mcpBusy || !agentMcpLoaded;
  for (const button of agentSettings.querySelectorAll("[data-skill-action]")) button.disabled = unavailable || running;
  removeSkillForm.querySelector('[type="submit"]').disabled = unavailable || running;
  for (const button of directoryButtons) button.disabled = unavailable;
  const installedSkills = modelState?.agent?.skills ?? [];
  chatSkillSelect.disabled = unavailable || installedSkills.length === 0;
  if (chatSkillSelect.disabled && chatSkillMenu.matches(":popover-open")) chatSkillMenu.hidePopover();
  for (const button of sessionList.querySelectorAll("button")) {
    if (button.classList.contains("project-folder-toggle")) {
      button.disabled = false;
      continue;
    }
    button.disabled = unavailable || button.hasAttribute("data-session-busy");
  }
  applyConfigBtn.disabled = !ready || running || Boolean(pending);
  applyPermissionsBtn.disabled = applyConfigBtn.disabled;
  if (modelCheck) applyConfigBtn.disabled = true;
  const compactBtn = byId("compactContextBtn");
  if (compactBtn) {
    const canCompact = Boolean(modelState?.context_status?.can_compact);
    compactBtn.disabled = !ready || running || Boolean(pending) || !canCompact;
    compactBtn.textContent = pending === "compact_conversation" ? "正在压缩…" : "压缩对话";
    const compactStatusEl = byId("compactContextStatus");
    if (compactStatusEl && !compactStatusEl.classList.contains("error") && pending !== "compact_conversation") {
      if (running) compactStatusEl.textContent = "本轮结束后可压缩";
      else if (!canCompact && modelState?.context_status) compactStatusEl.textContent = "至少 2 轮对话后可压缩";
      else if (["本轮结束后可压缩", "至少 2 轮对话后可压缩"].includes(compactStatusEl.textContent)) compactStatusEl.textContent = "";
    }
  }
  for (const btn of stream.querySelectorAll(".fork-turn-btn, .recall-msg-btn")) btn.disabled = unavailable || running;
  deleteProfileBtn.disabled = applyConfigBtn.disabled || !profileSelect.value;
  autoApproveCheck.disabled = applyPermissionsBtn.disabled;
  currentModel.disabled = !ready || running || Boolean(pending);
  if (currentModel.disabled && modelMenu.matches(":popover-open")) modelMenu.hidePopover();
  detailsBtn.disabled = !ready;
  fileReviewBtn.disabled = !ready;
  traceBtn.disabled = !ready;
  fetchModelsBtn.disabled = !ready || Boolean(modelFetch) || Boolean(pending);
  addModelBtn.disabled = !modelInput.value.trim();
  removeModelBtn.disabled = !profileModels.value;
  addCatalogModels.disabled = !modelResults.querySelector("input:checked:not(:disabled)");
  checkConnectivityBtn.disabled = !ready || Boolean(modelCheck) || Boolean(pending) || !profileModels.value;
  checkVisionBtn.disabled = checkConnectivityBtn.disabled;
  applyConfigBtn.textContent = pending === "save_profile" ? "正在保存…" : "保存并应用";
  if (!running && configStatus.textContent === "本轮结束后可应用配置。") {
    setConfigStatus("现在可以应用配置。");
  }
  if (!running && permissionStatus.textContent === "本轮结束后可应用权限。") {
    setPermissionStatus("");
  }
}

function send(data) {
  if (ws?.readyState !== WebSocket.OPEN) return false;
  ws.send(JSON.stringify(data));
  return true;
}

function requestSession(message) {
  if (!ready || (running && !availableDuringRun.has(message.type)) || pending || !send(message)) return;
  pending = message.type;
  sessionError.textContent = "";
  if (pending === "save_profile") setConfigStatus("正在保存配置…");
  if (pending === "delete_profile") setConfigStatus("正在删除配置…");
  if (pending === "update_permissions") setPermissionStatus("正在应用权限…");
  if (pending === "install_pool_skill") setLocalStatus(skillPoolForm, "正在安装…", false);
  if (pending === "update_pool_skill") setLocalStatus(skillPoolForm, "正在更新技能池…", false);
  if (pending === "install_unity_plugin") setUnityActionStatus("正在安装/更新插件…", false);
  if (pending === "check_unity_connection") setUnityActionStatus("正在检测 Unity 连接…", false);
  if (pending === "refresh_unity_assets") setUnityActionStatus("正在触发 Unity 资产刷新…", false);
  if (pending === "open_unity_worklog") setUnityPanelStatus("unityWorklogStatus", "正在定位开发日志…", false);
  if (pending === "audit_unity_missing") setUnityPanelStatus("unityAuditSummary", "正在扫描缺失脚本与引用…", false);
  if (pending === "find_unity_references") setUnityPanelStatus("unityRefsSummary", "正在扫描 GUID 引用…", false);
  if (pending === "install_blender_plugin") setBlenderActionStatus("正在安装并启用 Blender 插件…", false);
  if (pending === "launch_blender") setBlenderActionStatus("正在启动 Blender…", false);
  if (pending === "check_blender_connection") setBlenderActionStatus("正在检测 Blender 连接…", false);
  if (pending === "audit_blender_mesh") setUnityPanelStatus("blenderAuditSummary", "正在扫描 Blender 场景网格…", false);
  if (localDialogs[pending] === agentSettings) {
    const progress = {
      import_agent_skill: "正在安装技能…",
      update_agent_skill: "正在更新技能…",
      remove_agent_skill: "正在删除技能…",
    };
    const form = pending === "save_agent_mcp" ? byId("agentMcpForm") : agentSettings;
    setLocalStatus(form, progress[pending] || "正在保存…", false);
  }
  updateControls();
}

function showLocalDialog(dialog) {
  setLocalStatus(dialog, "");
  dialog.showModal();
}

function setLocalStatus(dialog, message, error = Boolean(message)) {
  const status = dialog === agentSettings ? byId("agentSettingsStatus") : dialog.querySelector("[role=status]");
  status.textContent = message;
  status.classList.toggle("error", error);
}

function setUnityPanelStatus(id, message, error = false) {
  const el = byId(id);
  if (!el) return;
  el.textContent = message;
  el.classList.toggle("error", Boolean(error));
}

function setUnityActionStatus(message, error = false, detail = "") {
  setUnityPanelStatus("unityActionStatus", message, error);
  const details = byId("unityStatusDetails");
  if (detail) {
    details.querySelector("summary").textContent = "详情";
    details.querySelector("span").textContent = detail;
    details.hidden = false;
  } else {
    details.open = false;
    details.hidden = true;
    details.querySelector("span").textContent = "";
  }
}

function setBlenderActionStatus(message, error = false, detail = "") {
  setUnityPanelStatus("blenderActionStatus", message, error);
  const details = byId("blenderStatusDetails");
  if (!details) return;
  if (detail) {
    details.querySelector("summary").textContent = "详情";
    details.querySelector("span").textContent = detail;
    details.hidden = false;
  } else {
    details.open = false;
    details.hidden = true;
    details.querySelector("span").textContent = "";
  }
}

function renderWorkspace(path, displayName = "") {
  workspaceBadge.textContent = displayName || path || "选择工作目录";
  workspaceButton.title = path ? `${path}（点击更改工作目录或项目名称）` : "设置此对话的工作目录";
  byId("settingsWorkspace").textContent = path || "未设置";
}

function agentInitial(name) {
  const clean = String(name || "G").trim();
  return Array.from(clean)[0]?.toUpperCase() || "G";
}

function renderAgents(data) {
  const active = data.agents.find(item => item.id === data.agent_id) || data.agents[0];
  agentPickerName.textContent = active ? active.name : "默认 Agent";
  agentPickerAvatar.textContent = agentInitial(active?.name);
  agentSelect.title = active ? active.name : "";

  agentMenu.replaceChildren();
  for (const item of data.agents) {
    const option = element("button", "button agent-option");
    option.type = "button";
    option.dataset.agentId = item.id;
    option.dataset.name = item.name;
    const isCurrent = item.id === data.agent_id;
    option.setAttribute("aria-pressed", String(isCurrent));
    const avatar = element("span", "agent-avatar", agentInitial(item.name));
    avatar.setAttribute("aria-hidden", "true");
    const nameEl = element("span", "agent-option-name", item.name);
    const metaEl = element("span", "agent-option-meta", item.id === "" ? "内置" : "");
    const checkEl = element("span", "agent-option-check", isCurrent ? "✓" : "");
    checkEl.setAttribute("aria-hidden", "true");
    option.append(avatar, nameEl, metaEl, checkEl);
    option.onclick = () => {
      agentMenu.hidePopover();
      if (!isCurrent) requestSession({ type: "select_agent", id: item.id });
    };
    agentMenu.append(option);
  }
  agentSettingsBtn.hidden = !data.agent;
  const skillUpdateCount = data.agent ? Object.keys(data.agent.skill_updates || {}).length : 0;
  agentSettingsBtn.classList.toggle("has-update", skillUpdateCount > 0);
  agentSettingsBtn.title = skillUpdateCount > 0
    ? `配置当前 Agent（${skillUpdateCount} 个技能可更新）`
    : "配置当前 Agent";
  byId("globalDefaultRow").hidden = Boolean(data.agent);
  renderAgentActivity(data.agent_activity);
  renderPermissionPill(data);
}

function renderPermissionPill(data = modelState) {
  if (!data) { permissionPill.hidden = true; return; }
  permissionPill.hidden = false;
  permissionPill.classList.remove("warn", "ok");
  let summary = "";
  let isAllAutoByConfig = false;
  if (data.agent?.permissions) {
    const p = data.agent.permissions;
    const grants = data.agent.mcp_tools || {};
    const hasUnityMcp = Boolean(unityMcpId ? grants[unityMcpId]?.length : Object.values(grants).some(list => list?.some(t => t.startsWith("unity_"))));
    const bId = data.blender_mcp_id || blenderMcpId;
    const hasBlenderMcp = Boolean(bId ? grants[bId]?.length : Object.values(grants).some(list => list?.some(t => t.startsWith("blender_"))));
    const parts = [];
    if (p.read_files) parts.push("读");
    if (p.write_files === "allow") parts.push("写自动");
    else if (p.write_files === "ask") parts.push("写审批");
    if (p.shell === "allow") parts.push("Shell 自动");
    else if (p.shell === "ask") parts.push("Shell 审批");
    if (p.unity_edits === "allow") parts.push("Unity 自动");
    if (p.blender_edits === "allow") parts.push("Blender 自动");
    summary = parts.length ? parts.join(" · ") : "纯对话";
    const unityAutoOk = !hasUnityMcp || p.unity_edits === "allow";
    const blenderAutoOk = !hasBlenderMcp || p.blender_edits === "allow";
    isAllAutoByConfig = (p.write_files !== "ask") && (p.shell !== "ask") && unityAutoOk && blenderAutoOk && (
      hasUnityMcp || hasBlenderMcp || p.unity_edits === "allow" || p.blender_edits === "allow"
    );
  } else {
    const auto = Boolean(data.auto_approve);
    summary = auto ? "自动批准写入/命令" : "写入/命令需确认";
  }
  if (permModeNormalDesc) permModeNormalDesc.textContent = `当前配置：${summary}`;
  if (permModeNormalBtn) permModeNormalBtn.setAttribute("aria-checked", String(!fullAutoEnabled));
  if (permModeFullAutoBtn) permModeFullAutoBtn.setAttribute("aria-checked", String(fullAutoEnabled));
  if (openPermissionSettingsBtn) {
    openPermissionSettingsBtn.textContent = data.agent ? "配置 Agent 运行权限…" : "配置默认会话权限…";
  }
  if (fullAutoEnabled) {
    permissionPill.textContent = "全自动运行";
    permissionPill.classList.add("ok");
    permissionPill.title = "已开启全自动模式：全部已启用工具免审批执行（点击切换或关闭）";
  } else {
    permissionPill.textContent = isAllAutoByConfig ? "全自动（按配置）" : summary;
    permissionPill.classList.add(isAllAutoByConfig ? "ok" : "warn");
    permissionPill.title = `当前权限：${summary}（点击切换全自动模式或修改运行权限）`;
  }
}

function renderAgentActivity(activity = {}) {
  for (const option of agentMenu.querySelectorAll(".agent-option")) {
    const id = option.dataset.agentId;
    const status = activity[id];
    const details = [];
    if (status?.running) details.push(status.running + " 运行中");
    if (status?.approval) details.push(status.approval + " 待审批");
    const metaEl = option.querySelector(".agent-option-meta");
    if (metaEl) metaEl.textContent = details.length ? details.join(" · ") : (id === "" ? "内置" : "");
  }
}

const FOLDER_STATE_KEY = "gdh_folder_open_state";
let folderOpenState = {};
try {
  const savedFolders = JSON.parse(localStorage.getItem(FOLDER_STATE_KEY) || "{}");
  if (savedFolders && typeof savedFolders === "object") folderOpenState = savedFolders;
} catch {}
let lastAutoExpandedSessionId = null;

function saveFolderOpenState() {
  try { localStorage.setItem(FOLDER_STATE_KEY, JSON.stringify(folderOpenState)); } catch {}
}

function normalizeWorkspaceKeyClient(raw) {
  const cleaned = String(raw || "").trim().replace(/\//g, "\\").replace(/\\+$/, "");
  return cleaned.toLowerCase();
}

function positionPopoverAtPointer(popover, event) {
  popover.showPopover();
  const menuRect = popover.getBoundingClientRect();
  const gap = 8;
  const left = Math.max(gap, Math.min(event.clientX, window.innerWidth - menuRect.width - gap));
  const fitsBelow = event.clientY + menuRect.height + gap <= window.innerHeight;
  const top = fitsBelow
    ? event.clientY
    : Math.max(gap, event.clientY - menuRect.height);
  popover.style.left = left + "px";
  popover.style.right = "auto";
  popover.style.top = top + "px";
  popover.style.bottom = "auto";
}

function buildSessionRow(item, statusMap, isSearchMode) {
  const li = element("li");
  const row = element("div", "history-row");
  const button = element("button", "session-button");
  button.type = "button";
  button.dataset.sessionId = item.id;
  const formattedDate = dateFormat.format(new Date(item.updated_at));
  button.title = `${item.title}\n${formattedDate} · 右键查看操作`;
  if (item.id === sessionId) button.setAttribute("aria-current", "true");
  button.append(element("span", "session-title", item.title));
  const statusInfo = statusMap[item.run_status];
  if (statusInfo || isSearchMode) {
    const tail = element("span", "session-tail");
    if (statusInfo) tail.append(element("span", `session-status-badge ${statusInfo[1]}`, statusInfo[0]));
    if (isSearchMode) {
      const shortDate = formattedDate.split(" ")[0];
      const dateEl = element("time", "session-time", shortDate);
      dateEl.dateTime = item.updated_at;
      tail.append(dateEl);
    }
    button.append(tail);
  }
  button.onclick = () => requestSession({ type: "open_session", id: item.id });
  const actions = element("div", "history-actions");
  actions.setAttribute("popover", "auto");
  button.addEventListener("contextmenu", event => {
    event.preventDefault();
    dismissHistoryMenu();
    positionPopoverAtPointer(actions, event);
  });
  for (const [action, label] of [["fork_session", "创建分支"], ["rename_session", "重命名"], ["export_session", "导出 Markdown"], ["delete_session", "删除"]]) {
    const actionButton = element("button", "button quiet", label);
    actionButton.type = "button";
    actionButton.classList.toggle("history-delete", action === "delete_session");
    actionButton.toggleAttribute("data-session-busy", action !== "export_session" && action !== "fork_session" && ["running", "approval", "external"].includes(item.run_status));
    actionButton.onclick = () => {
      actions.hidePopover();
      if (action === "export_session") {
        send({ type: "export_session", id: item.id });
        return;
      }
      if (action === "fork_session") {
        requestSession({ type: "fork_session", id: item.id });
        return;
      }
      showHistoryAction(action, item);
    };
    actions.append(actionButton);
  }
  row.append(button);
  li.append(row, actions);
  return { li, button };
}

function renderSessions(list, fromSearch = false) {
  if (!fromSearch) sessions = list;
  const focusedId = document.activeElement?.dataset.sessionId;
  sessionList.replaceChildren();
  const emptyEl = byId("historyEmpty");
  const isSearchMode = fromSearch && Boolean(sessionSearchInput.value.trim());
  emptyEl.textContent = isSearchMode ? "没有匹配的会话" : "暂无已保存会话";
  emptyEl.hidden = Boolean(list.length);

  const statusMap = {
    running: ["运行中", "is-running"],
    approval: ["待审批", "is-approval"],
    paused: ["已暂停", "is-paused"],
    external: ["其他窗口", "is-paused"],
  };

  const boundMap = new Map();
  const unboundItems = [];
  for (const item of list) {
    const key = item.workspace_key || "";
    if (!key) {
      unboundItems.push(item);
      continue;
    }
    let group = boundMap.get(key);
    if (!group) {
      group = {
        key,
        workspace: item.workspace || "",
        name: item.workspace_name || item.workspace || "未命名项目",
        alias: item.workspace_alias || "",
        defaultName: item.workspace_default_name || "",
        isUnbound: false,
        items: [],
      };
      boundMap.set(key, group);
    }
    group.items.push(item);
  }

  const folders = [...boundMap.values()];
  if (unboundItems.length) {
    folders.push({
      key: "__unbound__",
      workspace: "",
      name: "未绑定项目",
      alias: "",
      defaultName: "",
      isUnbound: true,
      items: unboundItems,
    });
  }

  const currentWsKey = modelState?.workspace_key || "";
  const sessionSwitched = sessionId && sessionId !== lastAutoExpandedSessionId;
  if (sessionSwitched) lastAutoExpandedSessionId = sessionId;

  const chevronSvg = '<svg class="project-folder-chevron" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>';
  const folderSvg = '<svg class="project-folder-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 6.5h6l2 2h9v9.5a1.5 1.5 0 0 1-1.5 1.5H5a1.5 1.5 0 0 1-1.5-1.5Z"/></svg>';
  const unboundSvg = '<svg class="project-folder-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.7 7.1L4 20l1.1-4.8A8 8 0 1 1 21 12Z"/></svg>';
  const plusSvg = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>';

  folders.forEach((folder, folderIdx) => {
    const containsActive = Boolean(sessionId && folder.items.some(it => it.id === sessionId));
    const matchesCurrentWorkspace = Boolean(!folder.isUnbound && currentWsKey && folder.key === currentWsKey);
    const hasApproval = folder.items.some(it => it.run_status === "approval");
    const hasRunning = folder.items.some(it => it.run_status === "running");

    if (sessionSwitched && containsActive && folderOpenState[folder.key] === false) {
      folderOpenState[folder.key] = true;
      saveFolderOpenState();
    }

    let isOpen;
    if (isSearchMode) {
      isOpen = true;
    } else if (typeof folderOpenState[folder.key] === "boolean") {
      isOpen = folderOpenState[folder.key];
    } else {
      isOpen = containsActive || matchesCurrentWorkspace || folders.length === 1 || folderIdx === 0;
    }

    const folderLi = element("li", "project-folder");
    folderLi.classList.toggle("is-open", isOpen);
    folderLi.classList.toggle("has-active", containsActive || matchesCurrentWorkspace);

    const head = element("div", "project-folder-head");
    const toggle = element("button", "project-folder-toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", String(isOpen));
    toggle.title = folder.isUnbound
      ? "未绑定工作目录的会话"
      : `${folder.name}\n${folder.workspace}\n右键可重命名或打开目录`;
    toggle.innerHTML = chevronSvg + (folder.isUnbound ? unboundSvg : folderSvg);
    toggle.append(element("span", "project-folder-name", folder.name));

    const dot = element("span", "project-folder-dot");
    dot.classList.toggle("is-approval", hasApproval);
    dot.hidden = isOpen || (!hasRunning && !hasApproval);
    dot.title = hasApproval ? "有会话等待审批" : "有会话运行中";
    toggle.append(dot, element("span", "project-folder-count", String(folder.items.length)));

    const subList = element("ul", "project-folder-list");
    subList.hidden = !isOpen;

    toggle.onclick = () => {
      const nextOpen = !folderLi.classList.contains("is-open");
      folderLi.classList.toggle("is-open", nextOpen);
      toggle.setAttribute("aria-expanded", String(nextOpen));
      subList.hidden = !nextOpen;
      dot.hidden = nextOpen || (!hasRunning && !hasApproval);
      if (!isSearchMode) {
        folderOpenState[folder.key] = nextOpen;
        saveFolderOpenState();
      }
    };

    head.append(toggle);

    if (!folder.isUnbound) {
      const addBtn = element("button", "project-folder-add");
      addBtn.type = "button";
      addBtn.innerHTML = plusSvg;
      addBtn.setAttribute("aria-label", `在 ${folder.name} 下新建会话`);
      addBtn.title = "在此项目下新建会话";
      addBtn.onclick = event => {
        event.stopPropagation();
        requestSession({ type: "new_session", workspace: folder.workspace });
      };
      head.append(addBtn);

      const folderMenu = element("div", "history-actions");
      folderMenu.setAttribute("popover", "auto");
      head.addEventListener("contextmenu", event => {
        event.preventDefault();
        dismissHistoryMenu();
        positionPopoverAtPointer(folderMenu, event);
      });
      const menuSpecs = [
        ["new", "在此项目新建会话"],
        ["rename", "重命名项目"],
        ["open", "打开所在目录"],
      ];
      for (const [act, label] of menuSpecs) {
        const menuBtn = element("button", "button quiet", label);
        menuBtn.type = "button";
        menuBtn.onclick = () => {
          folderMenu.hidePopover();
          if (act === "new") {
            requestSession({ type: "new_session", workspace: folder.workspace });
          } else if (act === "rename") {
            showWorkspaceRenameAction(folder);
          } else if (act === "open") {
            requestSession({ type: "open_workspace_folder", workspace: folder.workspace });
          }
        };
        folderMenu.append(menuBtn);
      }
      folderLi.append(head, folderMenu, subList);
    } else {
      folderLi.append(head, subList);
    }

    for (const item of folder.items) {
      const { li, button } = buildSessionRow(item, statusMap, isSearchMode);
      subList.append(li);
      if (focusedId === item.id) button.focus();
    }

    sessionList.append(folderLi);
  });

  byId("chatTitle").textContent = sessions.find(item => item.id === sessionId)?.title ?? "新会话";
  updateControls();
}

function dismissHistoryMenu() {
  sessionList.querySelector(".history-actions:popover-open")?.hidePopover();
}
sessionList.addEventListener("scroll", dismissHistoryMenu, { passive: true });
window.addEventListener("resize", dismissHistoryMenu);

function updateScrollButton() {
  const scrollable = chat.scrollHeight - chat.clientHeight > 140;
  scrollBottomBtn.hidden = !scrollable || following;
}

function scrollLatest() {
  following = true;
  chat.scrollTop = chat.scrollHeight;
  updateScrollButton();
}

function selectionIn(container) {
  const selection = document.getSelection();
  return selection && !selection.isCollapsed && container.contains(selection.anchorNode);
}

function followLatest() {
  if (replaying || !following || scrollFrame) return;
  scrollFrame = requestAnimationFrame(() => {
    scrollFrame = 0;
    if (following && !selectionIn(chat)) scrollLatest();
  });
}

let resizingPane = false;
function captureChatScrollAnchor() {
  const maxScroll = Math.max(0, chat.scrollHeight - chat.clientHeight);
  const atBottom = following || (chat.scrollHeight - chat.scrollTop - chat.clientHeight <= 48);
  if (atBottom) return { atBottom: true, el: null, offsetInEl: 0, ratio: 1 };
  const chatRect = chat.getBoundingClientRect();
  let anchorEl = null;
  let offsetInEl = 0;
  for (const child of stream.children) {
    if (child.hidden) continue;
    const rect = child.getBoundingClientRect();
    if (rect.height <= 0) continue;
    if (rect.bottom > chatRect.top + 8) {
      anchorEl = child;
      offsetInEl = (chatRect.top - rect.top) / Math.max(1, rect.height);
      break;
    }
  }
  return {
    atBottom: false,
    el: anchorEl,
    offsetInEl,
    ratio: maxScroll > 0 ? (chat.scrollTop / maxScroll) : 0,
  };
}
function restoreChatScrollAnchor(anchor) {
  if (!anchor) return;
  if (anchor.atBottom) {
    chat.scrollTop = chat.scrollHeight;
    following = true;
    updateScrollButton();
    return;
  }
  if (anchor.el && anchor.el.isConnected) {
    const chatRect = chat.getBoundingClientRect();
    const elRect = anchor.el.getBoundingClientRect();
    const targetTop = chat.scrollTop + (elRect.top - chatRect.top) + anchor.offsetInEl * elRect.height;
    chat.scrollTop = Math.max(0, Math.min(chat.scrollHeight - chat.clientHeight, targetTop));
  } else {
    const maxScroll = Math.max(0, chat.scrollHeight - chat.clientHeight);
    chat.scrollTop = Math.round(anchor.ratio * maxScroll);
  }
  updateScrollButton();
}

let jumpFrame = 0;
function cancelJumpToBottom() {
  if (jumpFrame) {
    cancelAnimationFrame(jumpFrame);
    jumpFrame = 0;
  }
}
function jumpToBottomNow() {
  cancelJumpToBottom();
  following = true;
  scrollBottomBtn.hidden = true;
  let stableCount = 0;
  let prevHeight = -1;
  let remaining = 12;
  const step = () => {
    jumpFrame = 0;
    if (!following) return;
    const last = stream.lastElementChild;
    if (last && typeof last.scrollIntoView === "function") {
      last.scrollIntoView({ block: "end", behavior: "instant" });
    }
    chat.scrollTop = chat.scrollHeight;
    const dist = chat.scrollHeight - chat.scrollTop - chat.clientHeight;
    if (dist <= 4 && chat.scrollHeight === prevHeight) {
      stableCount += 1;
    } else {
      stableCount = 0;
    }
    prevHeight = chat.scrollHeight;
    remaining -= 1;
    if (stableCount < 2 && remaining > 0) {
      jumpFrame = requestAnimationFrame(step);
    } else {
      updateScrollButton();
    }
  };
  step();
}
chat.addEventListener("wheel", cancelJumpToBottom, { passive: true });
chat.addEventListener("pointerdown", cancelJumpToBottom, { passive: true });
chat.addEventListener("scroll", () => {
  if (resizingPane || jumpFrame) return;
  following = chat.scrollHeight - chat.scrollTop - chat.clientHeight < 60;
  updateScrollButton();
}, { passive: true });
scrollBottomBtn.onclick = () => jumpToBottomNow();

async function copyText(text, button) {
  if (!text) return;
  const isIcon = button.dataset.iconOnly === "1";
  const label = button.dataset.copyLabel || button.textContent;
  button.dataset.copyLabel = label;
  let copied = false;
  try {
    if (!navigator.clipboard?.writeText) throw new Error("Clipboard API unavailable");
    await navigator.clipboard.writeText(text);
    copied = true;
  } catch {
    const focus = document.activeElement;
    const selection = document.getSelection();
    const ranges = selection ? Array.from({ length: selection.rangeCount }, (_, i) => selection.getRangeAt(i).cloneRange()) : [];
    const field = element("textarea");
    field.value = text;
    field.readOnly = true;
    field.style.cssText = "position:fixed;left:-9999px;top:0";
    (settings.open ? settings : document.body).append(field);
    field.select();
    try { copied = document.execCommand("copy"); } catch { /* Clipboard unavailable. */ }
    field.remove();
    focus?.focus({ preventScroll: true });
    if (selection) {
      selection.removeAllRanges();
      for (const range of ranges) selection.addRange(range);
    }
  }
  if (isIcon) {
    button.innerHTML = copied ? SVG_CHECK : SVG_COPY;
    button.classList.toggle("is-copied", copied);
    button.title = copied ? "已复制" : "请选中文本复制";
  } else {
    button.textContent = copied ? "已复制" : "请选中文本复制";
  }
  clearTimeout(button.copyTimer);
  button.copyTimer = setTimeout(() => {
    if (isIcon) {
      button.innerHTML = SVG_COPY;
      button.classList.remove("is-copied");
      button.title = label;
    } else {
      button.textContent = label;
    }
  }, 1600);
}

const SVG_COPY = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
const SVG_CHECK = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>';
const SVG_BRANCH = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><path d="M6 8.5v7M18 8.5c0 4.5-3.5 5-12 5"/></svg>';
const SVG_RECALL = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 14 4 9l5-5"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/></svg>';

function copyButton(label, getText, { iconOnly = false } = {}) {
  const button = element("button", iconOnly ? "button quiet copy-button icon-action-btn" : "button quiet copy-button", iconOnly ? "" : label);
  button.type = "button";
  if (iconOnly) {
    button.innerHTML = SVG_COPY;
    button.setAttribute("aria-label", label);
    button.title = label;
    button.dataset.iconOnly = "1";
    button.dataset.copyLabel = label;
  }
  button.onclick = () => copyText(getText(), button);
  return button;
}

function entry(role, name, getText) {
  setEmptyState(false);
  const article = element("article", "entry " + role);
  if (name) {
    const header = element("div", "entry-head");
    header.append(element("span", "", name));
    article.append(header);
  }
  const foot = element("div", "entry-foot");
  const footActions = element("div", "entry-foot-actions");
  const copy = copyButton("复制", getText, { iconOnly: true });
  copy.hidden = role === "assistant";
  footActions.append(copy);
  foot.append(footActions);
  if (role === "assistant") foot.hidden = true;
  article.append(foot);
  stream.append(article);
  return article;
}

function appendToEntry(article, node) {
  const foot = article.querySelector(":scope > .entry-foot");
  if (foot) article.insertBefore(node, foot);
  else article.append(node);
}

function makeExpandArrowIcon() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", "12");
  svg.setAttribute("height", "12");
  svg.setAttribute("viewBox", "0 0 12 12");
  svg.setAttribute("fill", "none");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", "M2.75 4.5L6 7.75L9.25 4.5");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", "1.4");
  path.setAttribute("stroke-linecap", "round");
  path.setAttribute("stroke-linejoin", "round");
  svg.append(path);
  return svg;
}

function attachUserBubbleCollapse(bubble, content, text) {
  if (bubble.dataset.collapsible === "1") return;
  bubble.dataset.collapsible = "1";
  const lineCount = text.split(/\r?\n/).length;
  const expandLabel = lineCount > 1 ? `展开全部（${lineCount} 行）` : "展开全部";
  bubble.classList.add("is-collapsed");
  const btn = element("button", "user-expand-btn");
  btn.type = "button";
  const label = element("span", "", expandLabel);
  btn.append(makeExpandArrowIcon(), label);
  btn.setAttribute("aria-expanded", "false");
  btn.onclick = () => {
    const collapsed = bubble.classList.toggle("is-collapsed");
    label.textContent = collapsed ? expandLabel : "收起";
    btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
  };
  bubble.append(btn);
}

function formatMessageTime(ts) {
  if (!ts) return null;
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return null;
  const pad = n => String(n).padStart(2, "0");
  const now = new Date();
  const sameDay = d.getFullYear() === now.getFullYear()
    && d.getMonth() === now.getMonth()
    && d.getDate() === now.getDate();
  const hms = `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  const md = `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  return {
    label: sameDay ? hms : `${md} ${pad(d.getHours())}:${pad(d.getMinutes())}`,
    full: `${d.getFullYear()}-${md} ${hms}`,
  };
}

function makeTimeEl(ts) {
  const info = formatMessageTime(ts);
  if (!info) return null;
  const el = element("time", "entry-time", info.label);
  el.dateTime = ts;
  el.title = info.full;
  return el;
}

function setEntryTime(article, ts) {
  if (!article || !ts) return;
  const head = article.querySelector(":scope > .entry-head");
  if (!head) return;
  const existing = head.querySelector(":scope > .entry-time");
  const info = formatMessageTime(ts);
  if (!info) return;
  if (existing) {
    existing.textContent = info.label;
    existing.dateTime = ts;
    existing.title = info.full;
    return;
  }
  const el = element("time", "entry-time", info.label);
  el.dateTime = ts;
  el.title = info.full;
  head.append(el);
}

function userMessage(text, skills = [], attachments = [], ts = "", steered = false, userIndex = null) {
  const message = entry("user", "", () => text);
  const foot = message.querySelector(":scope > .entry-foot");
  const actions = foot?.querySelector(".entry-foot-actions");
  if (!text && !ts && !steered && userIndex === null) {
    if (foot) foot.hidden = true;
  } else if (foot) {
    if (!text && actions) {
      const copyBtn = actions.querySelector(".copy-button");
      if (copyBtn) copyBtn.hidden = true;
    }
    if (userIndex !== null && actions) {
      const recallBtn = element("button", "button quiet copy-button icon-action-btn recall-msg-btn");
      recallBtn.type = "button";
      recallBtn.innerHTML = SVG_RECALL;
      recallBtn.dataset.userIndex = String(userIndex);
      recallBtn.setAttribute("aria-label", "撤回消息");
      recallBtn.title = "撤回此消息及之后的回复，并将原内容放回输入框";
      recallBtn.disabled = !ready || running || Boolean(pending);
      recallBtn.onclick = () => openRecallDialog(userIndex);
      actions.append(recallBtn);
    }
    if (steered) foot.append(element("span", "entry-steered-badge", "纠偏"));
    const timeEl = makeTimeEl(ts);
    if (timeEl) foot.append(timeEl);
  }
  if (skills.length) {
    const chips = element("div", "skill-chips");
    chips.setAttribute("aria-label", "此消息使用的技能");
    for (const name of skills) chips.append(element("span", "skill-chip", name));
    appendToEntry(message, chips);
  }
  if (text) {
    const bubble = element("div", "user-bubble");
    const content = element("div", "content", text);
    bubble.append(content);
    const lines = text.split(/\r?\n/).length;
    const isLongByText = lines > 7 || text.length > 360;
    if (isLongByText) attachUserBubbleCollapse(bubble, content, text);
    appendToEntry(message, bubble);
    if (!isLongByText) {
      requestAnimationFrame(() => {
        if (content.isConnected && content.clientWidth >= 180 && content.scrollHeight > 210) {
          attachUserBubbleCollapse(bubble, content, text);
        }
      });
    }
  }
  if (attachments.length) {
    const images = [];
    const files = [];
    for (const attachment of attachments) {
      if (typeof attachment.data === "string" && imageTypes.has(attachment.media_type)) {
        images.push({
          url: "data:" + attachment.media_type + ";base64," + attachment.data,
          name: attachment.name,
          caption: attachment.name,
        });
      } else {
        files.push(attachment);
      }
    }
    if (images.length) {
      const grid = element("div", "user-media-grid");
      images.forEach((item, idx) => {
        const card = element("button", "media-thumb-card");
        card.type = "button";
        card.title = item.name + " · 点击查看大图";
        const image = element("img", "media-thumb-img");
        image.loading = "lazy";
        image.alt = item.name;
        image.src = item.url;
        const badge = element("span", "media-zoom-badge");
        badge.innerHTML = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3M11 8v6M8 11h6"/></svg>`;
        const label = element("span", "media-thumb-label", item.name);
        card.append(image, badge, label);
        card.onclick = () => openImageLightbox(images, idx);
        grid.append(card);
      });
      appendToEntry(message, grid);
    }
    if (files.length) {
      const fileList = element("div", "attachment-file-list");
      for (const attachment of files) {
        if (typeof attachment.data !== "string") {
          fileList.append(element("span", "draft-file-chip", attachment.name));
          continue;
        }
        const details = element("details");
        details.append(element("summary", "", attachment.name));
        details.append(element("pre", "", attachment.data));
        fileList.append(details);
      }
      appendToEntry(message, fileList);
    }
  }
  followLatest();
}

function showHistoryAction(action, item) {
  const rename = action === "rename_session";
  const form = byId("historyActionForm");
  form.dataset.action = action;
  form.dataset.sessionId = item.id;
  form.dataset.workspace = "";
  byId("historyActionTitle").textContent = rename ? "重命名会话" : "删除会话";
  byId("historyTitleLabel").textContent = "会话名称";
  byId("historyTitleRow").hidden = !rename;
  const input = byId("historyTitleInput");
  input.disabled = !rename;
  input.required = rename;
  input.minLength = rename ? 1 : 0;
  input.maxLength = 120;
  input.placeholder = "";
  input.value = item.title;
  byId("historyActionHint").textContent = rename ? "" : "要删除「" + item.title + "」及其对话记录吗？";
  const confirmBtn = byId("confirmHistoryAction");
  confirmBtn.textContent = rename ? "保存" : "确认删除";
  confirmBtn.classList.toggle("primary", rename);
  confirmBtn.classList.toggle("skill-remove-button", !rename);
  showLocalDialog(historyDialog);
  if (rename) input.select();
  else byId("cancelHistoryAction").focus();
}

function showWorkspaceRenameAction(folder) {
  const form = byId("historyActionForm");
  form.dataset.action = "rename_workspace";
  form.dataset.sessionId = "";
  form.dataset.workspace = folder.workspace;
  byId("historyActionTitle").textContent = "重命名项目";
  byId("historyTitleLabel").textContent = "项目显示名称";
  byId("historyTitleRow").hidden = false;
  const input = byId("historyTitleInput");
  input.disabled = false;
  input.required = false;
  input.minLength = 0;
  input.maxLength = 80;
  input.placeholder = folder.defaultName ? `留空恢复默认：${folder.defaultName}` : "留空恢复默认名称";
  input.value = folder.alias || "";
  byId("historyActionHint").textContent = `${folder.workspace}（仅改侧栏和顶部显示名，不动磁盘目录）`;
  const confirmBtn = byId("confirmHistoryAction");
  confirmBtn.textContent = "保存";
  confirmBtn.classList.add("primary");
  confirmBtn.classList.remove("skill-remove-button");
  showLocalDialog(historyDialog);
  input.select();
}

byId("cancelHistoryAction").onclick = () => historyDialog.close();
byId("historyActionForm").onsubmit = event => {
  event.preventDefault();
  const form = event.currentTarget;
  if (form.dataset.action === "rename_workspace") {
    requestSession({
      type: "rename_workspace",
      workspace: form.dataset.workspace,
      alias: byId("historyTitleInput").value.trim(),
    });
    return;
  }
  requestSession({type: form.dataset.action, id: form.dataset.sessionId, title: byId("historyTitleInput").value});
};

function assistantEntry(ts = "") {
  if (!assistant) {
    const parts = [];
    const article = entry("assistant", "GameDevHarness", () => {
      flushText();
      return parts.map(part => part.text).join("\n\n");
    });
    const effectiveTs = ts || (replaying ? "" : new Date().toISOString());
    if (effectiveTs) setEntryTime(article, effectiveTs);
    assistant = { article, parts, ts: effectiveTs };
  } else if (ts && !assistant.ts) {
    assistant.ts = ts;
    setEntryTime(assistant.article, ts);
  }
  return assistant;
}

function makeChevronIcon() {
  const chevron = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  chevron.setAttribute("class", "tool-chevron");
  chevron.setAttribute("width", "13");
  chevron.setAttribute("height", "13");
  chevron.setAttribute("viewBox", "0 0 24 24");
  chevron.setAttribute("fill", "none");
  chevron.setAttribute("stroke", "currentColor");
  chevron.setAttribute("stroke-width", "2");
  chevron.setAttribute("stroke-linecap", "round");
  chevron.setAttribute("stroke-linejoin", "round");
  chevron.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "m9 6 6 6-6 6");
  chevron.append(path);
  return chevron;
}

function clearLiveActivity() {
  if (!liveActivity) return;
  clearInterval(liveActivity.timerId);
  liveActivity.el.remove();
  liveActivity = null;
}

function setLiveActivity(phase, label, { resetTimer = false } = {}) {
  if (replaying) return;
  const article = assistantEntry(data.ts || "").article;
  if (!liveActivity || liveActivity.el.parentElement !== article) {
    clearLiveActivity();
    const el = element("div", "live-activity");
    const dot = element("span", "live-dot");
    dot.setAttribute("aria-hidden", "true");
    const labelEl = element("span", "live-label", label);
    const timerEl = element("span", "live-timer", "0.0 s");
    el.append(dot, labelEl, timerEl);
    appendToEntry(article, el);
    const startedAt = performance.now();
    const timerId = setInterval(() => {
      if (!liveActivity) return;
      const secs = (performance.now() - liveActivity.startedAt) / 1000;
      liveActivity.timerEl.textContent = secs >= 60
        ? `${Math.floor(secs / 60)}m ${(secs % 60).toFixed(0)}s`
        : `${secs.toFixed(1)} s`;
    }, 100);
    liveActivity = { el, labelEl, timerEl, startedAt, phase, timerId };
  } else {
    liveActivity.phase = phase;
    liveActivity.labelEl.textContent = label;
    if (resetTimer) {
      liveActivity.startedAt = performance.now();
      liveActivity.timerEl.textContent = "0.0 s";
    }
    appendToEntry(article, liveActivity.el);
  }
  liveActivity.el.classList.toggle("is-retry", phase === "retry");
  liveActivity.el.classList.toggle("is-waiting", phase === "waiting");
  followLatest();
}

function appendInlineMarkdown(parent, text) {
  const tokenRe = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/g;
  let last = 0;
  for (const match of text.matchAll(tokenRe)) {
    if (match.index > last) parent.append(document.createTextNode(text.slice(last, match.index)));
    const raw = match[0];
    if (raw.startsWith("**") && raw.endsWith("**")) {
      parent.append(element("strong", "", raw.slice(2, -2)));
    } else if (raw.startsWith("`") && raw.endsWith("`")) {
      parent.append(element("code", "", raw.slice(1, -1)));
    }
    last = match.index + raw.length;
  }
  if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
}

function renderThinkingBody(container, text) {
  container.replaceChildren();
  const blocks = text.replace(/\r\n/g, "\n").split(/\n{2,}/);
  for (const block of blocks) {
    const clean = block.trim();
    if (!clean) continue;
    const p = element("p");
    appendInlineMarkdown(p, clean);
    container.append(p);
  }
}

function extractThinkingHeading(text) {
  const matches = [...text.matchAll(/\*\*([^*\n]{2,80})\*\*/g)];
  return matches.length ? matches.at(-1)[1].trim() : "";
}

function collapseThinking(done = true) {
  if (!activeThinking) return;
  if (done) {
    const heading = extractThinkingHeading(activeThinking.text);
    activeThinking.summaryLabel.textContent = heading ? `思考过程 · ${heading}` : "思考过程";
    activeThinking.card.open = false;
  }
  activeThinking = null;
}

function appendThinking(chunk) {
  if (replaying || !chunk) return;
  const article = assistantEntry(data.ts || "").article;
  if (!activeThinking || activeThinking.card.parentElement !== article) {
    const card = element("details", "thinking-card");
    card.open = true;
    const summary = element("summary");
    const summaryLabel = element("span", "", "思考过程 · 实时");
    summary.append(makeChevronIcon(), summaryLabel);
    const body = element("div", "thinking-body");
    card.append(summary, body);
    if (liveActivity && liveActivity.el.parentElement === article) article.insertBefore(card, liveActivity.el);
    else appendToEntry(article, card);
    activeThinking = { card, summaryLabel, body, text: "" };
  }
  activeThinking.text += chunk;
  renderThinkingBody(activeThinking.body, activeThinking.text);
  const heading = extractThinkingHeading(activeThinking.text);
  activeThinking.summaryLabel.textContent = heading ? `思考中 · ${heading}` : "思考过程 · 实时";
  activeThinking.body.scrollTop = activeThinking.body.scrollHeight;
  setLiveActivity("thinking", heading ? `正在思考 · ${heading}` : `正在推理思考 · 第 ${liveTurn} 轮`);
}

function flushText() {
  if (textFrame) cancelAnimationFrame(textFrame);
  textFrame = 0;
  if (!bufferedText) return;
  collapseThinking(true);
  activeToolGroup = null;
  if (!textPart) {
    const message = assistantEntry();
    const body = element("div", "content");
    const node = document.createTextNode("");
    body.append(node);
    if (liveActivity && liveActivity.el.parentElement === message.article) {
      message.article.insertBefore(body, liveActivity.el);
    } else {
      appendToEntry(message.article, body);
    }
    const foot = message.article.querySelector(":scope > .entry-foot");
    if (foot) foot.hidden = false;
    message.article.querySelector(".copy-button").hidden = false;
    textPart = { body, node, text: "" };
    message.parts.push(textPart);
  }
  if (!replaying) textPart.body.classList.add("is-streaming");
  textPart.node.appendData(bufferedText);
  textPart.text += bufferedText;
  bufferedText = "";
  if (!replaying) setLiveActivity("streaming", "正在生成回复");
  followLatest();
}

function renderMarkdown(html, complete = true) {
  flushText();
  if (!textPart || typeof html !== "string") return;
  const body = textPart.body;
  if (!complete && selectionIn(body)) return;
  // The server renders Markdown with raw HTML and images disabled.
  body.innerHTML = html;
  body.classList.add("markdown");
  body.classList.toggle("is-streaming", !complete && !replaying);
  for (const pre of body.querySelectorAll("pre")) {
    pre.classList.add("code-block");
    if (!complete) continue;
    const code = pre.querySelector("code");
    if (!code) continue;
    const language = [...code.classList].find(name => name.startsWith("language-"))?.slice(9);
    const frame = element("div", "code-frame");
    const toolbar = element("div", "code-toolbar");
    toolbar.append(element("span", "", language || "文本"), copyButton("复制代码", () => code.textContent));
    pre.before(frame);
    frame.append(toolbar, pre);
  }
  for (const link of body.querySelectorAll("a")) {
    const rawHref = (link.getAttribute("href") || "").trim();
    if (!rawHref || rawHref.startsWith("#")) continue;
    if (/^https?:\/\//i.test(rawHref)) {
      link.dataset.linkKind = "external";
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.title = rawHref;
    } else if (/^mailto:/i.test(rawHref)) {
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    } else if (!/^(javascript|data|vbscript):/i.test(rawHref)) {
      link.dataset.linkKind = "local";
      link.dataset.localHref = rawHref;
      link.removeAttribute("target");
      link.title = formatLocalLinkTooltip(rawHref);
    }
  }
  if (complete) textPart = null;
}

function formatLocalLinkTooltip(rawHref) {
  let clean = rawHref.trim();
  if (/^file:/i.test(clean)) {
    try { clean = decodeURIComponent(clean.replace(/^file:\/+/i, "")); } catch {}
    if (/^\/[A-Za-z]:/.test(clean)) clean = clean.slice(1);
  } else {
    try { clean = decodeURIComponent(clean); } catch {}
  }
  return clean + "（点击打开文件或目录）";
}

const linkActionMenu = byId("linkActionMenu");
const linkOpenFileBtn = byId("linkOpenFileBtn");
const linkRevealFileBtn = byId("linkRevealFileBtn");
const linkActionError = byId("linkActionError");
let activeLocalHref = "";

function openLinkActionMenu(anchorEl, href) {
  activeLocalHref = href;
  linkActionError.hidden = true;
  linkActionError.textContent = "";
  linkOpenFileBtn.disabled = false;
  linkRevealFileBtn.disabled = false;
  if (linkActionMenu.matches(":popover-open")) linkActionMenu.hidePopover();
  linkActionMenu.showPopover();
  const rect = anchorEl.getBoundingClientRect();
  const menuRect = linkActionMenu.getBoundingClientRect();
  const gap = 6;
  const maxLeft = Math.max(gap, window.innerWidth - menuRect.width - gap);
  const left = Math.max(gap, Math.min(rect.left, maxLeft));
  const fitsBelow = rect.bottom + gap + menuRect.height <= window.innerHeight - gap;
  const top = fitsBelow
    ? rect.bottom + gap
    : Math.max(gap, rect.top - menuRect.height - gap);
  linkActionMenu.style.left = left + "px";
  linkActionMenu.style.top = top + "px";
}

async function runChatLinkAction(action, href) {
  if (action !== "external") {
    linkOpenFileBtn.disabled = true;
    linkRevealFileBtn.disabled = true;
    linkActionError.hidden = true;
    linkActionError.textContent = "";
  }
  try {
    const res = await fetch("/api/chat/link", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action,
        href,
        workspace: modelState?.workspace || "",
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      if (action !== "external") {
        linkActionError.textContent = data.error || "无法打开该路径。";
        linkActionError.hidden = false;
      }
      return;
    }
    if (action !== "external" && linkActionMenu.matches(":popover-open")) {
      linkActionMenu.hidePopover();
    }
  } catch {
    if (action !== "external") {
      linkActionError.textContent = "无法连接本地服务，请稍后重试。";
      linkActionError.hidden = false;
    }
  } finally {
    if (action !== "external") {
      linkOpenFileBtn.disabled = false;
      linkRevealFileBtn.disabled = false;
    }
  }
}

linkOpenFileBtn.onclick = () => { if (activeLocalHref) runChatLinkAction("open", activeLocalHref); };
linkRevealFileBtn.onclick = () => { if (activeLocalHref) runChatLinkAction("reveal", activeLocalHref); };

stream.addEventListener("click", event => {
  const link = event.target.closest?.("a[data-link-kind]");
  if (!link) return;
  event.preventDefault();
  if (link.dataset.linkKind === "external") {
    runChatLinkAction("external", link.getAttribute("href") || "");
  } else if (link.dataset.linkKind === "local") {
    openLinkActionMenu(link, link.dataset.localHref || link.getAttribute("href") || "");
  }
});

function closePreviousAssistantBlock() {
  flushText();
  clearLiveActivity();
  collapseThinking(true);
  if (assistant?.article) {
    collapseAssistantTurnProcess(assistant.article);
  }
  activeToolGroup = null;
  if (textPart) textPart.body.classList.remove("is-streaming");
  for (const el of stream.querySelectorAll(".content.is-streaming")) el.classList.remove("is-streaming");
  assistant = null;
  textPart = null;
  toolCards.clear();
}

function finishTurn() {
  flushText();
  clearLiveActivity();
  collapseThinking(true);
  activeToolGroup = null;
  liveTurn = 1;
  if (textPart) textPart.body.classList.remove("is-streaming");
  for (const el of stream.querySelectorAll(".content.is-streaming")) el.classList.remove("is-streaming");
  assistant = null;
  textPart = null;
  toolCards.clear();
  running = false;
  stopping = false;
  for (const box of stream.querySelectorAll(".approval-box")) box.remove();
  if (!replaying) updateControls();
}

function openRecallDialog(userIndex) {
  if (!ready || running || pending) return;
  pendingRecallUserIndex = userIndex;
  const dialog = byId("recallMessageDialog");
  const isLatest = userIndex === renderedUserMessageCount - 1;
  byId("recallMessageHint").textContent = isLatest
    ? "将撤回此条消息及其 AI 回复，并把原内容放回输入框。已写入本地文件或 Unity/Blender 场景的改动不会自动回滚。"
    : "将撤回此条消息及之后的所有对话轮次，并把该消息内容放回输入框。已写入本地文件或 Unity/Blender 场景的改动不会自动回滚。";
  dialog.showModal();
}

byId("recallMessageForm").onsubmit = event => {
  event.preventDefault();
  const idx = pendingRecallUserIndex;
  pendingRecallUserIndex = null;
  byId("recallMessageDialog").close();
  if (typeof idx === "number") {
    requestSession({ type: "recall_message", user_index: idx });
  }
};

function showTranscript(transcript) {
  closeChatFind(false);
  finishTurn();
  conversationUsage = { total: 0, input: 0, output: 0, cached: 0, cacheInput: 0, calls: 0, reportedCalls: 0, legacyTotal: false, runs: [] };
  completedRunCount = 0;
  renderedUserMessageCount = 0;
  cacheReviewData = null;
  stream.replaceChildren(emptyState);
  setEmptyState(true);
  promptInput.value = "";
  resizeComposer();
  lastTask = null;
  replaying = true;
  for (const event of transcript) handle(event);
  replaying = false;
  // Hide recall buttons on messages before the latest context compaction
  const cards = [...stream.querySelectorAll(".compact-card")];
  if (cards.length) {
    const lastCompact = cards[cards.length - 1];
    for (const btn of stream.querySelectorAll(".recall-msg-btn")) {
      if (btn.compareDocumentPosition(lastCompact) & Node.DOCUMENT_POSITION_FOLLOWING) {
        btn.remove();
      }
    }
  }
  renderChatDetails();
  refreshCacheReview();
  scrollLatest();
}

function addConversationUsage(data) {
  const usage = data.usage;
  conversationUsage.calls += data.turns;
  conversationUsage.total += data.total_tokens;
  if (usage) {
    conversationUsage.input += usage.input_tokens;
    conversationUsage.output += usage.output_tokens;
    conversationUsage.reportedCalls += usage.reported_calls;
    const runCached = usage.cached_input_tokens ?? 0;
    const runCacheInput = usage.cache_reported_input_tokens || 0;
    conversationUsage.cached += runCached;
    conversationUsage.cacheInput += runCacheInput;
    conversationUsage.runs.push({
      index: conversationUsage.runs.length + 1,
      run: conversationUsage.runs.length,
      run_title: `第 ${conversationUsage.runs.length + 1} 轮任务`,
      turn: data.turns || 0,
      input_tokens: runCacheInput || usage.input_tokens || 0,
      output_tokens: usage.output_tokens || 0,
      cached_tokens: runCacheInput > 0 ? Math.min(runCached, runCacheInput) : null,
      uncached_tokens: runCacheInput > 0 ? Math.max(0, runCacheInput - runCached) : null,
      hit_rate: runCacheInput > 0 ? Math.min(1, runCached / runCacheInput) : null,
      ttft_ms: data.ttft_ms ?? null,
      output_tps: data.output_tps ?? null,
    });
  } else if (data.total_tokens > 0) {
    conversationUsage.legacyTotal = true;
  }
}

function formatRate(rate) {
  return rate == null ? "—" : (rate * 100).toFixed(1) + "%";
}

function cacheRateTone(rate) {
  if (rate == null) return "none";
  if (rate >= 0.7) return "high";
  if (rate >= 0.35) return "mid";
  return "low";
}

function formatTtft(ms) {
  if (ms == null || !Number.isFinite(Number(ms))) return "—";
  const value = Number(ms);
  if (value < 1000) return `${Math.round(value)} ms`;
  return `${(value / 1000).toFixed(2)} s`;
}

function formatTps(tps) {
  if (tps == null || !Number.isFinite(Number(tps)) || Number(tps) <= 0) return "—";
  return `${Number(tps).toFixed(1)} tok/s`;
}

function renderSpeedBoard() {
  const fromTrace = Boolean(cacheReviewData?.calls?.length);
  const summary = fromTrace ? cacheReviewData.summary : null;
  const runs = conversationUsage.runs || [];
  const runTtfts = runs.map(r => r.ttft_ms).filter(v => v != null && Number.isFinite(Number(v)));
  const runTps = runs.map(r => r.output_tps).filter(v => v != null && Number(v) > 0);

  const latestTtft = summary ? summary.latest_ttft_ms : (runTtfts.at(-1) ?? null);
  const avgTtft = summary
    ? summary.avg_ttft_ms
    : (runTtfts.length ? Math.round(runTtfts.reduce((a, b) => a + b, 0) / runTtfts.length) : null);
  const latestTps = summary ? summary.latest_tps : (runTps.at(-1) ?? null);
  const avgTps = summary
    ? summary.avg_tps
    : (runTps.length ? Number((runTps.reduce((a, b) => a + b, 0) / runTps.length).toFixed(1)) : null);

  byId("speedLatestTtft").textContent = formatTtft(latestTtft);
  byId("speedAvgTtft").textContent = `均值 ${formatTtft(avgTtft)}`;
  byId("speedLatestTps").textContent = formatTps(latestTps);
  byId("speedAvgTps").textContent = `均值 ${formatTps(avgTps)}`;

  const metaEl = byId("speedSampleMeta");
  if (latestTtft != null || latestTps != null) {
    const count = fromTrace ? (summary?.total_calls ?? cacheReviewData.calls.length) : runs.length;
    metaEl.textContent = `已采速 ${count} 次`;
  } else if (conversationUsage.calls > 0) {
    metaEl.textContent = "新调用起统计";
  } else {
    metaEl.textContent = "暂无数据";
  }
}

function formatShortTokens(n) {
  const num = Number(n || 0);
  if (num >= 1000000) return (num / 1000000).toFixed(num >= 10000000 ? 1 : 2).replace(/\.0+$/, "") + "M";
  if (num >= 1000) return (num / 1000).toFixed(num >= 100000 ? 0 : 1).replace(/\.0+$/, "") + "k";
  return String(Math.round(num));
}

function renderCacheBoard() {
  renderSpeedBoard();
  const format = value => value.toLocaleString("zh-CN");
  const fromTrace = Boolean(cacheReviewData?.calls?.length);
  const points = fromTrace ? cacheReviewData.calls : (conversationUsage.runs || []);
  const summary = fromTrace ? cacheReviewData.summary : null;

  const cached = summary?.cache_input_tokens ? summary.cached_tokens : conversationUsage.cached;
  const cacheInput = summary?.cache_input_tokens ? summary.cache_input_tokens : conversationUsage.cacheInput;
  const uncached = Math.max(0, cacheInput - cached);
  const overallRate = cacheInput > 0 ? Math.min(1, cached / cacheInput) : null;

  const reportedPoints = points.filter(item => item.hit_rate != null);
  const latestRate = summary ? summary.latest_hit_rate : (reportedPoints.at(-1)?.hit_rate ?? null);
  const bestRate = summary ? summary.best_hit_rate : (reportedPoints.length ? Math.max(...reportedPoints.map(p => p.hit_rate)) : null);
  const breaks = summary ? summary.cache_breaks : reportedPoints.reduce((count, item, idx) => (
    idx > 0 && (reportedPoints[idx - 1].hit_rate - item.hit_rate) >= 0.25 ? count + 1 : count
  ), 0);

  const badge = byId("cacheHealthBadge");
  if (overallRate == null) {
    badge.className = "badge";
    badge.textContent = conversationUsage.calls ? "未上报缓存" : "暂无数据";
  } else if (overallRate >= 0.7) {
    badge.className = "badge ok";
    badge.textContent = "高效命中";
  } else if (overallRate >= 0.35) {
    badge.className = "badge accent";
    badge.textContent = "中等命中";
  } else {
    badge.className = "badge warn";
    badge.textContent = "命中偏低";
  }

  byId("usageHitRate").textContent = formatRate(overallRate);
  byId("cacheLatestRate").textContent = formatRate(latestRate);
  byId("cacheBestRate").textContent = formatRate(bestRate);
  byId("cacheBreaksWrap").hidden = breaks <= 0;
  byId("cacheBreaks").textContent = String(breaks);

  const barWrap = byId("cacheBarWrap");
  barWrap.hidden = cacheInput <= 0;
  if (cacheInput > 0) {
    const hitPct = Math.max(0, Math.min(100, (cached / cacheInput) * 100));
    byId("cacheBarHit").style.width = hitPct.toFixed(2) + "%";
    byId("cacheBarMiss").style.width = (100 - hitPct).toFixed(2) + "%";
    byId("cacheBar").setAttribute("aria-label", `缓存命中 ${hitPct.toFixed(1)}%，命中 ${format(cached)} tok，新输入 ${format(uncached)} tok`);
    byId("cacheBar").title = `命中 ${format(cached)} tok · 新输入 ${format(uncached)} tok`;
  }

  const trendWrap = byId("cacheTrendWrap");
  const chart = byId("cacheTrendChart");
  const detailEl = byId("cacheTrendDetail");
  const emptyEl = byId("cacheBoardEmpty");

  if (!points.length || !reportedPoints.length) {
    trendWrap.hidden = true;
    chart.replaceChildren();
    emptyEl.hidden = false;
    emptyEl.textContent = conversationUsage.calls
      ? "当前接口未返回缓存统计"
      : "完成首轮对话后展示缓存命中率与趋势";
    return;
  }

  emptyEl.hidden = true;
  trendWrap.hidden = false;
  const visible = points.slice(-24);
  const totalCount = fromTrace ? (summary?.total_calls ?? points.length) : points.length;
  byId("cacheTrendTitle").textContent = fromTrace ? "逐次调用趋势" : "按轮次趋势";
  byId("cacheTrendMeta").textContent = totalCount > visible.length
    ? `最近 ${visible.length} / 共 ${totalCount} 次`
    : `共 ${totalCount} ${fromTrace ? "次调用" : "轮任务"}`;

  chart.replaceChildren();
  const trendIdEl = byId("cacheTrendId");
  const trendMetricsEl = byId("cacheTrendMetrics");
  const describePointFull = item => {
    const label = fromTrace
      ? `#${item.index} · ${item.run_title || "任务"}（第 ${item.turn || 1} 轮）`
      : item.run_title;
    const speedBits = [];
    if (item.ttft_ms != null) speedBits.push(`首字 ${formatTtft(item.ttft_ms)}`);
    if (item.output_tps != null) speedBits.push(formatTps(item.output_tps));
    const speedSuffix = speedBits.length ? ` · ${speedBits.join(" · ")}` : "";
    if (item.hit_rate == null) {
      return `${label} · 未上报缓存（输入 ${format(item.input_tokens || 0)} tok）${speedSuffix}`;
    }
    return `${label} · 命中 ${formatRate(item.hit_rate)}（${format(item.cached_tokens)} / ${format(item.input_tokens)} tok）${speedSuffix}`;
  };

  let activeCol = null;
  const selectCol = (col, item) => {
    if (activeCol) activeCol.classList.remove("active");
    activeCol = col;
    col.classList.add("active");
    const full = describePointFull(item);
    detailEl.title = full;
    if (trendIdEl) {
      trendIdEl.textContent = fromTrace ? `#${item.index} 第${item.turn || 1}轮` : (item.run_title || "任务");
    }
    if (trendMetricsEl) {
      const m = [];
      if (item.hit_rate != null) m.push(formatRate(item.hit_rate));
      if (item.ttft_ms != null) m.push(formatTtft(item.ttft_ms).replace(" ", ""));
      if (item.output_tps != null) m.push(`${Number(item.output_tps).toFixed(1)} t/s`);
      trendMetricsEl.textContent = m.join(" · ");
    }
  };

  for (const item of visible) {
    const col = element("button", "cache-bar-col tone-" + cacheRateTone(item.hit_rate));
    col.type = "button";
    col.setAttribute("role", "listitem");
    const full = describePointFull(item);
    col.title = full;
    col.setAttribute("aria-label", full);
    const fill = element("span", "cache-bar-fill");
    const pct = item.hit_rate == null ? 10 : Math.max(4, Math.round(item.hit_rate * 100));
    fill.style.height = pct + "%";
    col.append(fill);
    col.addEventListener("mouseenter", () => selectCol(col, item));
    col.addEventListener("focus", () => selectCol(col, item));
    col.addEventListener("click", () => selectCol(col, item));
    chart.append(col);
  }
  const lastCol = chart.lastElementChild;
  if (lastCol) selectCol(lastCol, visible.at(-1));
}

function setCompactStatus(text, error = false) {
  const el = byId("compactContextStatus");
  if (!el) return;
  el.textContent = text;
  el.classList.toggle("error", error);
}

function renderContextBoard(status) {
  const info = status || modelState?.context_status;
  const valueEl = byId("contextMeterValue");
  const badgeEl = byId("contextUsageBadge");
  const barEl = byId("contextBar");
  const fillEl = byId("contextBarFill");
  if (!info || !valueEl) return;

  const used = Math.max(0, Number(info.used_tokens || 0));
  const budget = Math.max(1, Number(info.budget || 256000));
  const ratio = used / budget;
  const pct = Math.min(100, Math.round(ratio * 100));
  valueEl.textContent = `${formatCompactTokens(used)} / ${formatCompactTokens(budget)} (${pct}%)`;
  valueEl.title = info.custom_budget
    ? `已用 ${used.toLocaleString("zh-CN")} / 自定义上限 ${budget.toLocaleString("zh-CN")} tok`
    : `已用 ${used.toLocaleString("zh-CN")} / 默认上限 ${budget.toLocaleString("zh-CN")} tok`;
  barEl.setAttribute("aria-valuenow", String(pct));
  fillEl.style.width = pct + "%";
  fillEl.classList.toggle("warn", ratio >= 0.7 && ratio < 0.88);
  fillEl.classList.toggle("err", ratio >= 0.88);

  if (used === 0) {
    badgeEl.className = "badge";
    badgeEl.textContent = "空闲";
  } else if (ratio >= 0.88) {
    badgeEl.className = "badge err";
    badgeEl.textContent = "接近上限";
  } else if (ratio >= 0.7) {
    badgeEl.className = "badge warn";
    badgeEl.textContent = "建议压缩";
  } else {
    badgeEl.className = "badge ok";
    badgeEl.textContent = "充裕";
  }
}

function renderChatDetails() {
  const profile = modelState.profiles.find(item => item.id === modelState.profile_id);
  byId("detailsModel").textContent = modelState.model || "未配置模型";
  const providerEl = byId("detailsProvider");
  if (providerEl) {
    providerEl.textContent = profile ? profile.name : (modelState.provider || "");
    providerEl.hidden = !providerEl.textContent;
  }
  renderContextBoard(modelState?.context_status);
  const { total, input, output, cached, cacheInput, calls, reportedCalls, legacyTotal } = conversationUsage;
  const format = value => value.toLocaleString("zh-CN");
  const kpiTotal = byId("kpiTotalTokens");
  const kpiInOut = byId("kpiInOutSub");
  const kpiCalls = byId("kpiCalls");
  if (kpiTotal) {
    kpiTotal.textContent = reportedCalls || legacyTotal ? formatShortTokens(total) : "—";
    kpiTotal.title = reportedCalls || legacyTotal ? `累计 ${format(total)} tok` : "";
  }
  if (kpiInOut) {
    kpiInOut.textContent = reportedCalls ? `入 ${formatShortTokens(input)} / 出 ${formatShortTokens(output)}` : "暂无用量";
    kpiInOut.title = reportedCalls ? `输入 ${format(input)} / 输出 ${format(output)} tok` : "";
  }
  if (kpiCalls) {
    kpiCalls.textContent = calls ? `${format(calls)} 次` : "—";
  }
  byId("usageTotal").textContent = reportedCalls || legacyTotal ? format(total) : "—";
  byId("usageInput").textContent = reportedCalls ? format(input) : "—";
  byId("usageOutput").textContent = reportedCalls ? format(output) : "—";
  byId("usageCached").textContent = cacheInput ? format(cached) : "—";
  byId("usageUncached").textContent = cacheInput ? format(Math.max(0, cacheInput - cached)) : "—";
  byId("usageCalls").textContent = format(calls);
  renderCacheBoard();
  const notes = [];
  if (!calls) notes.push("完成首轮对话后显示用量");
  else if (reportedCalls < calls) notes.push("部分调用缺少完整用量，仅累计已记录数据");
  if (cacheInput) notes.push("命中率 = 缓存读取 ÷ 输入 Token");
  else if (calls) notes.push("当前记录无缓存数据");
  byId("usageNote").textContent = notes.join(" · ");
}

const TOOL_LABELS = {
  write_file: "写入文件", edit_file: "修改文件", read_file: "读取文件",
  list_dir: "列出目录", search_files: "搜索文件", run_command: "执行命令",
  read_agent_skill: "读取技能", read_gamedevharness_support: "查阅产品手册", read_harnesswk_support: "查阅产品手册",
  remember_agent_note: "保存长期记忆",
  unity_selection: "读取 Unity 选中对象",
  unity_select_object: "选中 Unity 对象",
  unity_project_info: "读取 Unity 项目信息",
  unity_find_assets: "搜索 Unity 资产",
  unity_scene: "管理 Unity 场景",
  unity_console: "查看 Unity 控制台",
  unity_refresh: "刷新 Unity 资产",
  show_image: "展示图片",
  save_attachment: "保存附件到工作区",
  unity_audit_missing: "扫描缺失脚本与引用",
  unity_find_references: "反查资源引用",
  unity_capture_view: "截取 Unity 画面",
  unity_playmode: "控制 Unity Play Mode",
  unity_run_tests: "运行 Unity 测试",
  unity_menu_item: "执行 Unity 菜单命令",
  unity_hierarchy: "浏览 Unity 层级",
  unity_inspector: "检查 Unity 属性",
  unity_preview_add_component: "预览挂载组件",
  unity_preview_set_field: "预览修改组件字段",
  unity_preview_transform: "预览调整 Transform",
  unity_preview_rect_transform: "预览调整 RectTransform",
  unity_preview_object_meta: "预览修改对象属性",
  unity_preview_create_object: "预览新建物体",
  unity_preview_set_active: "预览切换显隐",
  unity_preview_reparent: "预览调整父级",
  unity_preview_instantiate_prefab: "预览实例化 Prefab",
  unity_preview_remove_component: "预览移除组件",
  unity_preview_delete_object: "预览删除物体",
  unity_material: "Unity 材质与 Shader",
  unity_prefab: "预览 Prefab 操作",
  unity_ui_compose: "预览 UI 组合搭建",
  unity_asset_import: "Unity 资产导入与移动",
  unity_apply_edit: "应用 Unity 改动",
  blender_scene_info: "读取 Blender 场景",
  blender_inspect_object: "检查 Blender 对象",
  blender_audit_mesh: "体检 Blender 网格",
  blender_run_python: "执行 Blender 建模脚本",
  blender_fix_mesh: "修复 Blender 网格",
  blender_material: "编辑 Blender 材质",
  blender_capture_view: "渲染 Blender 视角",
  blender_import_asset: "导入外部 3D 资产",
  blender_export_unity: "导出 Unity 资产",
  blender_select_object: "选中 Blender 对象",
  blender_file: "管理 Blender 工程",
};

function toolPresentation(data) {
  const args = data.arguments || {};
  let subject = args.path ?? args.command ?? args.name ?? "";
  if (data.name === "unity_capture_view") {
    const view = args.view || "scene";
    subject = view === "window" ? (args.window ? `窗口 · ${args.window}` : "窗口列表") : view;
  } else if (data.name === "unity_select_object") {
    subject = args.clear ? "清空选中" : (args.asset_path || args.name_contains || args.object_id || "");
  } else if (data.name === "unity_scene") {
    subject = [args.action, args.path].filter(Boolean).join(" · ");
  } else if (data.name === "unity_find_assets") {
    subject = [args.filter, args.folder].filter(Boolean).join(" · ");
  } else if (data.name === "unity_run_tests") {
    subject = [args.action || "run", args.mode, args.filter].filter(Boolean).join(" · ");
  } else if (data.name === "unity_menu_item") {
    subject = args.menu_path || "";
  } else if (data.name === "unity_material") {
    subject = [args.action, args.asset_path || args.shader || args.filter].filter(Boolean).join(" · ");
  } else if (data.name === "unity_prefab") {
    subject = [args.action, args.asset_path || args.object_id].filter(Boolean).join(" · ");
  } else if (data.name === "unity_ui_compose") {
    subject = [args.action, args.name || args.method_name].filter(Boolean).join(" · ");
  } else if (data.name === "unity_asset_import") {
    subject = [args.action, args.asset_path, args.destination_path].filter(Boolean).join(" · ");
  } else if (data.name === "blender_capture_view") {
    subject = args.view || "multi_angle";
  } else if (data.name === "blender_material") {
    subject = [args.action, args.name, Array.isArray(args.objects) ? args.objects.join("、") : ""].filter(Boolean).join(" · ");
  } else if (data.name === "blender_export_unity") {
    subject = [args.format || "fbx", args.output_path].filter(Boolean).join(" · ");
  } else if (data.name === "blender_file") {
    subject = [args.action, args.path].filter(Boolean).join(" · ");
  } else if (data.name === "blender_run_python") {
    subject = args.description || "";
  } else if (data.name === "blender_fix_mesh") {
    subject = Array.isArray(args.names) ? args.names.join("、") : "";
  }
  return { label: data.source || (Object.hasOwn(TOOL_LABELS, data.name) ? TOOL_LABELS[data.name] : data.name), subject: String(subject) };
}

function rawArguments(args) {
  const details = element("details", "operation-details");
  details.append(element("summary", "", "原始参数"), element("pre", "tool-body", JSON.stringify(args, null, 2)));
  return details;
}

const READ_ONLY_TOOLS = new Set([
  "list_dir", "search_files", "read_file", "read_agent_skill", "read_gamedevharness_support", "read_harnesswk_support",
  "unity_selection", "unity_select_object", "unity_project_info", "unity_find_assets",
  "unity_console", "unity_hierarchy", "unity_inspector",
  "unity_audit_missing", "unity_find_references",
  "blender_scene_info", "blender_inspect_object", "blender_audit_mesh", "blender_select_object",
]);
const EDIT_TOOLS = new Set(["edit_file", "write_file"]);
const READ_TOOL_CATEGORY = {
  list_dir: "目录", search_files: "搜索", read_file: "读取",
  read_agent_skill: "技能", read_gamedevharness_support: "手册", read_harnesswk_support: "手册",
  unity_selection: "选中", unity_select_object: "定位", unity_project_info: "项目",
  unity_find_assets: "资产", unity_console: "Console", unity_hierarchy: "层级",
  unity_inspector: "属性", unity_audit_missing: "体检", unity_find_references: "引用",
  blender_scene_info: "场景", blender_inspect_object: "对象", blender_audit_mesh: "体检", blender_select_object: "选中",
};

function shortFileName(subject) {
  if (!subject) return "";
  const norm = subject.replace(/\\/g, "/").replace(/\/+$/, "");
  const idx = norm.lastIndexOf("/");
  return idx >= 0 ? norm.slice(idx + 1) : norm;
}

function buildToolSubjectNode(subject) {
  const wrap = element("span", "tool-subject");
  wrap.title = subject;
  const norm = subject.replace(/\\/g, "/");
  const slash = norm.lastIndexOf("/");
  if (slash > 0 && slash < norm.length - 1 && !subject.includes(" ")) {
    wrap.append(
      element("span", "tool-subject-file", norm.slice(slash + 1)),
      element("span", "tool-subject-dir", norm.slice(0, slash)),
    );
  } else {
    wrap.append(element("span", "tool-subject-file", subject.length > 96 ? subject.slice(0, 96) + "…" : subject));
  }
  return wrap;
}

function updateToolGroupSummary(group) {
  let runningCount = 0;
  let failedCount = 0;
  for (const item of group.items) {
    if (item.status === "running") runningCount += 1;
    else if (item.status === "failed") failedCount += 1;
  }

  if (group.kind === "edit") {
    const fileCounts = new Map();
    let patchTotal = 0;
    for (const item of group.items) {
      const name = shortFileName(item.subject) || "文件";
      fileCounts.set(name, (fileCounts.get(name) || 0) + item.patchCount);
      patchTotal += item.patchCount;
    }
    const verb = runningCount > 0 ? "正在修改" : "已修改";
    const fileNum = fileCounts.size;
    group.titleEl.textContent = patchTotal > fileNum
      ? `${verb} ${fileNum} 个文件（${patchTotal} 处改动）`
      : `${verb} ${fileNum} 个文件`;
    group.chipsEl.replaceChildren();
    const entries = [...fileCounts.entries()];
    for (const [fname, count] of entries.slice(0, 4)) {
      group.chipsEl.append(element("span", "tool-file-chip", count > 1 ? `${fname} ×${count}` : fname));
    }
    if (entries.length > 4) {
      group.chipsEl.append(element("span", "tool-file-chip", `+${entries.length - 4}`));
    }
    group.chipsEl.hidden = false;
    group.latestEl.hidden = true;
  } else {
    const counts = new Map();
    for (const item of group.items) {
      const cat = READ_TOOL_CATEGORY[item.name] || "查阅";
      counts.set(cat, (counts.get(cat) || 0) + 1);
    }
    const breakdown = [...counts.entries()].map(([k, v]) => `${k} ${v}`).join(" · ");
    const verb = runningCount > 0 ? "正在查阅" : "已查阅";
    group.titleEl.textContent = `${verb} · ${group.items.length} 步（${breakdown}）`;
    const last = group.items.at(-1);
    group.latestEl.textContent = last?.subject ? shortFileName(last.subject) : "";
    group.latestEl.hidden = !group.latestEl.textContent;
    group.chipsEl.hidden = true;
  }

  if (runningCount > 0) {
    group.badge.className = "badge";
    group.badge.textContent = "进行中";
  } else if (failedCount > 0) {
    group.badge.className = "badge err";
    group.badge.textContent = `${failedCount} 项失败`;
  } else {
    group.badge.className = "badge ok";
    group.badge.textContent = "✓";
  }
}

const imageLightbox = byId("imageLightbox");
const lightboxStage = byId("lightboxStage");
const lightboxImg = byId("lightboxImg");
const lightboxNav = byId("lightboxNav");
const lightboxCounter = byId("lightboxCounter");
const lightboxPrevBtn = byId("lightboxPrevBtn");
const lightboxNextBtn = byId("lightboxNextBtn");
const lightboxZoomBtn = byId("lightboxZoomBtn");
const lightboxOpenBtn = byId("lightboxOpenBtn");
const lightboxRevealBtn = byId("lightboxRevealBtn");
let lightboxGallery = [];
let lightboxIndex = 0;
let lightboxActualSize = false;

function renderLightboxSlide() {
  const data = lightboxGallery[lightboxIndex];
  if (!data?.url) return;
  lightboxImg.src = data.url;
  lightboxImg.alt = data.caption || data.name || "图片预览";
  byId("lightboxTitle").textContent = data.caption || data.name || "图片预览";
  const parts = [];
  if (data.source_path) parts.push(data.source_path);
  if (data.width && data.height) parts.push(`${data.width}×${data.height}`);
  byId("lightboxMeta").textContent = parts.join(" · ");
  const multi = lightboxGallery.length > 1;
  lightboxNav.hidden = !multi;
  if (multi) {
    lightboxCounter.textContent = `${lightboxIndex + 1} / ${lightboxGallery.length}`;
    lightboxPrevBtn.disabled = lightboxIndex <= 0;
    lightboxNextBtn.disabled = lightboxIndex >= lightboxGallery.length - 1;
  }
  const hasSource = Boolean(data.source_path && modelState?.workspace);
  lightboxOpenBtn.hidden = !hasSource;
  lightboxRevealBtn.hidden = !hasSource;
  lightboxStage.classList.toggle("is-actual-size", lightboxActualSize);
  lightboxZoomBtn.textContent = lightboxActualSize ? "适应窗口" : "1:1 原图";
  lightboxStage.scrollTop = 0;
  lightboxStage.scrollLeft = 0;
}

function setLightboxZoom(actual) {
  lightboxActualSize = Boolean(actual);
  lightboxStage.classList.toggle("is-actual-size", lightboxActualSize);
  lightboxZoomBtn.textContent = lightboxActualSize ? "适应窗口" : "1:1 原图";
}

byId("closeLightboxBtn").onclick = () => imageLightbox.close();
lightboxPrevBtn.onclick = () => {
  if (lightboxIndex > 0) {
    lightboxIndex -= 1;
    setLightboxZoom(false);
    renderLightboxSlide();
  }
};
lightboxNextBtn.onclick = () => {
  if (lightboxIndex < lightboxGallery.length - 1) {
    lightboxIndex += 1;
    setLightboxZoom(false);
    renderLightboxSlide();
  }
};
lightboxZoomBtn.onclick = () => setLightboxZoom(!lightboxActualSize);
lightboxImg.onclick = () => setLightboxZoom(!lightboxActualSize);
lightboxOpenBtn.onclick = () => {
  const src = lightboxGallery[lightboxIndex]?.source_path;
  if (src) runChatLinkAction("open", src);
};
lightboxRevealBtn.onclick = () => {
  const src = lightboxGallery[lightboxIndex]?.source_path;
  if (src) runChatLinkAction("reveal", src);
};
imageLightbox.addEventListener("click", event => {
  if (event.target === imageLightbox) imageLightbox.close();
});
imageLightbox.addEventListener("keydown", event => {
  if (!imageLightbox.open) return;
  if (event.key === "ArrowLeft" && lightboxIndex > 0) {
    event.preventDefault();
    lightboxPrevBtn.click();
  } else if (event.key === "ArrowRight" && lightboxIndex < lightboxGallery.length - 1) {
    event.preventDefault();
    lightboxNextBtn.click();
  } else if (event.key === "z" || event.key === "Z" || event.key === " ") {
    event.preventDefault();
    setLightboxZoom(!lightboxActualSize);
  }
});

function openImageLightbox(itemsOrItem, index = 0) {
  const list = Array.isArray(itemsOrItem) ? itemsOrItem.filter(item => item?.url) : (itemsOrItem?.url ? [itemsOrItem] : []);
  if (!list.length) return;
  lightboxGallery = list;
  lightboxIndex = Math.max(0, Math.min(index, list.length - 1));
  lightboxActualSize = false;
  renderLightboxSlide();
  if (!imageLightbox.open) imageLightbox.showModal();
}

function showAssistantImage(data) {
  if (!data?.url) return;
  const article = assistantEntry(data.ts || "").article;
  activeToolGroup = null;
  if (textPart) {
    textPart.body.classList.remove("is-streaming");
    textPart = null;
  }
  const anchor = (liveActivity && liveActivity.el.parentElement === article)
    ? liveActivity.el
    : article.querySelector(":scope > .entry-foot");
  // Reuse the latest media grid in this turn unless visible assistant prose was already rendered after it.
  const grids = article.querySelectorAll(":scope > .assistant-media-grid");
  let grid = grids.length ? grids[grids.length - 1] : null;
  if (grid) {
    let cursor = grid.nextElementSibling;
    while (cursor && cursor !== anchor) {
      if (cursor.classList.contains("content") && cursor.textContent.trim()) {
        grid = null;
        break;
      }
      cursor = cursor.nextElementSibling;
    }
  }
  if (!grid) {
    grid = element("div", "assistant-media-grid");
    grid._mediaItems = [];
    if (anchor) article.insertBefore(grid, anchor);
    else article.append(grid);
  }
  if (!Array.isArray(grid._mediaItems)) grid._mediaItems = [];
  const itemIndex = grid._mediaItems.push(data) - 1;
  const card = element("figure", "assistant-media-card");
  const btn = element("button", "assistant-media-btn");
  btn.type = "button";
  btn.title = (data.caption || data.name || "图片") + " · 点击查看大图";
  const img = element("img", "assistant-media-img");
  img.loading = "lazy";
  img.src = data.url;
  img.alt = data.caption || data.name || "图片";
  const badge = element("span", "media-zoom-badge");
  badge.innerHTML = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3M11 8v6M8 11h6"/></svg>`;
  btn.append(img, badge);
  btn.onclick = () => {
    const parentGrid = card.parentElement;
    const items = Array.isArray(parentGrid?._mediaItems) ? parentGrid._mediaItems : [data];
    const idx = parentGrid ? [...parentGrid.children].indexOf(card) : itemIndex;
    openImageLightbox(items, Math.max(0, idx));
  };

  const meta = element("figcaption", "assistant-media-meta");
  const captionText = data.caption || data.name || "图片";
  const capEl = element("span", "assistant-media-caption", captionText);
  capEl.title = captionText;
  meta.append(capEl);
  if (data.width && data.height) {
    const dimText = `${data.width}×${data.height}`;
    if (!captionText.includes(dimText)) {
      meta.append(element("span", "assistant-media-dims", dimText));
    }
  }
  card.append(btn, meta);
  grid.append(card);
  const foot = article.querySelector(":scope > .entry-foot");
  if (foot) foot.hidden = false;
  followLatest();
}

function showTool(data) {
  renderMarkdown(data.preceding_html);
  if (textPart) {
    textPart.body.classList.remove("is-streaming");
    textPart = null;
  }
  collapseThinking(true);
  const article = assistantEntry(data.ts || "").article;
  const card = element("details", "tool-card");
  const summary = element("summary");
  const badge = element("span", "badge", "…");
  const { label, subject } = toolPresentation(data);
  const patchCount = Array.isArray(data.arguments?.edits) && data.arguments.edits.length > 0
    ? data.arguments.edits.length : 1;
  const labelText = patchCount > 1 ? `${label}（${patchCount} 处）` : label;
  summary.append(makeChevronIcon(), element("span", "tool-name", labelText));
  if (subject) summary.append(buildToolSubjectNode(subject));
  summary.append(badge);
  const body = element("pre", "tool-body");
  body.hidden = true;
  card.append(summary, body, rawArguments(data.arguments));

  let group = null;
  let itemState = null;
  const groupKind = READ_ONLY_TOOLS.has(data.name) ? "read" : EDIT_TOOLS.has(data.name) ? "edit" : null;
  if (groupKind) {
    if (!activeToolGroup || activeToolGroup.kind !== groupKind || activeToolGroup.card.parentElement !== article) {
      const groupCard = element("details", `tool-group kind-${groupKind}`);
      const groupSummary = element("summary");
      const titleEl = element("span", "tool-group-title");
      const chipsEl = element("span", "tool-group-chips");
      chipsEl.hidden = true;
      const latestEl = element("span", "tool-group-latest");
      const groupBadge = element("span", "badge", "进行中");
      groupSummary.append(makeChevronIcon(), titleEl, chipsEl, latestEl, groupBadge);
      const list = element("div", "tool-group-list");
      groupCard.append(groupSummary, list);
      if (liveActivity && liveActivity.el.parentElement === article) article.insertBefore(groupCard, liveActivity.el);
      else appendToEntry(article, groupCard);
      activeToolGroup = { kind: groupKind, card: groupCard, titleEl, chipsEl, latestEl, badge: groupBadge, list, items: [] };
    }
    group = activeToolGroup;
    itemState = { name: data.name, subject, patchCount, status: "running" };
    group.items.push(itemState);
    group.list.append(card);
    updateToolGroupSummary(group);
  } else {
    activeToolGroup = null;
    if (liveActivity && liveActivity.el.parentElement === article) article.insertBefore(card, liveActivity.el);
    else appendToEntry(article, card);
  }

  toolCards.set(data.id, { badge, body, group, itemState, done: false });
  if (!replaying) {
    const shortSubj = subject ? " " + shortFileName(subject) : "";
    setRunStatus("正在执行 · " + labelText);
    setLiveActivity("tool", `正在执行 · ${labelText}${shortSubj}`);
  }
  followLatest();
}

function diffBlock(lines) {
  const diff = element("pre", "approval-args");
  diff.setAttribute("aria-label", "文件变更差异");
  for (const line of lines) {
    const kind = { "+": "add", "-": "remove", "@": "range" }[line[0]] || "";
    diff.append(element("span", "diff-line " + kind, line));
  }
  return diff;
}

function showApproval(data) {
  if ([...stream.querySelectorAll(".approval-box")].some(box => box.dataset.approvalId === data.id)) return;
  const box = element("div", "approval-box");
  box.dataset.approvalId = data.id;
  const conversationId = sessionId;
  const { label, subject } = toolPresentation(data);
  const preview = data.preview || {};
  const actions = element("div", "approval-actions");
  const decisions = [
    ["拒绝", false, false, false, "button quiet danger"],
    ["允许这次", true, false, false, "button primary"],
  ];
  if (data.can_batch) decisions.push(["允许本轮后续文件修改", true, true, false, "button"]);
  decisions.push(["全自动（不再询问）", true, false, true, "button"]);
  for (const [btnLabel, approved, batch, fullAuto, cls] of decisions) {
    const button = element("button", cls, btnLabel);
    if (batch) button.title = "允许执行这次操作及本轮后续的工作目录文件写入";
    if (fullAuto) button.title = "批准本次操作并开启全自动模式，后续文件、命令与 Unity 操作均自动执行";
    button.onclick = () => {
      const payload = { type: "approval_response", conversation_id: conversationId, id: data.id, approved, batch };
      if (fullAuto) payload.full_auto = true;
      if (send(payload)) {
        box.remove();
        clearApprovalAlert();
        setRunStatus(approved ? "正在执行工具 · " + data.name : "等待模型处理审批结果…");
      }
    };
    actions.append(button);
  }
  box.append(element("div", "approval-title", "需要确认 · " + (preview.creating ? "新建文件" : label)));
  if (data.name === "run_command") {
    if (preview.workspace) box.append(element("p", "operation-note", "工作目录 · " + preview.workspace));
    box.append(element("pre", "approval-args", subject));
    box.append(element("p", "operation-note", "命令需要逐次确认。批量审批适用于内置工具的文件写入和修改。"));
  } else if (preview.unity) {
    box.append(element("pre", "approval-args", preview.unity));
    box.append(element("p", "operation-note", "执行后可在 Unity Inspector 核对，按一次 Ctrl+Z 撤销。"));
  } else if (preview.path || subject) {
    box.append(element("code", "tool-subject", preview.path || subject));
  }
  if (preview.changed) box.append(element("p", "operation-note", "文件在等待审批期间发生变化，请重新确认。"));
  if (preview.lines?.length) box.append(diffBlock(preview.lines));
  if (preview.truncated) box.append(element("p", "operation-note", "差异已截断，请展开原始参数查看完整操作。"));
  if (preview.note) box.append(element("p", "operation-note", preview.note));
  if (!preview.unity) {
    if (data.source) box.append(element("pre", "approval-args", JSON.stringify(data.arguments, null, 2)));
    else box.append(rawArguments(data.arguments));
  }
  box.append(actions);
  stream.append(box);
  setRunStatus("等待确认工具操作");
  setLiveActivity("waiting", `等待你确认 · ${label}`);
  notifyApprovalNeeded(label);
  followLatest();
}

function setProvider(value) {
  const extra = providerSelect.querySelector("[data-extra]");
  extra?.remove();
  if (![...providerSelect.options].some(option => option.value === value)) {
    const option = element("option", "", value);
    option.value = value;
    option.dataset.extra = "true";
    providerSelect.append(option);
  }
  providerSelect.value = value;
}

function addOption(select, value, label) {
  const option = element("option", "", label);
  option.value = value;
  select.append(option);
}

function showProfileEditor(profileId) {
  const profile = modelState.profiles.find(item => item.id === profileId);
  deleteProfileBtn.hidden = !profile;
  deleteProfileBtn.disabled = applyConfigBtn.disabled || !profile;
  const fields = profile ?? modelState;
  visionProofs.clear();
  resetModelLookup();
  profileName.value = profile?.name ?? "";
  setProvider(fields.provider);
  modelInput.value = "";
  profileModels.replaceChildren();
  const models = profile?.models ?? (modelState.profile_current || !fields.model ? [] : [fields.model]);
  for (const model of models) addOption(profileModels, model, model);
  if (profile) {
    profileModels.value = profile.id === modelState.default_profile_id ? modelState.default_model
      : profile.id === modelState.profile_id && models.includes(modelState.model) ? modelState.model
      : profile.model;
    if (!profileModels.value) profileModels.value = profile.model;
  }
  contextBudgetByModel.clear();
  const savedBudgets = profile?.model_context_budgets ?? {};
  for (const [model, budget] of Object.entries(savedBudgets)) contextBudgetByModel.set(model, budget);
  if (!profile && fields.context_budget && models.includes(fields.model)) {
    contextBudgetByModel.set(fields.model, fields.context_budget);
  }
  refreshContextBudget();
  baseUrlInput.value = fields.base_url;
  keyEnvInput.value = fields.api_key_env;
  apiKeyInput.value = "";
  const keyHint = profile?.saved_key_hint || "";
  apiKeyInput.placeholder = profile?.has_saved_key
    ? (keyHint ? `已保存 ${keyHint}（留空继续使用）` : "已保存，留空继续使用")
    : "输入服务商的 API 密钥";
  byId("savedKeyHint").textContent = keyHint || "••••";
  clearKeyCheck.checked = false;
  byId("clearKeyRow").hidden = !profile?.has_saved_key;
  defaultProfileCheck.checked = Boolean(profile && profile.id === modelState.default_profile_id);
  resetModelCheck();
}

function refreshContextBudget() {
  const model = profileModels.value;
  const disabled = !model;
  contextBudgetSelect.disabled = disabled;
  contextBudgetInput.disabled = disabled;
  const saved = model ? contextBudgetByModel.get(model) : undefined;
  if (saved == null) {
    contextBudgetSelect.value = "";
    contextBudgetInput.value = "";
    contextBudgetInput.hidden = true;
  } else if (CONTEXT_BUDGET_PRESETS.has(String(saved))) {
    contextBudgetSelect.value = String(saved);
    contextBudgetInput.value = String(saved);
    contextBudgetInput.hidden = true;
  } else {
    contextBudgetSelect.value = "custom";
    contextBudgetInput.value = String(saved);
    contextBudgetInput.hidden = false;
  }
}
contextBudgetSelect.onchange = () => {
  const model = profileModels.value;
  if (!model) return;
  const choice = contextBudgetSelect.value;
  if (!choice) {
    contextBudgetByModel.delete(model);
    contextBudgetInput.value = "";
    contextBudgetInput.hidden = true;
  } else if (choice === "custom") {
    contextBudgetInput.hidden = false;
    const current = contextBudgetByModel.get(model);
    contextBudgetInput.value = current != null ? String(current) : "";
    contextBudgetInput.focus();
  } else {
    const val = Number(choice);
    contextBudgetByModel.set(model, val);
    contextBudgetInput.value = choice;
    contextBudgetInput.hidden = true;
  }
  setConfigStatus("");
};
contextBudgetInput.oninput = () => {
  const model = profileModels.value;
  if (!model) return;
  const parsed = parseContextBudgetText(contextBudgetInput.value);
  if (parsed === null) contextBudgetByModel.delete(model);
  else if (Number.isInteger(parsed) && parsed > 0) contextBudgetByModel.set(model, parsed);
};

function connectionFields() {
  return {
    profile_id: profileSelect.value,
    provider: providerSelect.value,
    base_url: baseUrlInput.value.trim(),
    api_key: apiKeyInput.value.trim(),
    api_key_env: keyEnvInput.value.trim(),
    clear_key: clearKeyCheck.checked,
  };
}

function resetModelLookup() {
  modelFetch?.abort();
  modelFetch = null;
  modelResults.hidden = true;
  byId("catalogActions").hidden = true;
  modelResults.replaceChildren();
  modelFetchStatus.textContent = "";
  updateControls();
}

function syncCatalogModels() {
  const added = new Set(Array.from(profileModels.options, option => option.value));
  for (const checkbox of modelResults.querySelectorAll("input")) {
    checkbox.disabled = added.has(checkbox.value);
    if (checkbox.disabled) checkbox.checked = false;
    checkbox.closest("label").hidden = checkbox.disabled;
  }
  modelResults.hidden = !modelResults.querySelector("input:not(:disabled)");
  byId("catalogActions").hidden = modelResults.hidden;
}

function addModels(models) {
  const selected = profileModels.value;
  const added = new Set(Array.from(profileModels.options, option => option.value));
  for (const model of new Set(models)) {
    if (model && !added.has(model)) addOption(profileModels, model, model);
  }
  profileModels.value = selected || models[0] || "";
  refreshContextBudget();
  syncCatalogModels();
  resetModelCheck();
}

function showModelCheckStatus(text, error = false) {
  modelCheckStatus.textContent = text;
  modelCheckStatus.classList.toggle("error", error);
}

function resetModelCheck() {
  modelCheck?.abort();
  modelCheck = null;
  showModelCheckStatus("");
  updateControls();
}

async function runModelCheck(kind) {
  const label = kind === "vision" ? "测试识图" : "测试连通性";
  const payload = { ...connectionFields(), kind, model: profileModels.value, reasoning_effort: null };
  const check = new AbortController();
  modelCheck = check;
  showModelCheckStatus(label + "中…");
  updateControls();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    check.abort();
  }, 50000);
  try {
    const response = await fetch("/api/models/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: check.signal,
    });
    const data = await response.json();
    if (check !== modelCheck || !settings.open) return;
    if (!response.ok) {
      showModelCheckStatus(label + "失败 · " + (data.error || "请求失败。"), true);
      return;
    }
    const elapsed = Number.isFinite(data.elapsed_ms) ? "（" + (data.elapsed_ms / 1000).toFixed(2) + " 秒）" : "";
    const result = data.passed ? "通过" : "未通过";
    let message = data.message;
    if (kind === "vision") {
      visionProofs.delete(payload.model);
      if (data.vision_saved) {
        const profile = modelState.profiles.find(item => item.id === payload.profile_id);
        if (profile) {
          profile.vision_models = (profile.vision_models ?? []).filter(model => model !== payload.model);
          if (data.passed) profile.vision_models.push(payload.model);
        }
      } else if (data.vision_proof) {
        visionProofs.set(payload.model, data.vision_proof);
        message += " 保存配置后将显示「识图」标签。";
      }
    }
    showModelCheckStatus(label + result + elapsed + " · " + message, !data.passed);
  } catch {
    if (check === modelCheck && settings.open) {
      const message = timedOut ? "等待响应超时。" : "无法读取测试结果。";
      showModelCheckStatus(label + "失败 · " + message, true);
    }
  } finally {
    window.clearTimeout(timer);
    if (check === modelCheck) {
      modelCheck = null;
      updateControls();
    }
  }
}

async function lookupModels() {
  resetModelLookup();
  const lookup = new AbortController();
  modelFetch = lookup;
  modelFetchStatus.textContent = "正在获取模型列表…";
  updateControls();
  try {
    const response = await fetch("/api/models", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(connectionFields()),
      signal: lookup.signal,
    });
    const data = await response.json();
    if (lookup !== modelFetch) return;
    if (!response.ok) throw new Error(data.error || "获取模型列表失败。");
    if (!data.models.length) {
      modelFetchStatus.textContent = "接口没有返回可用模型。可以手动填写。";
      return;
    }
    for (const model of data.models) {
      const label = element("label");
      const checkbox = element("input");
      checkbox.type = "checkbox";
      checkbox.value = model;
      label.append(checkbox, element("span", "", model));
      modelResults.append(label);
    }
    syncCatalogModels();
    modelFetchStatus.textContent = "已获取 " + data.models.length + " 个模型";
  } catch (error) {
    if (lookup === modelFetch) modelFetchStatus.textContent = error.message || "获取模型列表失败。";
  } finally {
    if (lookup === modelFetch) {
      modelFetch = null;
      updateControls();
    }
  }
}

function renderModelSettings(data) {
  modelState = data;
  const savedProfile = data.profiles.find(profile => profile.id === data.profile_id);
  const source = savedProfile ? savedProfile.name + "（会话快照）" : "未关联配置";
  profileSelect.replaceChildren();
  addOption(profileSelect, "", "新建配置…");
  modelMenuList.replaceChildren();
  if (!data.profile_current && data.model) {
    addModelGroup(source, [data.model]);
  }
  for (const profile of data.profiles) {
    const suffix = profile.id === data.default_profile_id ? "（新会话默认）" : "";
    addOption(profileSelect, profile.id, profile.name + suffix);
    addModelGroup(profile.name, profile.models, profile.id);
  }
  if (!modelMenuList.children.length) {
    const goSettings = element("button", "button quiet model-option", "前往「设置 → 模型」添加模型…");
    goSettings.type = "button";
    goSettings.onclick = () => {
      if (modelMenu.matches(":popover-open")) modelMenu.hidePopover();
      openSettings(byId("modelsTab"));
    };
    modelMenuList.append(goSettings);
  }
  renderModelMenuEffort(data);
  profileSelect.value = data.profile_current ? data.profile_id : "";
  const hasModel = Boolean(data.model);
  const currentSource = data.profile_current ? savedProfile.name : (hasModel ? source : "去设置配置");
  byId("modelPickerLabel").textContent = hasModel ? data.model : "未配置模型";
  byId("modelPickerSource").textContent = currentSource;
  const effort = reasoningLabels[data.reasoning_effort];
  const effortPill = byId("modelPickerEffort");
  effortPill.textContent = effort || "";
  effortPill.hidden = !hasModel || !effort;
  currentModel.title = hasModel
    ? currentSource + " · " + data.model + (effort ? " · 思考强度 " + effort : "")
    : "未配置模型，请前往「设置 → 模型」添加渠道和模型";
  currentModel.setAttribute("aria-label", "切换模型，当前为 " + currentModel.title);
  byId("modelPicker").hidden = false;
  autoApproveCheck.checked = Boolean(data.auto_approve);
  fullAutoEnabled = Boolean(data.full_auto);
  renderFullAutoPill();
  byId("permissionsForm").hidden = Boolean(data.agent);
  byId("dedicatedAgentPermissions").hidden = !data.agent;
  setPermissionStatus("");
  showProfileEditor(profileSelect.value);
}

function modelEffortMeta(profileId, model) {
  if (profileId === undefined) {
    const options = Array.isArray(modelState?.reasoning_effort_options) ? modelState.reasoning_effort_options : [];
    return { options, savedEffort: modelState?.reasoning_effort || "" };
  }
  const profile = modelState?.profiles?.find(item => item.id === profileId);
  const options = Array.isArray(profile?.model_reasoning_options?.[model]) ? profile.model_reasoning_options[model] : [];
  const savedEffort = profile?.model_reasoning?.[model] || "";
  return { options, savedEffort };
}

function addModelGroup(name, models, profileId) {
  if (!models?.length) return;
  const header = element("div", "model-group-label", name);
  header.title = name;
  modelMenuList.append(header);
  const verified = modelState.profiles.find(profile => profile.id === profileId)?.vision_models ?? [];
  for (const model of models) {
    const isCurrent = model === modelState.model && (
      modelState.profile_current ? profileId === modelState.profile_id : profileId === undefined
    );
    const { options, savedEffort } = modelEffortMeta(profileId, model);
    const option = element("button", "button quiet model-option");
    option.type = "button";
    option.setAttribute("aria-pressed", String(isCurrent));
    if (isCurrent) option.toggleAttribute("autofocus", true);
    option.append(element("span", "model-option-name", model));
    const shownEffort = isCurrent ? (modelState?.reasoning_effort || "") : savedEffort;
    if (options.length && shownEffort && reasoningLabels[shownEffort]) {
      const effBadge = element("span", "model-effort-badge", reasoningLabels[shownEffort]);
      effBadge.title = "思考强度：" + reasoningLabels[shownEffort];
      option.append(effBadge);
    }
    if (verified.includes(model)) {
      const vision = element("span", "model-vision", "识图");
      vision.title = "识图测试通过";
      option.append(vision);
    }
    if (profileId && profileId === modelState.default_profile_id && model === modelState.default_model) {
      option.append(element("span", "model-default", "默认"));
    }
    option.onclick = () => {
      modelMenu.hidePopover();
      if (!isCurrent && profileId !== undefined) {
        requestSession({ type: "select_profile", profile_id: profileId, model });
      }
    };
    modelMenuList.append(option);
  }
}

function renderModelMenuEffort(data) {
  const options = Array.isArray(data?.reasoning_effort_options) ? data.reasoning_effort_options : [];
  const show = Boolean(data?.model) && options.length > 0;
  modelMenuEffort.hidden = !show;
  if (!show) return;
  modelMenuEffortModel.textContent = data.model || "";
  modelMenuEffortModel.title = data.model || "";
  modelMenuEffortPills.replaceChildren();
  const active = options.includes(data?.reasoning_effort) ? data.reasoning_effort : "";
  for (const val of ["", ...options]) {
    const label = val ? (reasoningLabels[val] || val) : "默认";
    const pill = element("button", "model-effort-pill", label);
    pill.type = "button";
    pill.title = reasoningDescriptions[val] || "";
    pill.setAttribute("aria-pressed", String(val === active));
    pill.onclick = () => {
      modelMenu.hidePopover();
      if (val === active) return;
      requestSession({ type: "set_reasoning_effort", reasoning_effort: val || null });
    };
    modelMenuEffortPills.append(pill);
  }
}

function collapseAssistantTurnProcess(article) {
  if (!article || article.querySelector(":scope > .turn-process-collapse")) return;
  const bodyChildren = [...article.children].filter(el => (
    !el.classList.contains("entry-head")
    && !el.classList.contains("entry-foot")
    && !el.classList.contains("live-activity")
    && !el.classList.contains("approval-box")
    && !el.classList.contains("run-notice")
  ));
  let lastProcessIdx = -1;
  for (let i = 0; i < bodyChildren.length; i += 1) {
    const el = bodyChildren[i];
    if (el.classList.contains("thinking-card") || el.classList.contains("tool-group") || el.classList.contains("tool-card")) {
      lastProcessIdx = i;
    }
  }
  if (lastProcessIdx < 0) return;
  const processNodes = bodyChildren
    .slice(0, lastProcessIdx + 1)
    .filter(el => !el.classList.contains("assistant-media-grid"));
  if (!processNodes.length) return;

  let toolSteps = 0;
  let thinkingCount = 0;
  let intermediateTextCount = 0;
  let failCount = 0;
  const editedFiles = new Set();

  for (const node of processNodes) {
    if (node.classList.contains("thinking-card")) {
      thinkingCount += 1;
    } else if (node.classList.contains("tool-group")) {
      const cards = node.querySelectorAll(".tool-group-list > .tool-card");
      toolSteps += cards.length;
      if (node.classList.contains("kind-edit")) {
        for (const f of node.querySelectorAll(".tool-group-list > .tool-card .tool-subject-file")) {
          if (f.textContent.trim()) editedFiles.add(f.textContent.trim());
        }
      }
      failCount += node.querySelectorAll(".tool-group-list > .tool-card > summary .badge.err").length;
    } else if (node.classList.contains("tool-card")) {
      toolSteps += 1;
      if (node.querySelector(":scope > summary .badge.err")) failCount += 1;
    } else if (node.classList.contains("content")) {
      intermediateTextCount += 1;
    }
  }

  const shouldCollapse = processNodes.length >= 3 || toolSteps >= 4 || (processNodes.length >= 2 && intermediateTextCount >= 1);
  if (!shouldCollapse) return;

  const stats = [];
  if (toolSteps > 0) stats.push(`执行 ${toolSteps} 步`);
  if (editedFiles.size > 0) stats.push(`修改 ${editedFiles.size} 个文件`);
  if (thinkingCount > 0) stats.push(`思考 ${thinkingCount} 次`);
  if (!stats.length) stats.push(`${processNodes.length} 项记录`);

  const wrapper = element("details", "turn-process-collapse");
  const summary = element("summary");
  summary.append(
    makeChevronIcon(),
    element("span", "turn-process-title", "执行过程"),
    element("span", "turn-process-stats", stats.join(" · ")),
  );
  const badge = element("span", "badge " + (failCount > 0 ? "err" : "ok"), failCount > 0 ? `${failCount} 项失败` : "✓");
  summary.append(badge);
  const body = element("div", "turn-process-body");
  wrapper.append(summary, body);

  const firstNode = processNodes[0];
  article.insertBefore(wrapper, firstNode);
  for (const node of processNodes) body.append(node);

  // Merge adjacent assistant-media-grid blocks that were separated only by now-collapsed tool steps
  let prevGrid = null;
  for (const child of [...article.children]) {
    if (child.classList.contains("assistant-media-grid")) {
      if (prevGrid) {
        if (!Array.isArray(prevGrid._mediaItems)) prevGrid._mediaItems = [];
        if (Array.isArray(child._mediaItems)) prevGrid._mediaItems.push(...child._mediaItems);
        for (const card of [...child.children]) prevGrid.append(card);
        child.remove();
      } else {
        prevGrid = child;
      }
    } else if (
      !child.classList.contains("live-activity")
      && !child.classList.contains("turn-process-collapse")
    ) {
      prevGrid = null;
    }
  }
}

function handle(data) {
  if (data.type === "file_review") {
    if (data.conversation_id === sessionId && !fileReviewPanel.hidden && data.request_id === reviewRequestId) {
      renderFileReview(data);
    }
    return;
  }
  if (data.type === "trace_review") {
    if (data.conversation_id === sessionId && !tracePanel.hidden && data.request_id === traceRequestId) {
      renderTraceReview(data);
    }
    return;
  }
  if (data.type === "cache_review") {
    if (data.conversation_id === sessionId && data.request_id === cacheRequestId) {
      cacheReviewData = data;
      if (data.context_status && modelState) {
        modelState.context_status = data.context_status;
        renderContextBoard(data.context_status);
        updateControls();
      }
      renderCacheBoard();
    }
    return;
  }
  if (data.type === "memory_search_results") {
    if (data.agent_id === modelState?.agent_id && data.request_id === memorySearchRequestId) {
      renderAgentMemoryEntries(data.entries || [], data.query || "", data.total ?? 0);
    }
    return;
  }
  if (data.type === "session_search_results") {
    if (data.agent_id === modelState?.agent_id && data.request_id === sessionSearchRequestId) {
      renderSessions(data.sessions || [], true);
    }
    return;
  }
  if (data.type === "session_exported") {
    sessionError.textContent = "";
    return;
  }
  if (data.conversation_id && data.type !== "session_info") {
    if (data.agent_activity) renderAgentActivity(data.agent_activity);
    if (data.agent_id === modelState?.agent_id) {
      if (data.sessions && (data.conversation_id !== sessionId || data.type === "checkpoint_started")) {
        renderSessions(data.sessions);
      }
      else if (["approval_request", "tool_result", "error", "run_stopped"].includes(data.type)) {
        const item = sessions.find(item => item.id === data.conversation_id);
        const status = {approval_request:"approval", tool_result:"running", error:"paused", run_stopped:"paused"}[data.type];
        if (item && !data.sessions && item.run_status !== status) {
          item.run_status = status;
          renderSessions(sessions);
        }
      }
    }
    if (data.conversation_id !== sessionId) return;
  }
  if (!replaying && data.context_status && modelState && data.type !== "session_info") {
    modelState.context_status = data.context_status;
    renderContextBoard(data.context_status);
  }
  if (!replaying && data.live_ttft_ms != null) {
    const el = byId("speedLatestTtft");
    if (el) el.textContent = formatLatency(data.live_ttft_ms);
  }
  if (!replaying && data.live_output_tps != null) {
    const el = byId("speedLatestTps");
    if (el) el.textContent = `${Number(data.live_output_tps).toFixed(1)} tok/s`;
  }
  switch (data.type) {
    case "session_info": {
      const completedDialog = localDialogs[pending];
      const openAgentSettings = pending === "inspect_agent";
      const openBudgetSettings = openAgentSettings && budgetSettingsRequested;
      if (openAgentSettings) budgetSettingsRequested = false;
      const importedSkill = pending === "import_agent_skill";
      const updatedAgentSkill = pending === "update_agent_skill";
      const updatedPoolSkill = pending === "update_pool_skill";
      const removedSkill = pending === "remove_agent_skill";
      const savedMcp = pending === "save_agent_mcp";
      const updatedMemory = pending === "add_memory_entry" || pending === "update_memory_entry" || pending === "delete_memory_entry";
      const addedMemory = pending === "add_memory_entry";
      const deletedMemory = pending === "delete_memory_entry";
      const renamedAgent = pending === "rename_agent";
      const removedAgent = pending === "remove_agent";
      const deletedProfile = pending === "delete_profile";
      const compactedConversation = pending === "compact_conversation";
      ready = true;
      reconnectAttempts = 0;
      pending = "";
      byId("connection").textContent = "已连接";
      byId("connection").classList.add("online");
      const nextSessionId = data.conversation_id ?? data.id;
      const sessionChanged = sessionId !== nextSessionId;
      sessionId = nextSessionId;
      if (sessionChanged) {
        cacheReviewData = null;
        clearQueuedDraft();
        refreshFileReview();
        refreshTraceReview();
        refreshCacheReview();
      }
      canResume = Boolean(data.can_resume);
      requiredBudget = data.required_input_budget ?? null;
      taskLimitReached = Boolean(data.task_limit_reached);
      renderModelSettings(data);
      renderSkillPool(data.skill_pool, data.skill_pool_descriptions, data.skill_pool_updates);
      if (updatedPoolSkill) setLocalStatus(skillPoolForm, "技能已更新到最新版本。", false);
      if (data.transcript) {
        selectedSkills.clear();
        attachmentRead = null;
        submittedDraft = false;
        draftAttachments = [];
        setAttachmentStatus("");
        renderDraftAttachments();
      }
      renderChatSkills();
      renderAgents(data);
      renderWorkspace(data.workspace, data.workspace_name);
      if (data.blender_mcp_id) blenderMcpId = data.blender_mcp_id;
      syncUnityStatusPill();
      syncBlenderStatusPill();
      dataPath.textContent = data.data_path;
      renderAboutInfo(data.app_info);
      if (completedDialog?.open && completedDialog !== agentSettings) completedDialog.close();
      byId("copyPathBtn").disabled = !data.data_path;
      if (data.transcript) {
        showTranscript(data.transcript);
        clearApprovalAlert();
        running = Boolean(data.running);
        setRunStatus(running ? "任务正在运行…" : canResume ? pausedTaskStatus(data) : "");
        if (data.approval) showApproval(data.approval);
        if (!running && canResume && data.pause_reason) showRunNotice(data);
      } else {
        renderChatDetails();
        if (!running && canResume && data.pause_reason && stream.querySelector(".run-notice")) {
          showRunNotice(data);
          setRunStatus(pausedTaskStatus(data));
        }
      }
      if (data.config_applied) setConfigStatus("配置已应用并保存。");
      else if (deletedProfile) setConfigStatus("模型配置已删除。");
      if (compactedConversation) setCompactStatus("已压缩早期历史上下文。");
      else if (sessionChanged) setCompactStatus("");
      renderSessions(data.sessions);
      if (openAgentSettings && data.agent) showAgentSettings(openBudgetSettings);
      if (completedDialog === agentSettings && agentSettings.open) {
        if (removedAgent || !data.agent) {
          agentSettings.close();
        } else {
          if (savedMcp) {
            renderAgentMcp(data.agent);
            setLocalStatus(byId("agentMcpForm"), "已保存工具权限。", false);
          }
          if (importedSkill || updatedAgentSkill || removedSkill) {
            renderAgentSkills(data.agent.skills);
          }
          byId("agentOverviewName").textContent = data.agent.name;
          byId("agentRenameInput").value = data.agent.name;
          byId("agentMemory").value = data.agent.memory;
          editingMemoryId = null;
          if (addedMemory) newMemoryInput.value = "";
          if (memorySearchInput.value.trim()) {
            requestMemorySearch(memorySearchInput.value);
          } else {
            renderAgentMemoryEntries(data.agent.memory_entries || [], "", (data.agent.memory_entries || []).length);
          }
          if (!savedMcp) {
            const msg = importedSkill ? "技能已安装。"
              : updatedAgentSkill ? "技能已更新到最新版本。"
              : removedSkill ? "技能已删除。"
              : renamedAgent ? "Agent 已重命名。"
              : addedMemory ? "记忆已添加。"
              : deletedMemory ? "记忆已删除。"
              : updatedMemory ? "记忆已更新。"
              : "已保存。";
            setLocalStatus(agentSettings, msg, false);
          }
        }
      }
      const resumeId = reopenId;
      reopenId = null;
      if (resumeId && sessions.some(item => item.id === resumeId)) {
        requestSession({ type: "open_session", id: resumeId });
      }
      break;
    }
    case "skill_pool_updated":
      pending = "";
      modelState.skill_pool = data.skills;
      modelState.skill_pool_descriptions = data.descriptions;
      renderSkillPool(data.skills, data.descriptions, modelState.skill_pool_updates);
      byId("poolSkillFolder").value = "";
      setLocalStatus(skillPoolForm, "已安装到技能池。", false);
      updateControls();
      break;
    case "skill_directory_opened":
      pending = "";
      setLocalStatus(directoryStatusScope, "");
      directoryStatusScope = null;
      updateControls();
      break;
    case "workspace_folder_opened":
      pending = "";
      updateControls();
      break;
    case "unity_plugin_installed":
      pending = "";
      if (modelState) modelState.unity_plugin_status = "up_to_date";
      setUnityActionStatus(
        data.tools_enabled ? (data.installed ? "插件已安装/更新并已授权工具，请等待 Unity 编译。" : "插件已是最新且工具已授权。") : "插件已安装到项目。",
        false,
      );
      updateControls();
      requestUnityStatus();
      break;
    case "unity_connection_checked":
      pending = "";
      setUnityActionStatus("Unity 编辑器连接正常。", false);
      updateControls();
      requestUnityStatus();
      break;
    case "unity_refreshed":
      pending = "";
      renderUnityStatus(data);
      setUnityActionStatus(data.compiling || data.updating ? "已触发刷新，Unity 正在导入或编译…" : "资产刷新完成。", false);
      updateControls();
      break;
    case "unity_status":
      renderUnityStatus(data);
      break;
    case "unity_worklog_preview":
      renderUnityWorklogPreview(data);
      break;
    case "unity_audit_result": {
      pending = "";
      renderUnityAuditResult(data);
      updateControls();
      break;
    }
    case "unity_references_result": {
      pending = "";
      renderUnityReferencesResult(data);
      updateControls();
      break;
    }
    case "unity_worklog_opened":
      pending = "";
      setUnityPanelStatus("unityWorklogStatus", "已在资源管理器中定位开发日志。", false);
      updateControls();
      break;
    case "blender_status":
      renderBlenderStatus(data);
      break;
    case "blender_plugin_installed":
      pending = "";
      if (modelState && data.plugin) modelState.blender_plugin = data.plugin;
      setBlenderActionStatus(
        data.note || "Blender 插件已安装",
        false,
        data.auto_enabled ? "" : (data.detail || ""),
      );
      renderBlenderPluginInfo(data.plugin);
      updateControls();
      requestBlenderStatus();
      break;
    case "blender_launched":
      pending = "";
      setBlenderActionStatus(`正在启动 Blender ${data.version || ""}，等待连接…`, false);
      startBlenderLaunchPoll();
      updateControls();
      break;
    case "blender_connection_checked":
      pending = "";
      setBlenderActionStatus(`Blender ${data.blender_version || ""} 连接正常`, false);
      updateControls();
      requestBlenderStatus();
      break;
    case "blender_audit_result":
      pending = "";
      renderBlenderAuditResult(data);
      updateControls();
      break;
    case "workspace_updated":
      modelState.workspace = data.workspace;
      if ("workspace_key" in data) modelState.workspace_key = data.workspace_key;
      if ("workspace_name" in data) modelState.workspace_name = data.workspace_name;
      if ("workspace_alias" in data) modelState.workspace_alias = data.workspace_alias;
      if ("workspace_default_name" in data) modelState.workspace_default_name = data.workspace_default_name;
      if ("unity_plugin_status" in data) modelState.unity_plugin_status = data.unity_plugin_status;
      renderWorkspace(data.workspace, data.workspace_name);
      updateControls();
      syncUnityStatusPill();
      break;
    case "compact_progress":
      if (data.conversation_id === sessionId) {
        const msg = data.stage === "thinking"
          ? "模型正在梳理历史要点…"
          : `正在生成交接摘要（已接收 ${data.chars || 0} 字）…`;
        setCompactStatus(msg, false);
      }
      break;
    case "compact_finished":
      pending = "";
      if (data.conversation_id === sessionId) {
        const before = formatCompactTokens(data.before_tokens || 0);
        const after = formatCompactTokens(data.after_tokens || 0);
        setCompactStatus(`已压缩：${before} → ${after} tok`, false);
      }
      updateControls();
      break;
    case "compact_error":
      pending = "";
      if (data.conversation_id === sessionId) {
        setCompactStatus(data.error || "压缩对话失败，请稍后重试。", true);
      }
      updateControls();
      break;
    case "session_error":
      if (pending === "inspect_agent") budgetSettingsRequested = false;
      if (pending === "save_profile" || pending === "delete_profile") setConfigStatus(data.error, true);
      else if (pending === "update_permissions") setPermissionStatus(data.error, true);
      else if (pending === "install_pool_skill" || pending === "update_pool_skill") setLocalStatus(skillPoolForm, data.error);
      else if (pending === "save_agent_mcp") setLocalStatus(byId("agentMcpForm"), data.error);
      else if (pending === "open_skill_directory") {
        setLocalStatus(directoryStatusScope, data.error);
        directoryStatusScope = null;
      }
      else if (pending === "check_unity_connection" || pending === "install_unity_plugin" || pending === "refresh_unity_assets") {
        const failLabel = pending === "check_unity_connection" ? "未连接到 Unity"
          : pending === "refresh_unity_assets" ? "刷新失败"
          : "安装/更新失败";
        setUnityActionStatus(failLabel, true, data.error);
      }
      else if (pending === "open_unity_worklog") {
        setUnityPanelStatus("unityWorklogStatus", data.error, true);
      }
      else if (pending === "audit_unity_missing") {
        setUnityPanelStatus("unityAuditSummary", data.error, true);
      }
      else if (pending === "find_unity_references") {
        setUnityPanelStatus("unityRefsSummary", data.error, true);
      }
      else if (pending === "check_blender_connection" || pending === "install_blender_plugin" || pending === "launch_blender") {
        const failLabel = pending === "check_blender_connection" ? "未连接到 Blender"
          : pending === "launch_blender" ? "启动 Blender 失败"
          : "安装/更新失败";
        setBlenderActionStatus(failLabel, true, data.error);
      }
      else if (pending === "audit_blender_mesh") {
        setUnityPanelStatus("blenderAuditSummary", data.error, true);
      }
      else if (pending === "compact_conversation") {
        setCompactStatus(data.error, true);
      }
      else if (localDialogs[pending]?.open) setLocalStatus(localDialogs[pending], data.error);
      else sessionError.textContent = data.error;
      if (pending === "select_agent" && modelState) renderAgents(modelState);
      pending = "";
      updateControls();
      break;
    case "permissions_updated":
      pending = "";
      autoApproveCheck.checked = data.auto_approve;
      if (modelState) modelState.auto_approve = data.auto_approve;
      renderPermissionPill();
      setPermissionStatus(data.auto_approve ? "已开启自动批准。" : "已恢复逐次确认。");
      updateControls();
      break;
    case "full_auto_updated":
      fullAutoEnabled = Boolean(data.full_auto);
      if (modelState) modelState.full_auto = fullAutoEnabled;
      renderFullAutoPill();
      if (fullAutoEnabled) {
        for (const box of stream.querySelectorAll(".approval-box")) box.remove();
        clearApprovalAlert();
        if (running) setRunStatus("已开启全自动模式，正在继续执行…");
      }
      break;
    case "user_message": {
      if (assistant?.article) closePreviousAssistantBlock();
      lastTask = data;
      const uIdx = renderedUserMessageCount++;
      userMessage(data.text, data.skills, data.attachments, data.ts || "", Boolean(data.steered), uIdx);
      if (!replaying && data.steered) {
        liveTurn += 1;
        setRunStatus("已切入纠偏指令，正在思考…");
        setLiveActivity("thinking", "已切入纠偏指令，正在思考", { resetTimer: true });
      }
      break;
    }
    case "message_recalled": {
      if (data.conversation_id && data.conversation_id !== sessionId) break;
      promptInput.value = data.text || "";
      selectedSkills.clear();
      const installedSkills = modelState?.agent?.skills || [];
      for (const s of data.skills || []) {
        if (installedSkills.includes(s)) selectedSkills.add(s);
      }
      draftAttachments = (data.attachments || []).map(item => ({
        ...item,
        size: imageTypes.has(item.media_type)
          ? Math.round((item.data || "").length * 3 / 4)
          : new TextEncoder().encode(item.data || "").length,
      }));
      renderChatSkills();
      renderDraftAttachments();
      resizeComposer();
      updateControls();
      setRunStatus("已撤回消息，原内容已放回输入框");
      promptInput.focus();
      break;
    }
    case "steering_queued":
      if (!replaying) {
        setRunStatus("已接收纠偏，当前步骤完成后立即切入新方向…");
        setLiveActivity("waiting", "已接收纠偏，当前步骤完成后切入", { resetTimer: false });
      }
      break;
    case "context_status":
      if (!replaying && data.context_status && modelState) {
        modelState.context_status = data.context_status;
        renderContextBoard(data.context_status);
        if (data.ttft_ms != null) {
          const el = byId("speedLatestTtft");
          if (el) el.textContent = formatLatency(data.ttft_ms);
        }
        if (data.output_tps != null) {
          const el = byId("speedLatestTps");
          if (el) el.textContent = `${Number(data.output_tps).toFixed(1)} tok/s`;
        }
      }
      break;
    case "context_compacted": {
      closePreviousAssistantBlock();
      if (!data.mid_run) finishTurn();
      setEmptyState(false);
      const card = element("details", "compact-card");
      const summary = element("summary");
      const before = formatCompactTokens(data.before_tokens || 0);
      const after = formatCompactTokens(data.after_tokens || 0);
      const prefix = data.mid_run
        ? "任务中途已自动压缩早期上下文"
        : data.auto
          ? "已自动压缩历史上下文"
          : "已压缩历史上下文";
      summary.append(makeChevronIcon(), element("span", "", `${prefix} · ${before} → ${after} tok（查看交接摘要）`));
      const compactTime = makeTimeEl(data.ts || "");
      if (compactTime) summary.append(compactTime);
      const body = element("div", "compact-card-body", data.summary || "");
      card.append(summary, body);
      stream.append(card);
      // Remove recall buttons on messages prior to this compaction
      for (const btn of stream.querySelectorAll(".recall-msg-btn")) btn.remove();
      if (!replaying && data.context_status && modelState) {
        modelState.context_status = data.context_status;
        renderContextBoard(data.context_status);
      }
      followLatest();
      break;
    }
    case "thinking_delta":
      appendThinking(data.text);
      break;
    case "run_status":
      if (!replaying && data.message) {
        setRunStatus(data.message);
        setLiveActivity("retry", data.message, { resetTimer: true });
      }
      break;
    case "text_delta":
      if (data.ts && !assistant) assistantEntry(data.ts);
      bufferedText += data.text;
      if (replaying) renderMarkdown(data.html, !data.live_tail);
      else {
        if (runStatus.textContent !== "正在接收回复…") setRunStatus("正在接收回复…");
        if (typeof data.html === "string") renderMarkdown(data.html, false);
        else if (!textFrame) textFrame = requestAnimationFrame(flushText);
      }
      break;
    case "tool_call":
      showTool(data);
      break;
    case "assistant_image":
      showAssistantImage(data);
      break;
    case "tool_result": {
      const card = toolCards.get(data.id);
      if (card) {
        const exitCode = data.name === "run_command" ? /^Exit code: (-?\d+)/.exec(data.content)?.[1] : undefined;
        const timedOut = data.name === "run_command" && data.content.startsWith("Command timed out after ");
        const failed = data.is_error || timedOut || (exitCode !== undefined && exitCode !== "0");
        card.done = true;
        card.badge.className = "badge " + (failed ? "err" : "ok");
        card.badge.textContent = timedOut ? "超时" : exitCode !== undefined ? "退出码 " + exitCode : failed ? "失败" : "✓";
        card.body.textContent = data.content;
        card.body.hidden = false;
        if (card.group && card.itemState) {
          card.itemState.status = failed ? "failed" : "done";
          updateToolGroupSummary(card.group);
        }
      }
      if (!replaying) {
        const anyRunning = [...toolCards.values()].some(item => !item.done);
        if (!anyRunning) {
          liveTurn += 1;
          setRunStatus(`正在思考 · 第 ${liveTurn} 轮…`);
          setLiveActivity("thinking", `正在思考 · 第 ${liveTurn} 轮`, { resetTimer: true });
        }
      }
      followLatest();
      break;
    }
    case "approval_request":
      showApproval(data);
      break;
    case "run_complete": {
      const runIndex = completedRunCount++;
      addConversationUsage(data);
      renderMarkdown(data.preceding_html);
      if (assistant) {
        if (data.ts && !assistant.ts) {
          assistant.ts = data.ts;
          setEntryTime(assistant.article, data.ts);
        }
        collapseAssistantTurnProcess(assistant.article);
        const foot = assistant.article.querySelector(":scope > .entry-foot");
        const footActions = foot?.querySelector(".entry-foot-actions");
        if (foot) foot.hidden = false;
        if (footActions && !footActions.querySelector(".fork-turn-btn")) {
          const forkBtn = element("button", "button quiet copy-button icon-action-btn fork-turn-btn");
          forkBtn.type = "button";
          forkBtn.innerHTML = SVG_BRANCH;
          forkBtn.setAttribute("aria-label", "创建分支");
          forkBtn.title = "从此处创建分支会话（保留截至本轮的上下文）";
          forkBtn.onclick = () => requestSession({ type: "fork_session", id: sessionId, after_run: runIndex });
          footActions.append(forkBtn);
        }
        (foot || assistant.article).append(buildRunMeta(data));
      }
      finishTurn();
      clearApprovalAlert();
      if (!replaying) {
        canResume = false;
        requiredBudget = null;
        taskLimitReached = false;
        if (data.context_status && modelState) {
          modelState.context_status = data.context_status;
          renderContextBoard(data.context_status);
        }
        updateControls();
        renderChatDetails();
        setRunStatus("本轮已保存");
        if (data.sessions) {
          sessionId = data.id;
          renderSessions(data.sessions);
        }
        refreshFileReview();
        refreshTraceReview();
        refreshCacheReview();
        requestUnityStatus();
        if (!unityPanel.hidden) requestUnityWorklogPreview();
        if (queuedDraft && ready && !pending) {
          setTimeout(flushQueuedDraft, 0);
        }
      }
      followLatest();
      break;
    }
    case "run_stopped":
      clearApprovalAlert();
      restoreInterruptedRun(data);
      if (!replaying && data.context_status && modelState) {
        modelState.context_status = data.context_status;
        renderContextBoard(data.context_status);
      }
      if (!replaying) { refreshFileReview(); refreshTraceReview(); refreshCacheReview(); }
      if (data.steered) {
        running = true;
        setRunStatus("已中断当前思考，正在按纠偏方向执行…");
        updateControls();
      } else {
        setRunStatus(canResume ? "任务已暂停，断点已保存。" : "任务已停止。");
      }
      break;
    case "checkpoint_started":
      sessionId = data.id;
      if (submittedDraft || submittedFromQueue) {
        const fromComposer = submittedDraft;
        submittedDraft = false;
        submittedFromQueue = false;
        stream.querySelector(".run-notice")?.remove();
        if (data.replaced_message) {
          [...stream.querySelectorAll(".entry.user")].at(-1)?.remove();
          renderedUserMessageCount = Math.max(0, renderedUserMessageCount - 1);
        }
        if (data.message) handle(data.message);
        if (fromComposer) {
          selectedSkills.clear();
          renderChatSkills();
          draftAttachments = [];
          renderDraftAttachments();
          promptInput.value = "";
          resizeComposer();
        }
        updateControls();
        liveTurn = 1;
        setLiveActivity("thinking", "正在思考 · 第 1 轮", { resetTimer: true });
      }
      break;
    case "error":
      clearApprovalAlert();
      submittedDraft = false;
      submittedFromQueue = false;
      restoreInterruptedRun(data);
      if (!replaying) { refreshFileReview(); refreshTraceReview(); refreshCacheReview(); }
      showRunNotice(data);
      setRunStatus(pausedTaskStatus(data));
      followLatest();
      break;
  }
}

function restoreInterruptedRun(data) {
  if (data.transcript) {
    const draft = promptInput.value;
    canResume = Boolean(data.can_resume);
    requiredBudget = data.required_input_budget ?? null;
    taskLimitReached = Boolean(data.task_limit_reached);
    sessionId = data.id;
    showTranscript(data.transcript);
    promptInput.value = draft;
    resizeComposer();
    renderSessions(data.sessions);
  } else finishTurn();
}

function pausedTaskStatus(data) {
  const reason = data.pause_reason || data.error || "任务已暂停，可从断点继续。";
  if (data.task_limit_reached) return reason + " 调整任务用量上限后即可继续。";
  if (data.required_input_budget) return reason + " 可编辑任务，缩短输入或减少随消息附带的技能和附件。";
  return reason;
}

function showRunNotice(data) {
  stream.querySelector(".run-notice")?.remove();
  setEmptyState(false);
  const paused = data.can_resume && (data.task_limit_reached || data.required_input_budget);
  const title = data.connection_lost ? "连接中断"
    : data.task_limit_reached ? "达到任务用量上限"
    : data.required_input_budget ? "输入超出模型上下文预算"
    : data.can_resume ? "任务已中断" : "任务失败";
  const notice = element("section", "run-notice" + (paused ? " paused" : ""));
  const actions = element("div", "approval-actions");
  for (const [action, original] of [["resume", resumeRunBtn], ["edit", editTaskBtn], ["budget", adjustBudgetBtn]]) {
    const button = element("button", "button", original.textContent);
    button.type = "button";
    button.dataset.recovery = action;
    button.onclick = () => original.click();
    actions.append(button);
  }
  notice.append(element("div", "run-notice-title", title), element("p", "operation-note", pausedTaskStatus(data)), actions);
  stream.append(notice);
  updateControls();
  followLatest();
}

function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const agentQuery = modelState ? "?" + new URLSearchParams({agent: modelState.agent_id}) : "";
  ws = new WebSocket(proto + "://" + location.host + "/ws" + agentQuery);
  ws.onmessage = event => handle(JSON.parse(event.data));
  ws.onclose = () => {
    const interrupted = running;
    reopenId = sessionId || reopenId;
    ready = false;
    setReviewOpen(false);
    if (pending === "save_profile") setConfigStatus("连接中断，请重新保存。", true);
    if (pending === "delete_profile") setConfigStatus("连接中断，请重试删除。", true);
    if (pending === "update_permissions") setPermissionStatus("连接中断，请重新应用。", true);
    if (pending === "install_pool_skill" || pending === "update_pool_skill") setLocalStatus(skillPoolForm, "连接中断，请重试。");
    if (pending === "open_skill_directory") {
      setLocalStatus(directoryStatusScope, "连接中断，请重试。");
      directoryStatusScope = null;
    }
    if (pending === "compact_conversation") setCompactStatus("连接中断，压缩未完成，请重试。", true);
    if (pending === "save_agent_mcp") setLocalStatus(byId("agentMcpForm"), "连接中断，请重试。");
    else if (localDialogs[pending]?.open) setLocalStatus(localDialogs[pending], "连接中断，请重试。");
    pending = "";
    submittedDraft = false;
    budgetSettingsRequested = false;
    finishTurn();
    reconnectAttempts += 1;
    if (interrupted) showRunNotice({ connection_lost: true, error: "正在重新连接。连接恢复后可查看任务状态。" });
    setRunStatus(`连接中断，正在重连（第 ${reconnectAttempts} 次）…`);
    byId("connection").textContent = "重新连接";
    byId("connection").classList.remove("online");
    setTimeout(connect, Math.min(1500 * 2 ** Math.min(reconnectAttempts - 1, 5), 30000));
  };
}

function resizeComposer() {
  promptInput.style.height = "auto";
  promptInput.style.height = Math.min(promptInput.scrollHeight, 140) + "px";
}

function formatCompactTokens(value) {
  if (value >= 1_000_000) return (value / 1_000_000).toFixed(2) + "M";
  if (value >= 1_000) return (value / 1_000).toFixed(1) + "k";
  return String(value);
}

function buildRunMeta(data) {
  const meta = element("small", "meta");
  const parts = [`${data.turns} 轮调用`];
  if (typeof data.duration_ms === "number" && data.duration_ms > 0) {
    parts.push(`${(data.duration_ms / 1000).toFixed(1)} s`);
  }
  const hasTokens = Boolean(data.usage?.reported_calls || data.total_tokens);
  parts.push(hasTokens ? `${formatCompactTokens(data.total_tokens)} tok` : "未返回 Token");
  meta.append(element("span", "", parts.join(" · ")));

  const usage = data.usage;
  if (usage && usage.cache_reported_input_tokens > 0) {
    const cached = usage.cached_input_tokens ?? 0;
    const pct = Math.round((cached / usage.cache_reported_input_tokens) * 100);
    meta.append(element("span", "meta-cache", `缓存 ${pct}%`));
  }
  if (usage && hasTokens) {
    const fmt = v => Number(v || 0).toLocaleString("zh-CN");
    const tipParts = [`总计 ${fmt(data.total_tokens)}`, `输入 ${fmt(usage.input_tokens)}`, `输出 ${fmt(usage.output_tokens)}`];
    if (usage.cache_reported_input_tokens > 0) tipParts.push(`缓存读取 ${fmt(usage.cached_input_tokens ?? 0)}`);
    meta.title = tipParts.join(" · ");
  }
  return meta;
}

function renderQueuedDraft() {
  const bar = byId("queuedMessageBar");
  if (!queuedDraft) {
    bar.hidden = true;
    return;
  }
  const extras = [];
  if (queuedDraft.skills.length) extras.push(`${queuedDraft.skills.length} 个技能`);
  if (queuedDraft.attachments.length) extras.push(`${queuedDraft.attachments.length} 个附件`);
  const preview = queuedDraft.text.replace(/\s+/g, " ").trim() || "（仅附件消息）";
  byId("queuedMessageText").textContent = extras.length ? `${preview} [${extras.join(" · ")}]` : preview;
  bar.hidden = false;
}

function clearQueuedDraft() {
  if (!queuedDraft) return;
  queuedDraft = null;
  renderQueuedDraft();
}

function flushQueuedDraft() {
  if (!queuedDraft || !ready || running || pending) return;
  const draft = queuedDraft;
  queuedDraft = null;
  renderQueuedDraft();
  dispatchUserMessage(draft.text, draft.skills, draft.attachments, false);
}

function dispatchUserMessage(clean, skills, attachments, fromComposer = true) {
  if (!send({ type: "user_message", text: clean, skills, attachments, checkpoint_updates: true })) return false;
  setAttachmentStatus("");
  if (canResume) finishTurn();
  submittedDraft = fromComposer;
  submittedFromQueue = !fromComposer;
  running = true;
  liveTurn = 1;
  setRunStatus("正在思考 · 第 1 轮…");
  if (settings.open) setConfigStatus("本轮结束后可应用配置。");
  updateControls();
  scrollLatest();
  return true;
}

function sendMessage(text) {
  const clean = text.trim();
  const skills = [...selectedSkills];
  if ((!clean && !draftAttachments.length) || !ready || pending || attachmentRead) return;
  if (draftAttachments.some(attachment => imageTypes.has(attachment.media_type)) && !canSendImages()) {
    setAttachmentStatus("请切换到带「识图」标签的模型，或在模型设置中完成测试识图。", true);
    return;
  }
  const attachments = draftAttachments.map(({ name, media_type, data }) => ({ name, media_type, data }));
  if (running) {
    if (queuedDraft) {
      queuedDraft.text = [queuedDraft.text, clean].filter(Boolean).join("\n");
      for (const s of skills) if (!queuedDraft.skills.includes(s)) queuedDraft.skills.push(s);
      for (const a of attachments) if (queuedDraft.attachments.length < 4) queuedDraft.attachments.push(a);
    } else {
      queuedDraft = { text: clean, skills, attachments };
    }
    promptInput.value = "";
    selectedSkills.clear();
    draftAttachments = [];
    setAttachmentStatus("");
    renderChatSkills();
    renderDraftAttachments();
    resizeComposer();
    renderQueuedDraft();
    updateControls();
    return;
  }
  dispatchUserMessage(clean, skills, attachments, true);
}

function dispatchSteerMessage(clean, skills, attachments) {
  if ((!clean && !attachments.length) || !ready || pending) return false;
  if (!send({
    type: "steer_run",
    conversation_id: sessionId,
    text: clean,
    skills,
    attachments,
  })) return false;
  submittedFromQueue = true;
  setRunStatus("正在发送纠偏指令…");
  updateControls();
  return true;
}

byId("steerQueuedBtn").onclick = () => {
  if (!queuedDraft || !ready || pending) return;
  const draft = queuedDraft;
  queuedDraft = null;
  renderQueuedDraft();
  dispatchSteerMessage(draft.text, draft.skills, draft.attachments);
};

byId("editQueuedBtn").onclick = () => {
  if (!queuedDraft) return;
  const draft = queuedDraft;
  queuedDraft = null;
  renderQueuedDraft();
  promptInput.value = [draft.text, promptInput.value.trim()].filter(Boolean).join("\n");
  for (const s of draft.skills) selectedSkills.add(s);
  draftAttachments = draft.attachments.map(item => ({
    ...item,
    size: imageTypes.has(item.media_type)
      ? item.data.length * 3 / 4
      : new TextEncoder().encode(item.data).length,
  }));
  renderChatSkills();
  renderDraftAttachments();
  resizeComposer();
  updateControls();
  promptInput.focus();
};
byId("cancelQueuedBtn").onclick = () => {
  clearQueuedDraft();
  updateControls();
};

composer.onsubmit = event => {
  event.preventDefault();
  sendMessage(promptInput.value);
};
resumeRunBtn.onclick = () => {
  if (!canResume || !ready || running || pending || requiredBudget || taskLimitReached || !send({ type: "resume_run" })) return;
  stream.querySelector(".run-notice")?.remove();
  running = true;
  liveTurn = 1;
  setRunStatus("正在从断点继续…");
  setLiveActivity("thinking", "正在从断点继续思考…", { resetTimer: true });
  updateControls();
};
adjustBudgetBtn.onclick = () => {
  budgetSettingsRequested = true;
  requestSession({ type: "inspect_agent" });
};
editTaskBtn.onclick = () => {
  if (!lastTask) return;
  attachmentRead = null;
  promptInput.value = lastTask.text;
  draftAttachments = (lastTask.attachments ?? []).filter(item => typeof item.data === "string").map(item => ({
    ...item,
    size: imageTypes.has(item.media_type)
      ? item.data.length * 3 / 4 - (item.data.endsWith("==") ? 2 : item.data.endsWith("=") ? 1 : 0)
      : new TextEncoder().encode(item.data).length,
  }));
  setAttachmentStatus("");
  renderDraftAttachments();
  selectedSkills.clear();
  for (const skill of lastTask.skills ?? []) selectedSkills.add(skill);
  renderChatSkills();
  updateControls();
  resizeComposer();
  promptInput.focus();
};

function canSendImages() {
  return modelState?.profile_current && modelState.profiles
    .find(item => item.id === modelState.profile_id)?.vision_models?.includes(modelState.model);
}

function setAttachmentStatus(message, visionHint = false) {
  const status = byId("attachmentStatus");
  status.textContent = message;
  status.hidden = !message;
  status.dataset.visionHint = String(visionHint);
}

function renderDraftAttachments() {
  const chips = byId("attachmentChips");
  chips.replaceChildren();
  const draftImages = draftAttachments
    .filter(item => imageTypes.has(item.media_type))
    .map(item => ({
      url: "data:" + item.media_type + ";base64," + item.data,
      name: item.name,
      caption: item.name,
    }));
  let imgCursor = 0;
  for (const attachment of draftAttachments) {
    if (imageTypes.has(attachment.media_type)) {
      const currentIdx = imgCursor++;
      const card = element("div", "draft-image-card");
      const previewBtn = element("button", "draft-image-preview");
      previewBtn.type = "button";
      previewBtn.title = attachment.name + " · 点击预览";
      const thumb = element("img");
      thumb.src = "data:" + attachment.media_type + ";base64," + attachment.data;
      thumb.alt = attachment.name;
      previewBtn.append(thumb);
      previewBtn.onclick = () => openImageLightbox(draftImages, currentIdx);
      const removeBtn = element("button", "draft-image-remove", "×");
      removeBtn.type = "button";
      removeBtn.setAttribute("aria-label", "移除图片 " + attachment.name);
      removeBtn.title = "移除图片";
      removeBtn.onclick = () => {
        draftAttachments = draftAttachments.filter(item => item !== attachment);
        setAttachmentStatus("");
        renderDraftAttachments();
        updateControls();
      };
      card.append(previewBtn, removeBtn);
      chips.append(card);
    } else {
      const chip = element("span", "draft-file-chip");
      const nameEl = element("span", "draft-file-name", attachment.name);
      nameEl.title = attachment.name;
      const removeBtn = element("button", "draft-file-remove", "×");
      removeBtn.type = "button";
      removeBtn.setAttribute("aria-label", "移除附件 " + attachment.name);
      removeBtn.onclick = () => {
        draftAttachments = draftAttachments.filter(item => item !== attachment);
        setAttachmentStatus("");
        renderDraftAttachments();
        updateControls();
      };
      chip.append(nameEl, removeBtn);
      chips.append(chip);
    }
  }
  chips.hidden = !draftAttachments.length;
}

async function readAttachment(file) {
  const namedImage = new Map([["png", "image/png"], ["jpg", "image/jpeg"], ["jpeg", "image/jpeg"], ["webp", "image/webp"]]);
  const extension = file.name.split(".").at(-1).toLowerCase();
  const mediaType = imageTypes.has(file.type) ? file.type : namedImage.get(extension);
  if (mediaType) {
    const data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(",", 2)[1]);
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(file);
    });
    return { name: file.name, media_type: mediaType, size: file.size, data };
  }
  if (!file.type.startsWith("text/") && !/\.(txt|log|md|json|csv|ya?ml|xml|toml|ini|cs|shader|cginc|hlsl|asmdef|asmref|uxml|uss|py|js|mjs|cjs|ts|tsx|jsx|css|html?|sql|sh|ps1|bat|cmd|cfg|conf)$/i.test(file.name)) {
    throw new Error("「" + file.name + "」需要是 PNG、JPEG、WebP 或常见代码/UTF-8 文本文件。");
  }
  if (file.size > 64 * 1024) throw new Error("每个文本附件最多 64 KiB。");
  let data;
  try {
    data = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
  } catch {
    throw new Error("无法按 UTF-8 读取「" + file.name + "」。");
  }
  if (!data.trim() || data.includes("\0")) throw new Error("「" + file.name + "」需要是非空文本。");
  return { name: file.name, media_type: "text/plain", size: file.size, data };
}

async function addAttachments(files) {
  if (!files.length || attachBtn.disabled) return;
  if (draftAttachments.length + files.length > 4) {
    setAttachmentStatus("每条消息最多添加 4 个附件。");
    return;
  }
  if ([...draftAttachments, ...files].reduce((size, item) => size + item.size, 0) > attachmentLimit) {
    setAttachmentStatus("每条消息的附件合计最多 4 MiB。");
    return;
  }
  const read = Symbol();
  attachmentRead = read;
  setAttachmentStatus("正在读取附件…");
  updateControls();
  try {
    const attachments = await Promise.all(files.map(readAttachment));
    if (attachmentRead !== read) return;
    draftAttachments.push(...attachments);
    renderDraftAttachments();
    const needsVision = draftAttachments.some(item => imageTypes.has(item.media_type)) && !canSendImages();
    setAttachmentStatus(needsVision ? "发送图片需要选择通过「测试识图」的模型。" : "", needsVision);
  } catch (error) {
    if (attachmentRead === read) setAttachmentStatus(error.message || "无法读取附件。");
  } finally {
    if (attachmentRead === read) {
      attachmentRead = null;
      updateControls();
    }
  }
}

attachBtn.onclick = () => attachmentInput.click();
attachmentInput.onchange = () => {
  addAttachments([...attachmentInput.files]);
  attachmentInput.value = "";
};
composer.addEventListener("paste", event => {
  const files = [...(event.clipboardData?.files ?? [])].filter(file => file.type.startsWith("image/"));
  if (!files.length || attachBtn.disabled) return;
  event.preventDefault();
  addAttachments(files);
});
composer.addEventListener("dragover", event => {
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  composer.dataset.drop = String(!attachBtn.disabled);
  event.dataTransfer.dropEffect = attachBtn.disabled ? "none" : "copy";
});
composer.addEventListener("dragleave", event => {
  if (!composer.contains(event.relatedTarget)) delete composer.dataset.drop;
});
composer.addEventListener("drop", event => {
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  delete composer.dataset.drop;
  addAttachments([...event.dataTransfer.files]);
});
function positionSkillMenu() {
  const { top, bottom, left } = chatSkillSelect.getBoundingClientRect();
  const gap = 8;
  const above = top - 2 * gap;
  const below = window.innerHeight - bottom - 2 * gap;
  const openAbove = above >= Math.min(260, below);
  const menuWidth = Math.min(window.innerWidth - 2 * gap, 300);
  chatSkillMenu.style.width = menuWidth + "px";
  chatSkillMenu.style.maxHeight = Math.min(300, Math.max(120, openAbove ? above : below)) + "px";
  chatSkillMenu.style.left = Math.max(gap, Math.min(left, window.innerWidth - menuWidth - gap)) + "px";
  chatSkillMenu.style.top = openAbove ? "auto" : (bottom + gap) + "px";
  chatSkillMenu.style.bottom = openAbove ? (window.innerHeight - top + gap) + "px" : "auto";
}
chatSkillMenu.addEventListener("beforetoggle", event => {
  const open = event.newState === "open";
  chatSkillSelect.setAttribute("aria-expanded", String(open));
  if (open) positionSkillMenu();
});

function renderChatSkills() {
  const installed = modelState?.agent?.skills ?? [];
  const descriptions = modelState?.agent?.skill_descriptions ?? {};
  const maxSkills = modelState?.max_attached_skills ?? 5;
  for (const name of selectedSkills) {
    if (!installed.includes(name)) selectedSkills.delete(name);
  }
  const chips = byId("selectedSkillChips");
  chips.replaceChildren();
  for (const name of selectedSkills) {
    const chip = element("button", "button skill-chip", name + " ×");
    chip.type = "button";
    chip.setAttribute("aria-label", "移除技能 " + name);
    chip.onclick = () => {
      selectedSkills.delete(name);
      renderChatSkills();
      updateControls();
      promptInput.focus({ preventScroll: true });
    };
    chips.append(chip);
  }
  chips.hidden = !selectedSkills.size;
  chatSkillSelect.hidden = !modelState?.agent;
  chatSkillSelect.classList.toggle("has-selection", selectedSkills.size > 0);
  chatSkillSelect.title = installed.length
    ? (selectedSkills.size >= maxSkills
      ? `已选 ${selectedSkills.size} 个技能（已达上限）`
      : selectedSkills.size > 0
        ? `已选 ${selectedSkills.size} 个技能，点击管理`
        : "为此消息添加技能")
    : "暂无可用技能";
  chatSkillMenu.replaceChildren();
  for (const name of installed) {
    const picked = selectedSkills.has(name);
    const option = element("button", "button skill-option");
    option.type = "button";
    option.setAttribute("aria-pressed", String(picked));
    option.disabled = !picked && selectedSkills.size >= maxSkills;
    const copy = element("span", "skill-option-copy");
    copy.append(element("span", "skill-option-name", name));
    const desc = Object.hasOwn(descriptions, name) ? descriptions[name] : "";
    if (desc) copy.append(element("span", "skill-option-desc", desc));
    const check = element("span", "skill-option-check", picked ? "✓" : "");
    check.setAttribute("aria-hidden", "true");
    option.append(copy, check);
    option.onclick = () => {
      if (picked) selectedSkills.delete(name);
      else if (selectedSkills.size < maxSkills) selectedSkills.add(name);
      chatSkillMenu.hidePopover();
      renderChatSkills();
      updateControls();
      promptInput.focus({ preventScroll: true });
    };
    chatSkillMenu.append(option);
  }
}
promptInput.addEventListener("input", () => {
  resizeComposer();
  if (running) updateControls();
});
promptInput.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    sendMessage(promptInput.value);
  }
});
stopBtn.onclick = () => {
  if (running && !stopping && send({ type: "stop_run", conversation_id: sessionId })) {
    stopping = true;
    setRunStatus("正在停止本轮…");
    updateControls();
  }
};
newSessionBtn.onclick = () => requestSession({ type: "new_session" });
agentMenu.addEventListener("beforetoggle", event => {
  const open = event.newState === "open";
  agentSelect.setAttribute("aria-expanded", String(open));
  if (!open) return;
  const rect = agentSelect.getBoundingClientRect();
  agentMenu.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - 224)) + "px";
  agentMenu.style.top = (rect.bottom + 5) + "px";
  agentMenu.style.width = Math.max(rect.width, 210) + "px";
});
let selectedAgentPreset = "";
let autoSuggestedAgentName = "";
function suggestPresetAgentName(base) {
  const existing = new Set((modelState?.agents || []).map(item => String(item.name || "").toLowerCase()));
  if (!existing.has(base.toLowerCase())) return base;
  for (let i = 2; i < 100; i += 1) {
    const candidate = base + i;
    if (!existing.has(candidate.toLowerCase())) return candidate;
  }
  return base;
}
function setAgentPreset(preset) {
  selectedAgentPreset = preset === "unity" || preset === "blender" ? preset : "";
  const nameInput = byId("agentName");
  const presetHint = byId("agentPresetHint");
  for (const card of byId("agentPresetGroup").querySelectorAll("[data-agent-preset]")) {
    card.setAttribute("aria-checked", String(card.dataset.agentPreset === selectedAgentPreset));
  }
  if (selectedAgentPreset === "unity") {
    presetHint.textContent = "创建后自动安装 unity-development 技能、注册并授权 Unity MCP（31 个工具），并默认开启自动批准权限";
    presetHint.hidden = false;
    if (!nameInput.value.trim() || nameInput.value === autoSuggestedAgentName) {
      autoSuggestedAgentName = suggestPresetAgentName("UnityAgent");
      nameInput.value = autoSuggestedAgentName;
    }
  } else if (selectedAgentPreset === "blender") {
    presetHint.textContent = "创建后自动安装 blender-modeling 技能、注册并授权 Blender MCP（11 个工具），并默认开启自动批准权限";
    presetHint.hidden = false;
    if (!nameInput.value.trim() || nameInput.value === autoSuggestedAgentName) {
      autoSuggestedAgentName = suggestPresetAgentName("BlenderAgent");
      nameInput.value = autoSuggestedAgentName;
    }
  } else {
    presetHint.hidden = true;
    presetHint.textContent = "";
    if (autoSuggestedAgentName && nameInput.value === autoSuggestedAgentName) {
      nameInput.value = "";
      autoSuggestedAgentName = "";
    }
  }
}
for (const card of byId("agentPresetGroup").querySelectorAll("[data-agent-preset]")) {
  card.onclick = () => setAgentPreset(card.dataset.agentPreset);
}
createAgentBtn.onclick = () => {
  autoSuggestedAgentName = "";
  byId("agentName").value = "";
  setAgentPreset("");
  byId("agentParent").value = modelState.agent_parent;
  showLocalDialog(localDialogs.create_agent);
};
function syncWorkspaceAliasField(rawPath) {
  const row = byId("workspaceAliasRow");
  const aliasInput = byId("workspaceAliasInput");
  if (!row || !aliasInput) return;
  const trimmed = String(rawPath || "").trim();
  row.hidden = !trimmed;
  if (!trimmed) {
    aliasInput.value = "";
    aliasInput.placeholder = "留空则自动识别项目名";
    return;
  }
  const key = normalizeWorkspaceKeyClient(trimmed);
  const aliases = modelState?.workspace_aliases || {};
  aliasInput.value = aliases[key] || "";
  if (key && key === modelState?.workspace_key && modelState?.workspace_default_name) {
    aliasInput.placeholder = `留空使用默认：${modelState.workspace_default_name}`;
  } else {
    aliasInput.placeholder = "留空则自动识别项目名";
  }
}

function openWorkspaceDialog() {
  byId("workspaceInput").value = modelState.workspace;
  syncWorkspaceAliasField(modelState.workspace);
  showLocalDialog(localDialogs.set_workspace);
  updateControls();
}

function renderUnityPluginState() {
  const el = byId("unityPanelPluginState");
  if (!el) return;
  const labels = {
    up_to_date: "已是最新",
    update_available: "有新版本",
    not_installed: "未安装",
    conflict: "存在自定义修改",
  };
  el.textContent = labels[modelState?.unity_plugin_status] || "—";
}

function isCurrentUnityWorkspace() {
  return Boolean(
    modelState?.unity_available
    && modelState?.workspace
    && modelState?.unity_plugin_status
    && modelState.unity_plugin_status !== "not_unity"
  );
}

function renderUnityStatus(data) {
  if (!isCurrentUnityWorkspace() || !data || data.is_unity === false || (data.workspace && data.workspace !== modelState?.workspace)) {
    unityStatusPill.hidden = true;
    return;
  }
  unityStatusPill.hidden = false;
  unityStatusPill.classList.remove("ok", "warn", "err", "accent");
  const panelBadge = byId("unityPanelStateBadge");
  panelBadge.classList.remove("ok", "warn", "err", "accent");
  if (data.unity_version) byId("unityPanelVersion").textContent = data.unity_version;
  renderUnityPluginState();

  if (!data.connected) {
    unityStatusPill.textContent = "Unity 未连接";
    unityStatusPill.title = "未检测到已打开的 Unity 编辑器（点击打开右侧 Unity 工具面板）";
    panelBadge.textContent = "未连接";
    byId("unityPanelScene").textContent = "—";
    byId("unityPanelErrors").textContent = "—";
    return;
  }
  const sceneName = data.scene || "未命名场景";
  const sceneHint = data.scene ? ` · 场景 ${data.scene}` : "";
  byId("unityPanelScene").textContent = sceneName;
  byId("unityPanelErrors").textContent = `${data.compilation_errors || 0} 错 / ${data.compilation_warnings || 0} 警`;
  if (data.compiling || data.updating) {
    unityStatusPill.textContent = "Unity 编译中";
    unityStatusPill.classList.add("warn");
    unityStatusPill.title = `Unity 正在导入或编译脚本${sceneHint}`;
    panelBadge.textContent = "编译中";
    panelBadge.classList.add("warn");
  } else if (data.compilation_errors > 0) {
    unityStatusPill.textContent = `Unity · ${data.compilation_errors} 错`;
    unityStatusPill.classList.add("err");
    unityStatusPill.title = `Unity 当前有 ${data.compilation_errors} 个编译错误${sceneHint}`;
    panelBadge.textContent = `${data.compilation_errors} 个错误`;
    panelBadge.classList.add("err");
  } else if (data.playing) {
    unityStatusPill.textContent = "Unity 运行中";
    unityStatusPill.classList.add("accent");
    unityStatusPill.title = `Unity 正处于 Play Mode${sceneHint}`;
    panelBadge.textContent = "Play Mode";
    panelBadge.classList.add("accent");
  } else {
    unityStatusPill.textContent = "Unity 已连接";
    unityStatusPill.classList.add("ok");
    unityStatusPill.title = `Unity 编辑器已连接${sceneHint}（点击打开右侧 Unity 工具面板）`;
    panelBadge.textContent = "已连接";
    panelBadge.classList.add("ok");
  }
}

function renderUnityAuditResult(data) {
  const missingScripts = data.missing_script_count || 0;
  const missingRefs = data.missing_reference_count || 0;
  const totalIssues = missingScripts + missingRefs;
  const scopeSummary = `已扫描 ${data.scanned_scenes || 0} 场景 · ${data.scanned_prefabs || 0} Prefab · ${data.scanned_objects || 0} 对象`;
  const list = byId("unityAuditList");
  list.replaceChildren();
  if (totalIssues === 0) {
    setUnityPanelStatus("unityAuditSummary", `未发现缺失脚本或断链引用（${scopeSummary}）`, false);
    list.hidden = true;
    return;
  }
  setUnityPanelStatus("unityAuditSummary", `发现 ${missingScripts} 个缺失脚本、${missingRefs} 个断链引用（${scopeSummary}）`, true);
  for (const item of data.issues || []) {
    const li = element("li", "unity-result-item");
    const head = element("div", "unity-result-head");
    const isScript = item.kind === "missing_script";
    head.append(
      element("span", isScript ? "badge err" : "badge warn", isScript ? "缺失脚本" : "断链引用"),
      element("span", "unity-result-path", item.hierarchy_path || item.asset_path),
    );
    const where = item.field ? `${item.component}.${item.field}` : item.component;
    li.append(head, element("div", "unity-result-sub", `${item.asset_path} · ${where}`));
    list.append(li);
  }
  if (data.truncated) {
    const more = element("li", "unity-result-item");
    more.append(element("div", "unity-result-sub", "结果已截断，可在对话中让 Agent 按目录分段扫描。"));
    list.append(more);
  }
  list.hidden = false;
}

function renderUnityReferencesResult(data) {
  const list = byId("unityRefsList");
  list.replaceChildren();
  const count = data.reference_count || 0;
  if (count === 0) {
    setUnityPanelStatus("unityRefsSummary", `未在 ${data.folder || "Assets"} 中找到对 ${data.asset_path} 的引用（已扫 ${data.scanned_files || 0} 文件）。`, false);
    list.hidden = true;
    return;
  }
  setUnityPanelStatus("unityRefsSummary", `找到 ${count} 个引用文件（GUID ${String(data.guid || "").slice(0, 8)}…）`, false);
  for (const item of data.references || []) {
    const li = element("li", "unity-result-item");
    const head = element("div", "unity-result-head");
    head.append(
      element("span", "unity-result-path", item.path),
      element("span", "badge accent", `${item.occurrences} 处`),
    );
    li.append(head);
    if (item.sample_objects?.length) {
      li.append(element("div", "unity-result-sub", "涉及对象：" + item.sample_objects.join("、")));
    }
    list.append(li);
  }
  list.hidden = false;
}

function renderUnityWorklogPreview(data) {
  const list = byId("unityWorklogList");
  const empty = byId("unityWorklogEmpty");
  list.replaceChildren();
  const entries = data?.entries || [];
  empty.hidden = entries.length > 0;
  list.hidden = entries.length === 0;
  for (const [idx, entry] of entries.entries()) {
    const li = element("li", "unity-worklog-item");
    const details = element("details");
    if (idx === 0) details.open = true;
    details.append(
      element("summary", "", entry.heading || "改动记录"),
      element("div", "unity-worklog-body", entry.body || ""),
    );
    li.append(details);
    list.append(li);
  }
}

function requestUnityWorklogPreview() {
  if (!ready || !isCurrentUnityWorkspace()) return;
  send({ type: "unity_worklog_preview" });
}

function requestUnityStatus() {
  if (!ready || !isCurrentUnityWorkspace()) return;
  send({ type: "unity_status" });
}

function hasBlenderMcpGrant() {
  const grants = modelState?.agent?.mcp_tools;
  if (!grants) return false;
  const bId = modelState?.blender_mcp_id || blenderMcpId;
  if (bId && grants[bId]?.length) return true;
  return Object.values(grants).some(list => Array.isArray(list) && list.some(t => t.startsWith("blender_")));
}

function shouldShowBlenderUi() {
  if (!modelState?.blender_available) return false;
  if (hasBlenderMcpGrant() || blenderLiveConnected) return true;
  if (isCurrentUnityWorkspace() || modelState?.agent) return false;
  const status = modelState?.blender_plugin?.status;
  return Boolean(status && status !== "not_found");
}

function stopBlenderLaunchPoll() {
  if (blenderLaunchPollTimer) {
    clearInterval(blenderLaunchPollTimer);
    blenderLaunchPollTimer = 0;
  }
}

function startBlenderLaunchPoll() {
  stopBlenderLaunchPoll();
  let attempts = 0;
  blenderLaunchPollTimer = setInterval(() => {
    attempts += 1;
    if (blenderLiveConnected || attempts > 12) {
      stopBlenderLaunchPoll();
      return;
    }
    requestBlenderStatus();
  }, 2000);
}

function renderBlenderPluginInfo(plugin = modelState?.blender_plugin) {
  const pluginEl = byId("blenderPanelPluginState");
  const verEl = byId("blenderPanelVersion");
  if (!pluginEl) return;
  const labels = {
    up_to_date: "已是最新",
    update_available: "有新版本",
    not_installed: "未安装",
    not_found: "未检测到 Blender",
  };
  pluginEl.textContent = labels[plugin?.status] || "—";
  if (verEl && (!verEl.textContent || verEl.textContent === "—") && plugin?.primary_version) {
    verEl.textContent = plugin.primary_version;
  }
  const exeInput = byId("blenderExeInput");
  if (exeInput && !exeInput.value && plugin?.primary_executable) {
    exeInput.placeholder = plugin.primary_executable;
  }
}

function renderBlenderStatus(data) {
  if (data?.plugin && modelState) modelState.blender_plugin = data.plugin;
  const wasConnected = blenderLiveConnected;
  blenderLiveConnected = Boolean(data?.connected);
  if (blenderLiveConnected && !wasConnected && blenderLaunchPollTimer) {
    stopBlenderLaunchPoll();
    setBlenderActionStatus(`Blender ${data.blender_version || ""} 已连接`, false);
  }
  renderBlenderPluginInfo(data?.plugin || modelState?.blender_plugin);
  const visible = shouldShowBlenderUi();
  blenderStatusPill.hidden = !visible;
  const launchBtn = byId("launchBlenderBtn");
  if (launchBtn) launchBtn.hidden = blenderLiveConnected;
  if (!visible) return;

  blenderStatusPill.classList.remove("ok", "warn", "err", "accent");
  const panelBadge = byId("blenderPanelStateBadge");
  panelBadge.classList.remove("ok", "warn", "err", "accent");

  if (!data?.connected) {
    const installed = modelState?.blender_plugin?.status === "up_to_date" || modelState?.blender_plugin?.status === "update_available";
    blenderStatusPill.textContent = installed ? "Blender 待启动" : "Blender 未装插件";
    blenderStatusPill.title = installed
      ? "Blender 尚未运行，点击打开面板可一键启动（平时不建模无需常驻）"
      : "已检测到本机 Blender，点击打开面板一键安装插件";
    panelBadge.textContent = installed ? "待启动" : "待安装";
    if (!installed) {
      blenderStatusPill.classList.add("warn");
      panelBadge.classList.add("warn");
    }
    byId("blenderPanelFile").textContent = "—";
    byId("blenderPanelMeshes").textContent = "—";
    if (modelState?.blender_plugin?.primary_version) {
      byId("blenderPanelVersion").textContent = modelState.blender_plugin.primary_version;
    }
    return;
  }

  const ver = data.blender_version || modelState?.blender_plugin?.primary_version || "";
  if (ver) byId("blenderPanelVersion").textContent = ver;
  const rawPath = String(data.filepath || "");
  const fileName = rawPath ? rawPath.replace(/\\/g, "/").split("/").pop() : "未保存工程";
  byId("blenderPanelFile").textContent = data.is_dirty ? `${fileName} *` : fileName;
  const tris = Number(data.total_triangles || 0);
  const trisText = tris >= 1000 ? `${(tris / 1000).toFixed(1)}k 面` : `${tris} 面`;
  byId("blenderPanelMeshes").textContent = `${data.mesh_count || 0} 网格 · ${trisText}`;
  blenderStatusPill.textContent = "Blender 已连接";
  blenderStatusPill.classList.add("ok");
  blenderStatusPill.title = `Blender ${ver} 已连接 · ${fileName}（点击打开右侧 Blender 工具面板）`;
  panelBadge.textContent = "已连接";
  panelBadge.classList.add("ok");
}

function renderBlenderAuditResult(data) {
  const list = byId("blenderAuditList");
  list.replaceChildren();
  const errors = Number(data.error_count || 0);
  const warnings = Number(data.warning_count || 0);
  const scanned = Number(data.scanned_meshes || 0);
  const tris = Number(data.total_triangles || 0);
  if (errors === 0 && warnings === 0) {
    setUnityPanelStatus("blenderAuditSummary", `全部通过（${scanned} 网格 · ${tris.toLocaleString()} 三角面）`, false);
    list.hidden = true;
    return;
  }
  setUnityPanelStatus(
    "blenderAuditSummary",
    `发现 ${errors} 项错误、${warnings} 项提醒（${scanned} 网格 · ${tris.toLocaleString()} 三角面）`,
    errors > 0,
  );
  for (const item of data.issues || []) {
    const li = element("li", "unity-result-item");
    const head = element("div", "unity-result-head");
    const sev = item.severity || "warn";
    const badgeCls = sev === "error" ? "badge err" : sev === "info" ? "badge accent" : "badge warn";
    const badgeText = sev === "error" ? "错误" : sev === "info" ? "提示" : "提醒";
    head.append(
      element("span", badgeCls, badgeText),
      element("span", "unity-result-path", item.object || "场景"),
    );
    li.append(head, element("div", "unity-result-sub", item.detail || item.code || ""));
    list.append(li);
  }
  list.hidden = false;
}

function requestBlenderStatus() {
  if (!ready || !modelState?.blender_available) return;
  send({ type: "blender_status" });
}

function syncBlenderStatusPill() {
  renderStarters();
  renderBlenderPluginInfo();
  if (!shouldShowBlenderUi()) {
    blenderStatusPill.hidden = true;
    if (!blenderPanel.hidden) setBlenderPanelOpen(false);
    // Still probe once silently in case Blender is already running
    requestBlenderStatus();
    return;
  }
  requestBlenderStatus();
}

const DEFAULT_STARTERS = [
  {
    title: "了解项目结构",
    desc: "浏览目录，找出主要模块",
    prompt: "帮我看看当前工作区有哪些文件，简单介绍一下项目结构",
  },
  {
    title: "梳理项目路线",
    desc: "总结目标、阶段和待办事项",
    prompt: "帮我梳理当前工作区已有的项目说明，列出目标、进度和待办。如果看不出来，告诉我还需要哪些信息。",
  },
  {
    title: "检查代码问题",
    desc: "定位风险，说明修复思路",
    prompt: "请检查当前工作区中的代码，指出最值得优先修复的问题，并先解释你的判断依据",
  },
];

const UNITY_STARTERS = [
  {
    title: "体检缺失脚本与断链",
    desc: "扫描场景和 Prefab 的 Missing Script 与丢失引用",
    prompt: "请只读扫描当前 Unity 场景和 Assets 下的 Prefab，检查有没有 Missing Script 或断链引用，按优先级汇总清单并给出修复建议（不要擅自删除或修改）。",
  },
  {
    title: "排查 Unity 报错",
    desc: "读取 Console 错误并定位对应脚本",
    prompt: "请查看当前 Unity Console 中的编译或运行错误，结合相关 C# 脚本分析根因并给出修复方案。",
  },
  {
    title: "了解 Unity 项目结构",
    desc: "查看版本、已打开场景、核心脚本与包依赖",
    prompt: "请梳理当前 Unity 项目的版本、已打开场景、主要脚本目录和关键包依赖。",
  },
];

const BLENDER_STARTERS = [
  {
    title: "生成硬表面 3D 道具",
    desc: "编写建模脚本、配置 PBR 材质并渲染四视角自检",
    prompt: "请在 Blender 中生成一个精细的中世纪木桶道具（含弧形木板、上下铁箍、铆钉和分层 PBR 材质），完成后渲染四视角图供我核对。",
  },
  {
    title: "体检当前场景网格",
    desc: "检查未应用缩放、法线倒置、N-gon 与 UV 缺失",
    prompt: "请先查看当前 Blender 场景信息并执行网格健康体检，列出所有缩放、法线、N-gon、UV 和面数问题，并给出修复建议。",
  },
  {
    title: "规范化并导出 Unity FBX",
    desc: "应用变换、对齐底部中心原点并导出游戏引擎可用资产",
    prompt: "请检查当前 Blender 场景中的网格，自动修复变换、法线、底部中心原点与 UV，然后以 Unity 坐标规范导出 FBX 文件。",
  },
];

function renderStarters() {
  const buttons = document.querySelectorAll(".starter-list .starter");
  const presets = isCurrentUnityWorkspace()
    ? UNITY_STARTERS
    : (hasBlenderMcpGrant() ? BLENDER_STARTERS : DEFAULT_STARTERS);
  buttons.forEach((button, index) => {
    const preset = presets[index];
    if (!preset) return;
    button.dataset.prompt = preset.prompt;
    const titleEl = button.querySelector(".starter-copy strong");
    const descEl = button.querySelector(".starter-copy small");
    if (titleEl) titleEl.textContent = preset.title;
    if (descEl) descEl.textContent = preset.desc;
  });
}

function syncUnityStatusPill() {
  renderStarters();
  renderUnityPluginState();
  if (!isCurrentUnityWorkspace()) {
    unityStatusPill.hidden = true;
    if (!unityPanel.hidden) setUnityPanelOpen(false);
    return;
  }
  requestUnityStatus();
  if (!unityPanel.hidden) requestUnityWorklogPreview();
}

workspaceButton.onclick = openWorkspaceDialog;
unityStatusPill.onclick = () => setUnityPanelOpen(unityPanel.hidden);
unityUpdateBadge.onclick = () => setUnityPanelOpen(true);
blenderStatusPill.onclick = () => setBlenderPanelOpen(blenderPanel.hidden);
setInterval(() => {
  if (!document.hidden && ready && isCurrentUnityWorkspace()) requestUnityStatus();
  if (!document.hidden && ready && (shouldShowBlenderUi() || modelState?.blender_available)) requestBlenderStatus();
}, 12000);
byId("workspaceInput").addEventListener("input", () => {
  syncWorkspaceAliasField(byId("workspaceInput").value);
  setLocalStatus(localDialogs.set_workspace, "");
  updateControls();
});
byId("openUnityWorklogBtn").onclick = () => requestSession({ type: "open_unity_worklog" });
byId("auditUnityMissingBtn").onclick = () => requestSession({
  type: "audit_unity_missing",
  scope: byId("unityAuditScope").value || "all",
});
byId("unityRefAssetInput").addEventListener("input", updateControls);
byId("unityRefsForm").onsubmit = event => {
  event.preventDefault();
  const assetPath = byId("unityRefAssetInput").value.trim();
  if (!assetPath) return;
  requestSession({ type: "find_unity_references", asset_path: assetPath });
};
byId("checkUnityConnectionBtn").onclick = () => requestSession({ type: "check_unity_connection" });
byId("refreshUnityBtn").onclick = () => requestSession({ type: "refresh_unity_assets" });
byId("installUnityPluginBtn").onclick = () => requestSession({
  type: "install_unity_plugin", enable_tools: Boolean(modelState?.agent),
});
byId("launchBlenderBtn").onclick = () => requestSession({
  type: "launch_blender",
  custom_exe: byId("blenderExeInput")?.value?.trim() || "",
});
byId("checkBlenderConnectionBtn").onclick = () => requestSession({ type: "check_blender_connection" });
byId("installBlenderPluginBtn").onclick = () => requestSession({
  type: "install_blender_plugin",
  custom_exe: byId("blenderExeInput")?.value?.trim() || "",
  enable_tools: Boolean(modelState?.agent),
});
byId("auditBlenderMeshBtn").onclick = () => requestSession({
  type: "audit_blender_mesh",
  max_triangles: Number(byId("blenderAuditMaxTris")?.value || 50000),
});
agentSettingsBtn.onclick = () => requestSession({ type: "inspect_agent" });
function showAgentSettings(openBudget = false) {
  const agent = modelState.agent;
  byId("agentOverviewName").textContent = agent.name;
  byId("agentRenameInput").value = agent.name;
  byId("agentFolder").textContent = agent.folder;
  byId("agentSessionCount").textContent = modelState.sessions.length;
  byId("agentMemoryDirectory").textContent = agent.memory_directory;
  byId("agentInstructions").value = agent.instructions;
  byId("agentMemory").value = agent.memory;
  editingMemoryId = null;
  memorySearchInput.value = "";
  memorySearchClear.hidden = true;
  newMemoryInput.value = "";
  renderAgentMemoryEntries(agent.memory_entries || [], "", (agent.memory_entries || []).length);
  byId("agentReadFiles").checked = agent.permissions.read_files;
  byId("agentWriteFiles").value = agent.permissions.write_files;
  byId("agentShell").value = agent.permissions.shell;
  byId("agentUnityEdits").value = agent.permissions.unity_edits || "ask";
  byId("agentBlenderEdits").value = agent.permissions.blender_edits || "ask";
  agentTaskLimitMode.value = agent.task_token_limit == null ? "unlimited" : "limited";
  agentTaskLimit.value = agent.task_token_limit ?? "";
  updateTaskLimitField();
  renderAgentSkills(agent.skills);
  agentMcpLoaded = false;
  setLocalStatus(byId("agentMcpForm"), "");
  const modelSelect = byId("agentDefaultModel");
  modelSelect.replaceChildren();
  addOption(modelSelect, "global", "使用全局默认模型");
  for (const profile of modelState.profiles) {
    for (const model of profile.models) addOption(modelSelect, JSON.stringify([profile.id, model]), profile.name + " · " + model);
  }
  if (agent.default_profile_id) modelSelect.value = JSON.stringify([agent.default_profile_id, agent.default_model]);
  if (!modelSelect.value) modelSelect.value = "global";
  const tab = byId(openBudget ? "agentRuntimeTab" : "agentOverviewTab");
  selectSettingsTab(tab);
  showLocalDialog(agentSettings);
  (openBudget ? agentTaskLimitMode : tab).focus();
}

function updateTaskLimitField() {
  const limited = agentTaskLimitMode.value === "limited";
  byId("agentTaskLimitRow").hidden = !limited;
  agentTaskLimit.disabled = !limited;
}
agentTaskLimitMode.onchange = updateTaskLimitField;
function skillRow(name, description) {
  const item = element("li");
  const copy = element("div", "skill-list-copy");
  copy.append(element("div", "", name), element("p", "settings-hint", description || "暂无描述"));
  item.append(copy);
  return item;
}
function renderSkillPool(skills, descriptions = {}, updates = {}) {
  const list = byId("skillPoolList");
  list.replaceChildren();
  const updateMap = updates || {};
  for (const name of skills) {
    const item = skillRow(name, Object.hasOwn(descriptions, name) ? descriptions[name] : "");
    if (Object.hasOwn(updateMap, name)) {
      const actions = element("div", "skill-list-actions");
      actions.append(element("span", "skill-update-pill", "内置有新版"));
      const updateBtn = element("button", "button", "更新");
      updateBtn.type = "button";
      updateBtn.dataset.poolSkillUpdate = name;
      updateBtn.setAttribute("aria-label", "更新技能池中的 " + name);
      updateBtn.onclick = () => requestSession({ type: "update_pool_skill", name });
      actions.append(updateBtn);
      item.append(actions);
    }
    list.append(item);
  }
  list.hidden = skills.length === 0;
  byId("skillPoolEmpty").hidden = skills.length > 0;
  byId("skillPoolTab")?.classList.toggle("has-update", Object.keys(updateMap).length > 0);
}
function renderAgentSkills(skills) {
  const list = byId("agentSkills");
  const focusedSkill = document.activeElement?.dataset.skillAction;
  list.replaceChildren();
  const pool = modelState.skill_pool;
  const installed = new Map(skills.map(name => [name.toLowerCase(), name]));
  const poolNames = new Set(pool.map(name => name.toLowerCase()));
  const names = [...pool, ...skills.filter(name => !poolNames.has(name.toLowerCase()))];
  const localDescriptions = modelState.agent.skill_descriptions ?? {};
  const poolDescriptions = modelState.skill_pool_descriptions ?? {};
  const skillUpdates = modelState.agent.skill_updates ?? {};
  for (const name of names) {
    const localName = installed.get(name.toLowerCase());
    const description = localName && Object.hasOwn(localDescriptions, localName) ? localDescriptions[localName]
      : Object.hasOwn(poolDescriptions, name) ? poolDescriptions[name] : "";
    const item = skillRow(name, description);
    const actions = element("div", "skill-list-actions");
    const button = element("button", localName ? "button quiet skill-remove-button" : "button", localName ? "删除" : "安装");
    button.type = "button";
    button.dataset.skillAction = name;
    button.setAttribute("aria-label", button.textContent + "技能 " + name);
    if (localName) {
      const updateKind = Object.hasOwn(skillUpdates, localName) ? skillUpdates[localName] : "";
      if (updateKind) {
        actions.append(element("span", "skill-update-pill", updateKind === "builtin" ? "内置有新版" : "技能池有新版"));
        const updateBtn = element("button", "button", "更新");
        updateBtn.type = "button";
        updateBtn.dataset.skillAction = name;
        updateBtn.setAttribute("aria-label", "更新技能 " + localName);
        updateBtn.onclick = () => requestSession({ type: "update_agent_skill", name: localName });
        actions.append(updateBtn);
      } else {
        actions.append(element("span", "settings-hint", "已安装"));
      }
      button.setAttribute("aria-haspopup", "dialog");
      button.onclick = () => {
        removeSkillForm.dataset.skill = localName;
        byId("removeSkillHint").textContent = "删除当前 Agent 中的「" + localName + "」及其文件？";
        removeSkillDialog.showModal();
      };
    } else {
      button.onclick = () => requestSession({ type: "import_agent_skill", name });
    }
    actions.append(button);
    item.append(actions);
    list.append(item);
    if (name === focusedSkill) {
      item.tabIndex = -1;
      item.focus({ preventScroll: true });
    }
  }
  list.hidden = !names.length;
  byId("agentSkillsEmpty").hidden = Boolean(names.length);
  byId("agentSkillsTab")?.classList.toggle("has-update", Object.keys(skillUpdates).length > 0);
  updateControls();
  byId("agentMemoryHint").textContent = skills.includes("agent-memory")
    ? "你可以说「请记住……」。Agent 也会主动判断哪些约定值得留存。写入沿用当前会话的权限，你也可以在这里编辑。"
    : "此 Agent 的各会话都可参考这里的内容。你可以直接编辑，或从技能池导入长期记忆技能。";
}
removeSkillForm.onsubmit = event => {
  event.preventDefault();
  const name = removeSkillForm.dataset.skill;
  removeSkillDialog.close();
  requestSession({ type: "remove_agent_skill", name });
};
byId("createAgentForm").onsubmit = event => {
  event.preventDefault();
  requestSession({
    type: "create_agent",
    name: byId("agentName").value,
    parent: byId("agentParent").value,
    preset: selectedAgentPreset,
  });
};
byId("workspaceForm").onsubmit = event => {
  event.preventDefault();
  const ws = byId("workspaceInput").value.trim();
  const payload = { type: "set_workspace", workspace: ws };
  if (ws) payload.alias = byId("workspaceAliasInput").value.trim();
  requestSession(payload);
};
byId("agentRenameForm").onsubmit = event => {
  event.preventDefault();
  requestSession({ type: "rename_agent", name: byId("agentRenameInput").value });
};
byId("removeAgentKeepBtn").onclick = () => {
  if (!modelState?.agent) return;
  removeAgentForm.dataset.deleteFiles = "false";
  byId("removeAgentTitle").textContent = "从应用移除 Agent";
  byId("removeAgentHint").textContent = `确定从应用中移除「${modelState.agent.name}」吗？磁盘上的文件夹和历史数据会完整保留。`;
  byId("removeAgentPath").textContent = modelState.agent.folder;
  const btn = byId("confirmRemoveAgentBtn");
  btn.textContent = "确认移除";
  btn.classList.remove("skill-remove-button");
  removeAgentDialog.showModal();
};
byId("removeAgentDeleteBtn").onclick = () => {
  if (!modelState?.agent) return;
  removeAgentForm.dataset.deleteFiles = "true";
  byId("removeAgentTitle").textContent = "彻底删除 Agent 及磁盘文件";
  byId("removeAgentHint").textContent = `确定永久删除「${modelState.agent.name}」及其目录内的全部会话、记忆和技能文件？此操作不可恢复。`;
  byId("removeAgentPath").textContent = modelState.agent.folder;
  const btn = byId("confirmRemoveAgentBtn");
  btn.textContent = "永久删除";
  btn.classList.add("skill-remove-button");
  removeAgentDialog.showModal();
};
removeAgentForm.onsubmit = event => {
  event.preventDefault();
  const delete_files = removeAgentForm.dataset.deleteFiles === "true";
  removeAgentDialog.close();
  requestSession({ type: "remove_agent", delete_files });
};
let railAnimTimer = 0;
toggleRailBtn.onclick = () => {
  clearTimeout(railAnimTimer);
  document.body.classList.add("rail-animating");
  const collapsed = document.body.classList.toggle("rail-collapsed");
  toggleRailBtn.setAttribute("aria-expanded", String(!collapsed));
  toggleRailBtn.setAttribute("aria-label", collapsed ? "展开侧栏" : "收起侧栏");
  railAnimTimer = setTimeout(() => document.body.classList.remove("rail-animating"), 190);
};
function setupPaneResizer({ handle, cssVar, storageKey, legacyStorageKey = "", min, maxFn, getWidth, deltaSign = 1 }) {
  if (!handle) return;
  const apply = value => {
    const clamped = Math.round(Math.min(maxFn(), Math.max(min, value)));
    document.documentElement.style.setProperty(cssVar, `${clamped}px`);
    try { localStorage.setItem(storageKey, String(clamped)); } catch {}
  };
  const reset = () => {
    const anchor = captureChatScrollAnchor();
    resizingPane = true;
    document.documentElement.style.removeProperty(cssVar);
    try {
      localStorage.removeItem(storageKey);
      if (legacyStorageKey) localStorage.removeItem(legacyStorageKey);
    } catch {}
    restoreChatScrollAnchor(anchor);
    resizingPane = false;
  };
  try {
    const rawSaved = localStorage.getItem(storageKey) ?? (legacyStorageKey ? localStorage.getItem(legacyStorageKey) : null);
    const saved = Number(rawSaved);
    if (rawSaved !== null && Number.isFinite(saved) && saved >= min) apply(saved);
  } catch {}

  let startX = 0;
  let startWidth = 0;
  let dragging = false;
  let dragAnchor = null;
  let pendingClientX = null;
  let dragRaf = 0;

  handle.addEventListener("pointerdown", event => {
    if (event.button !== 0) return;
    event.preventDefault();
    dragging = true;
    resizingPane = true;
    dragAnchor = captureChatScrollAnchor();
    startX = event.clientX;
    startWidth = getWidth();
    handle.classList.add("active");
    document.body.classList.add("resizing");
    handle.setPointerCapture(event.pointerId);
  });
  handle.addEventListener("pointermove", event => {
    if (!dragging) return;
    pendingClientX = event.clientX;
    if (dragRaf) return;
    dragRaf = requestAnimationFrame(() => {
      dragRaf = 0;
      if (!dragging || pendingClientX == null) return;
      apply(startWidth + (pendingClientX - startX) * deltaSign);
      restoreChatScrollAnchor(dragAnchor);
    });
  });
  const finish = event => {
    if (!dragging) return;
    if (dragRaf) {
      cancelAnimationFrame(dragRaf);
      dragRaf = 0;
    }
    if (pendingClientX != null) {
      apply(startWidth + (pendingClientX - startX) * deltaSign);
      pendingClientX = null;
    }
    dragging = false;
    restoreChatScrollAnchor(dragAnchor);
    dragAnchor = null;
    resizingPane = false;
    handle.classList.remove("active");
    document.body.classList.remove("resizing");
    if (event?.pointerId != null && handle.hasPointerCapture(event.pointerId)) {
      handle.releasePointerCapture(event.pointerId);
    }
  };
  handle.addEventListener("pointerup", finish);
  handle.addEventListener("pointercancel", finish);
  handle.addEventListener("dblclick", reset);
  handle.addEventListener("keydown", event => {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const anchor = captureChatScrollAnchor();
      resizingPane = true;
      const step = event.key === "ArrowRight" ? 20 : -20;
      apply(getWidth() + step * deltaSign);
      restoreChatScrollAnchor(anchor);
      resizingPane = false;
    } else if (event.key === "Home") {
      event.preventDefault();
      reset();
    }
  });
}

setupPaneResizer({
  handle: byId("railResizer"),
  cssVar: "--rail-width",
  storageKey: "gamedevharness.railWidth",
  legacyStorageKey: "harnesswk.railWidth",
  min: 176,
  maxFn: () => {
    const inspectorWidth = inspector.hidden ? 0 : inspector.getBoundingClientRect().width;
    return Math.min(440, Math.max(176, Math.floor(window.innerWidth - inspectorWidth - 380)));
  },
  getWidth: () => document.querySelector(".rail").getBoundingClientRect().width,
  deltaSign: 1,
});
setupPaneResizer({
  handle: byId("inspectorResizer"),
  cssVar: "--inspector-width",
  storageKey: "gamedevharness.inspectorWidth",
  legacyStorageKey: "harnesswk.inspectorWidth",
  min: 280,
  maxFn: () => Math.min(760, Math.max(280, Math.floor(workspaceBody.getBoundingClientRect().width - 380))),
  getWidth: () => inspector.getBoundingClientRect().width,
  deltaSign: -1,
});
// permissionPill uses popovertarget="permissionMenu" wired above.
sessionSearchInput.addEventListener("input", () => {
  clearTimeout(sessionSearchTimer);
  const query = sessionSearchInput.value;
  if (!query.trim()) {
    renderSessions(sessions, false);
    return;
  }
  sessionSearchTimer = setTimeout(() => {
    const request_id = ++sessionSearchRequestId;
    send({ type: "search_sessions", query, request_id });
  }, 160);
});
byId("agentModelForm").onsubmit = event => {
  event.preventDefault();
  const model = byId("agentDefaultModel").value;
  requestSession({ type: "save_agent", default: model === "global" ? model : JSON.parse(model) });
};
byId("agentRuntimeForm").onsubmit = event => {
  event.preventDefault();
  requestSession({
    type: "save_agent", task_token_limit: agentTaskLimit.disabled ? null : agentTaskLimit.valueAsNumber,
    permissions: {
      read_files: byId("agentReadFiles").checked,
      write_files: byId("agentWriteFiles").value,
      shell: byId("agentShell").value,
      unity_edits: byId("agentUnityEdits").value,
      blender_edits: byId("agentBlenderEdits").value,
    },
  });
};
for (const [form, field, input] of [
  ["agentInstructionsForm", "instructions", "agentInstructions"],
  ["agentMemoryForm", "memory", "agentMemory"],
]) {
  byId(form).onsubmit = event => {
    event.preventDefault();
    requestSession({ type: "save_agent", [field]: byId(input).value });
  };
}

function requestMemorySearch(query) {
  const q = String(query ?? "");
  memorySearchClear.hidden = !q.trim();
  if (!q.trim()) {
    const all = modelState?.agent?.memory_entries || [];
    renderAgentMemoryEntries(all, "", all.length);
    return;
  }
  const request_id = ++memorySearchRequestId;
  send({ type: "search_memory", query: q, request_id });
}

function renderAgentMemoryEntries(entries, query = "", total = entries.length) {
  memoryEntriesList.replaceChildren();
  const q = String(query || "").trim();
  const sourceLabels = { agent: "Agent 记录", manual: "手动添加", imported: "文件导入" };
  const list = q ? entries : [...entries].reverse();

  if (!list.length) {
    memoryListStatus.textContent = q
      ? `未找到与「${q}」相关的记忆（共 ${total} 条）。`
      : "暂无长期记忆条目。可在上方添加，或在对话中让 Agent 记住重要约定。";
    memoryEntriesList.hidden = true;
    return;
  }
  memoryEntriesList.hidden = false;
  memoryListStatus.textContent = q
    ? `找到 ${list.length} 条与「${q}」相关的记忆（按相关性排序，共 ${total} 条）。`
    : `共 ${list.length} 条长期记忆。`;

  for (const entry of list) {
    const li = element("li", "memory-item");
    if (editingMemoryId === entry.id) {
      const row = element("div", "memory-edit-row");
      const input = element("input");
      input.type = "text";
      input.maxLength = 500;
      input.value = entry.text;
      const saveBtn = element("button", "button primary sm", "保存");
      saveBtn.type = "button";
      const cancelBtn = element("button", "button quiet sm", "取消");
      cancelBtn.type = "button";
      saveBtn.onclick = () => requestSession({ type: "update_memory_entry", id: entry.id, text: input.value });
      cancelBtn.onclick = () => {
        editingMemoryId = null;
        renderAgentMemoryEntries(entries, query, total);
      };
      input.addEventListener("keydown", ev => {
        if (ev.key === "Enter") { ev.preventDefault(); saveBtn.click(); }
        if (ev.key === "Escape") { ev.preventDefault(); cancelBtn.click(); }
      });
      row.append(input, saveBtn, cancelBtn);
      li.append(row);
    } else {
      li.append(element("div", "memory-item-text", entry.text));
    }

    const foot = element("div", "memory-item-foot");
    const sourceTone = entry.source === "agent" ? "ok" : "neutral";
    foot.append(element("span", `badge ${sourceTone}`, sourceLabels[entry.source] || entry.source));
    if (entry.session_title) {
      foot.append(element("span", "", `来自：${entry.session_title}`));
    }
    if (entry.updated_at) {
      const parsed = new Date(entry.updated_at);
      if (!Number.isNaN(parsed.getTime())) foot.append(element("span", "", dateFormat.format(parsed)));
    }
    if (q && typeof entry.score === "number") {
      foot.append(element("span", "badge accent", `相关度 ${Math.round(entry.score * 100)}%`));
    }

    if (editingMemoryId !== entry.id) {
      const actions = element("div", "memory-item-actions");
      const editBtn = element("button", "button quiet sm", "编辑");
      editBtn.type = "button";
      editBtn.disabled = sendBtn.disabled;
      editBtn.onclick = () => {
        editingMemoryId = entry.id;
        renderAgentMemoryEntries(entries, query, total);
      };
      const delBtn = element("button", "button quiet danger sm", "删除");
      delBtn.type = "button";
      delBtn.disabled = sendBtn.disabled;
      delBtn.onclick = () => requestSession({ type: "delete_memory_entry", id: entry.id });
      actions.append(editBtn, delBtn);
      foot.append(actions);
    }
    li.append(foot);
    memoryEntriesList.append(li);
  }
}

byId("addMemoryForm").onsubmit = event => {
  event.preventDefault();
  const text = newMemoryInput.value.trim();
  if (!text) return;
  requestSession({ type: "add_memory_entry", text });
};
memorySearchInput.addEventListener("input", () => {
  clearTimeout(memorySearchTimer);
  memorySearchTimer = setTimeout(() => requestMemorySearch(memorySearchInput.value), 160);
});
memorySearchClear.onclick = () => {
  memorySearchInput.value = "";
  requestMemorySearch("");
  memorySearchInput.focus();
};
for (const button of directoryButtons) {
  button.onclick = () => {
    const target = button.dataset.openSkillDirectory;
    directoryStatusScope = target === "pool" ? skillPoolForm : target === "storage" ? byId("aboutPanel") : agentSettings;
    setLocalStatus(directoryStatusScope, "");
    requestSession({ type: "open_skill_directory", target });
  };
}
skillPoolForm.onsubmit = event => {
  event.preventDefault();
  requestSession({ type: "install_pool_skill", source: byId("poolSkillFolder").value.trim() });
};
for (const button of document.querySelectorAll("[data-close-local]")) {
  button.onclick = () => button.closest("dialog").close();
}
window.addEventListener("pywebviewready", () => {
  for (const button of document.querySelectorAll("[data-choose-folder]")) {
    button.hidden = false;
    button.onclick = async () => {
      const dialog = button.closest("dialog");
      try {
        const folder = await window.pywebview.api.choose_folder();
        if (folder && dialog.open) {
          const input = byId(button.dataset.chooseFolder);
          input.value = folder;
          input.dispatchEvent(new Event("input", { bubbles: true }));
        }
      } catch {
        const statusScope = dialog === settings ? skillPoolForm : dialog;
        setLocalStatus(statusScope, "无法打开文件夹选择器，可以直接输入完整路径。");
      }
    };
  }
  const chooseUnityAssetBtn = byId("chooseUnityAssetBtn");
  if (chooseUnityAssetBtn && typeof window.pywebview?.api?.choose_file === "function") {
    chooseUnityAssetBtn.hidden = false;
    chooseUnityAssetBtn.onclick = async () => {
      if (!modelState?.workspace) return;
      try {
        const picked = await window.pywebview.api.choose_file(modelState.workspace + "\\Assets");
        if (!picked) return;
        const normRoot = modelState.workspace.replace(/\\/g, "/").replace(/\/+$/, "");
        const normPicked = picked.replace(/\\/g, "/");
        if (!normPicked.toLowerCase().startsWith((normRoot + "/assets/").toLowerCase())) {
          setUnityPanelStatus("unityRefsSummary", "请选择当前 Unity 项目 Assets 目录内的资源文件。", true);
          return;
        }
        const rel = normPicked.slice(normRoot.length + 1);
        const input = byId("unityRefAssetInput");
        input.value = rel;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        setUnityPanelStatus("unityRefsSummary", "", false);
      } catch {
        setUnityPanelStatus("unityRefsSummary", "无法打开文件选择器，可直接输入 Assets/... 路径。", true);
      }
    };
  }
  const chooseBlenderExeBtn = byId("chooseBlenderExeBtn");
  if (chooseBlenderExeBtn && typeof window.pywebview?.api?.choose_file === "function") {
    chooseBlenderExeBtn.hidden = false;
    chooseBlenderExeBtn.onclick = async () => {
      try {
        const picked = await window.pywebview.api.choose_file("");
        if (!picked) return;
        byId("blenderExeInput").value = picked;
      } catch {
        setBlenderActionStatus("无法打开文件选择器，可直接输入 blender.exe 路径", true);
      }
    };
  }
});
function selectSettingsTab(selected) {
  for (const tab of selected.parentElement.querySelectorAll('[role="tab"]')) {
    const active = tab === selected;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    byId(tab.getAttribute("aria-controls")).hidden = !active;
  }
  if (selected.id === "permissionsTab" && running) setPermissionStatus("本轮结束后可应用权限。");
  if (selected.id === "mcpTab") loadMcpPanel(false);
  if (selected.id === "agentMcpTab") loadMcpPanel(true);
}

const mcpForm = byId("mcpForm");
const mcpTransport = byId("mcpTransport");
const agentMcpForm = byId("agentMcpForm");
const mcpList = byId("mcpConnectionList");
const deleteMcpDialog = byId("deleteMcpDialog");
let editingMcpId = "";
let unityMcpId = "";
let blenderMcpId = "";

async function mcpRequest(payload) {
  const response = await fetch("/api/mcp", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "无法处理 MCP 请求。");
  const path = byId("mcpConfigPath");
  path.hidden = !data.config_path;
  path.textContent = data.config_path ? "配置文件 · " + data.config_path : "";
  unityMcpId = data.unity_id;
  blenderMcpId = data.blender_id || blenderMcpId;
  byId("addUnityMcpBtn").hidden = !data.unity_available || data.connections.some(item => item.id === unityMcpId);
  byId("addBlenderMcpBtn").hidden = !data.blender_available || data.connections.some(item => item.id === blenderMcpId);
  return data.connections;
}

function showMcpTransport() {
  const stdio = mcpTransport.value === "stdio";
  byId("mcpStdioFields").hidden = !stdio;
  byId("mcpHttpFields").hidden = stdio;
  byId("mcpCommand").disabled = !stdio;
  byId("mcpUrl").disabled = stdio;
  byId("mcpUrl").required = !stdio;
}

function showMcpConnection(config, focus = false) {
  editingMcpId = config?.id ?? "";
  mcpForm.hidden = false;
  byId("mcpEditorTitle").textContent = config ? "编辑连接" : "新建连接";
  byId("mcpName").value = config?.name ?? "";
  mcpTransport.value = config?.transport ?? "stdio";
  byId("mcpCommand").value = config?.command ?? "";
  byId("mcpArgs").value = config?.args.length ? JSON.stringify(config.args) : "";
  byId("mcpUrl").value = config?.url ?? "";
  byId("mcpBearerEnv").value = config?.bearer_env ?? "";
  byId("testMcpBtn").disabled = !config;
  byId("mcpEditHint").hidden = !config;
  showMcpTransport();
  for (const button of mcpList.querySelectorAll("[data-edit-mcp]")) {
    button.setAttribute("aria-pressed", String(button.dataset.editMcp === editingMcpId));
  }
  if (focus) byId("mcpName").focus();
  const container = byId("mcpDiscoveredTools");
  container.replaceChildren();
  if (!config) return;
  if (!config.tools.length) {
    container.append(element("p", "settings-hint", config.server_name ? "服务未提供工具。" : "测试连接后会显示可用工具。"));
    return;
  }
  const tools = element("ul", "settings-skill-list");
  for (const tool of config.tools) tools.append(skillRow(tool.name, tool.description));
  container.append(element("h4", "", config.server_name || config.name), tools);
}

function closeMcpEditor() {
  const previous = editingMcpId;
  editingMcpId = "";
  mcpForm.hidden = true;
  byId("mcpDiscoveredTools").replaceChildren();
  const buttons = [...mcpList.querySelectorAll("[data-edit-mcp]")];
  for (const button of buttons) button.setAttribute("aria-pressed", "false");
  return buttons.find(button => button.dataset.editMcp === previous) ?? byId("newMcpBtn");
}

function renderMcpList() {
  byId("mcpEmpty").hidden = Boolean(mcpConnections.length);
  mcpList.replaceChildren();
  for (const config of mcpConnections) {
    const row = element("li");
    const copy = element("div", "skill-list-copy");
    const unity = config.id === unityMcpId;
    const blender = config.id === blenderMcpId;
    const builtin = unity || blender;
    const transport = unity ? "按会话目录连接 Unity" : blender ? "连接本机 Blender 桥接" : config.transport === "stdio" ? "STDIO" : "Streamable HTTP";
    const status = config.server_name ? config.tools.length + " 个工具" : "待测试";
    copy.append(element("span", "", config.name), element("p", "settings-hint", transport + " · " + status));
    const actions = element("div", "skill-list-actions");
    const edit = element("button", "button quiet", "编辑");
    edit.type = "button";
    edit.dataset.editMcp = config.id;
    edit.setAttribute("aria-label", "编辑 " + config.name);
    edit.setAttribute("aria-pressed", String(config.id === editingMcpId));
    edit.onclick = () => {
      setLocalStatus(byId("mcpPanel"), "");
      showMcpConnection(config, true);
    };
    const remove = element("button", "button quiet skill-remove-button", "删除");
    remove.type = "button";
    remove.setAttribute("aria-label", "删除 " + config.name);
    remove.setAttribute("aria-haspopup", "dialog");
    remove.onclick = () => {
      deleteMcpDialog.dataset.connection = config.id;
      deleteMcpDialog.returnValue = "";
      byId("deleteMcpHint").textContent = "删除「" + config.name + "」后，使用此连接的 Agent 在后续任务中将无法使用相应工具。";
      deleteMcpDialog.showModal();
    };
    if (!builtin) actions.append(edit);
    actions.append(remove);
    row.append(copy, actions);
    mcpList.append(row);
  }
}

function showMcpPanels() {
  renderMcpList();
  if (agentSettings.open && !byId("agentMcpPanel").hidden && modelState?.agent) {
    renderAgentMcp(modelState.agent);
  }
}

function setMcpBusy(busy) {
  mcpBusy = busy;
  byId("mcpFields").disabled = busy;
  byId("mcpListFields").disabled = busy;
  updateControls();
}

function renderAgentMcp(agent) {
  const container = byId("agentMcpConnections");
  container.replaceChildren();
  if (!mcpConnections.length) container.append(element("p", "settings-hint", "请先在「设置 → MCP 连接」添加并测试连接。"));
  for (const config of mcpConnections) {
    const card = element("div", "mcp-group-card");
    const head = element("div", "mcp-group-head");
    const titleWrap = element("div", "mcp-group-title");
    const countBadge = element("span", "mcp-group-count");
    titleWrap.append(element("span", "", config.name), countBadge);

    const actions = element("div", "mcp-group-actions");
    const selectAllBtn = element("button", "button quiet sm", "全选");
    selectAllBtn.type = "button";
    const clearAllBtn = element("button", "button quiet sm", "清空");
    clearAllBtn.type = "button";
    const toggleBtn = element("button", "button quiet sm", "收起");
    toggleBtn.type = "button";
    toggleBtn.setAttribute("aria-expanded", "true");

    const list = element("div", "mcp-tool-list");
    const checkboxes = [];
    const syncCounts = () => {
      const total = checkboxes.length;
      const checked = checkboxes.filter(cb => cb.checked).length;
      countBadge.textContent = `${checked} / ${total}`;
      countBadge.classList.toggle("all", total > 0 && checked === total);
      selectAllBtn.disabled = total === 0 || checked === total;
      clearAllBtn.disabled = checked === 0;
    };

    if (!config.tools.length) {
      countBadge.textContent = "0";
      list.append(element("p", "settings-hint", "此连接暂无可用工具。"));
      selectAllBtn.hidden = true;
      clearAllBtn.hidden = true;
    } else {
      for (const tool of config.tools) {
        const label = element("label", "mcp-tool-item");
        if (tool.description) label.title = tool.description;
        const checkbox = element("input");
        checkbox.type = "checkbox";
        checkbox.dataset.connection = config.id;
        checkbox.value = tool.name;
        checkbox.checked = agent.mcp_tools?.[config.id]?.includes(tool.name) ?? false;
        checkbox.addEventListener("change", syncCounts);
        checkboxes.push(checkbox);

        const copy = element("span", "mcp-tool-copy");
        const top = element("span", "mcp-tool-top");
        top.append(element("span", "mcp-tool-name", tool.name));
        if (Object.hasOwn(TOOL_LABELS, tool.name)) {
          top.append(element("span", "mcp-tool-label", TOOL_LABELS[tool.name]));
        }
        copy.append(top);
        if (tool.description) copy.append(element("span", "mcp-tool-desc", tool.description));
        label.append(checkbox, copy);
        list.append(label);
      }
    }

    selectAllBtn.onclick = () => {
      for (const cb of checkboxes) cb.checked = true;
      syncCounts();
    };
    clearAllBtn.onclick = () => {
      for (const cb of checkboxes) cb.checked = false;
      syncCounts();
    };
    toggleBtn.onclick = () => {
      const collapsed = card.classList.toggle("is-collapsed");
      list.hidden = collapsed;
      toggleBtn.textContent = collapsed ? "展开" : "收起";
      toggleBtn.setAttribute("aria-expanded", String(!collapsed));
    };

    syncCounts();
    actions.append(selectAllBtn, clearAllBtn, toggleBtn);
    head.append(titleWrap, actions);
    card.append(head, list);
    container.append(card);
  }
  agentMcpLoaded = true;
  updateControls();
}

async function loadMcpPanel(forAgent) {
  if (mcpBusy) return;
  const panel = byId("mcpPanel");
  if (forAgent) {
    agentMcpLoaded = false;
    byId("agentMcpConnections").replaceChildren();
  }
  setMcpBusy(true);
  setLocalStatus(panel, "正在读取连接…", false);
  if (forAgent) setLocalStatus(agentMcpForm, "正在读取连接…", false);
  try {
    mcpConnections = await mcpRequest({ action: "list" });
    byId("newMcpBtn").disabled = false;
    if (editingMcpId && !mcpConnections.some(item => item.id === editingMcpId)) closeMcpEditor();
    showMcpPanels();
    setLocalStatus(panel, "");
    if (forAgent) setLocalStatus(agentMcpForm, "");
  } catch (error) {
    setLocalStatus(panel, error.message);
    if (forAgent) setLocalStatus(agentMcpForm, error.message);
  } finally {
    setMcpBusy(false);
  }
}

async function updateMcpConnections(action, id, connection) {
  if (mcpBusy) return;
  const panel = byId("mcpPanel");
  const progress = {test: "正在连接并读取工具…", save: "正在保存…", delete: "正在删除…", add_unity: "正在添加…", add_blender: "正在添加…"};
  setMcpBusy(true);
  setLocalStatus(panel, progress[action], false);
  try {
    mcpConnections = await mcpRequest({ action, id: id || undefined, connection });
    const selected = mcpConnections.find(item => connection ? item.name === connection.name.trim() : item.id === id);
    if (action === "save" || action === "test") showMcpConnection(selected);
    else if (id === editingMcpId) closeMcpEditor();
    showMcpPanels();
    const message = action === "test" ? "测试通过，发现 " + selected.tools.length + " 个工具。"
      : action === "delete" ? "连接已删除。"
      : action === "add_unity" ? "已添加 Unity MCP。请到 Agent 配置 → MCP 连接启用工具。"
      : action === "add_blender" ? "已添加 Blender MCP。请到 Agent 配置 → MCP 连接启用工具。" : "连接已保存。";
    setLocalStatus(panel, message, false);
  } catch (error) {
    setLocalStatus(panel, error.message);
  } finally {
    setMcpBusy(false);
    if (action === "delete" && settings.open && !panel.hidden) byId("newMcpBtn").focus();
  }
}

byId("addUnityMcpBtn").onclick = () => updateMcpConnections("add_unity");
byId("addBlenderMcpBtn").onclick = () => updateMcpConnections("add_blender");
byId("newMcpBtn").onclick = () => {
  setLocalStatus(byId("mcpPanel"), "");
  showMcpConnection(null, true);
};
byId("closeMcpEditor").onclick = () => closeMcpEditor().focus();
mcpTransport.onchange = showMcpTransport;
mcpForm.onsubmit = event => {
  event.preventDefault();
  const transport = mcpTransport.value;
  try {
    const args = transport === "stdio" ? JSON.parse(byId("mcpArgs").value.trim() || "[]") : [];
    if (!Array.isArray(args) || args.some(arg => typeof arg !== "string")) throw new Error();
    updateMcpConnections("save", editingMcpId, {
      name: byId("mcpName").value, transport, args,
      command: byId("mcpCommand").value,
      url: byId("mcpUrl").value, bearer_env: byId("mcpBearerEnv").value,
    });
  } catch {
    setLocalStatus(byId("mcpPanel"), "启动参数需要是 JSON 字符串数组，例如 [\"--mcp\"]。");
  }
};
byId("testMcpBtn").onclick = () => updateMcpConnections("test", editingMcpId);
deleteMcpDialog.addEventListener("close", () => {
  if (deleteMcpDialog.returnValue === "delete") updateMcpConnections("delete", deleteMcpDialog.dataset.connection);
});
agentMcpForm.onsubmit = event => {
  event.preventDefault();
  const tools = {};
  for (const checkbox of agentMcpForm.querySelectorAll("input[data-connection]:checked")) {
    (tools[checkbox.dataset.connection] ??= []).push(checkbox.value);
  }
  requestSession({ type: "save_agent_mcp", mcp_tools: tools });
};

function openSettings(tab) {
  if (running) setConfigStatus("本轮结束后可应用配置。");
  selectSettingsTab(tab);
  settings.showModal();
  tab.focus();
}

function applyAppearance({ theme, font, font_size }) {
  const root = document.documentElement;
  root.dataset.theme = theme;
  root.dataset.font = font;
  root.style.fontSize = font_size + "px";
  byId("fontSizeOutput").value = font_size + " px";
  resizeComposer();
  followLatest();
}

function readAppearanceForm() {
  return {
    theme: appearanceForm.elements.theme.value,
    font: appearanceForm.elements.font.value,
    font_size: appearanceForm.elements.font_size.valueAsNumber,
  };
}

async function loadAppearance() {
  try {
    const response = await fetch("/api/appearance", { cache: "no-store" });
    if (!response.ok) throw new Error();
    const preferences = await response.json();
    appearanceForm.elements.theme.value = preferences.theme;
    appearanceForm.elements.font.value = preferences.font;
    appearanceForm.elements.font_size.value = preferences.font_size;
    applyAppearance(preferences);
    appearanceStatus.textContent = "调整后即时预览，保存后下次打开继续使用。";
  } catch {
    appearanceStatus.textContent = "读取外观失败，当前使用默认设置。";
    appearanceStatus.classList.add("error");
  } finally {
    appearanceFields.disabled = false;
    saveAppearanceBtn.disabled = false;
  }
}

appearanceForm.addEventListener("input", () => {
  applyAppearance(readAppearanceForm());
  appearanceStatus.textContent = "当前为预览，尚未保存。";
  appearanceStatus.classList.remove("error");
});
appearanceForm.onsubmit = async event => {
  event.preventDefault();
  if (appearanceFields.disabled) return;
  const preferences = readAppearanceForm();
  appearanceFields.disabled = true;
  saveAppearanceBtn.disabled = true;
  appearanceStatus.textContent = "正在保存…";
  appearanceStatus.classList.remove("error");
  try {
    const response = await fetch("/api/appearance", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(preferences),
    });
    if (!response.ok) throw new Error();
    appearanceStatus.textContent = "已保存。";
  } catch {
    appearanceStatus.textContent = "保存失败，请重试。";
    appearanceStatus.classList.add("error");
  } finally {
    appearanceFields.disabled = false;
    saveAppearanceBtn.disabled = false;
  }
};

for (const dialog of [settings, agentSettings]) {
  const settingsNav = dialog.querySelector('[role="tablist"]');
  const settingsTabs = [...settingsNav.querySelectorAll('[role="tab"]')];
  const updateOrientation = () => settingsNav.setAttribute("aria-orientation", narrowSettings.matches ? "horizontal" : "vertical");
  updateOrientation();
  narrowSettings.addEventListener("change", updateOrientation);
  for (const tab of settingsTabs) tab.onclick = () => selectSettingsTab(tab);
  settingsNav.onkeydown = event => {
    const current = settingsTabs.indexOf(event.target);
    if (current < 0) return;
    const previous = narrowSettings.matches ? "ArrowLeft" : "ArrowUp";
    const next = narrowSettings.matches ? "ArrowRight" : "ArrowDown";
    let index;
    if (event.key === previous) index = (current - 1 + settingsTabs.length) % settingsTabs.length;
    else if (event.key === next) index = (current + 1) % settingsTabs.length;
    else if (event.key === "Home") index = 0;
    else if (event.key === "End") index = settingsTabs.length - 1;
    else return;
    event.preventDefault();
    selectSettingsTab(settingsTabs[index]);
    settingsTabs[index].focus();
  };
}
byId("settingsBtn").onclick = () => openSettings(byId("modelsTab"));
function syncInspector(title = "") {
  const anchor = captureChatScrollAnchor();
  resizingPane = true;
  const anyOpen = !fileReviewPanel.hidden || !tracePanel.hidden || !chatDetails.hidden || !unityPanel.hidden || !blenderPanel.hidden;
  inspector.hidden = !anyOpen;
  workspaceBody.classList.toggle("inspector-open", anyOpen);
  if (title) inspectorTitle.textContent = title;
  restoreChatScrollAnchor(anchor);
  resizingPane = false;
}

function requestCacheReview() {
  if (!ready || !sessionId) return;
  const request_id = ++cacheRequestId;
  send({ type: "cache_review", conversation_id: sessionId, request_id });
}

function refreshCacheReview() {
  if (!chatDetails.hidden) requestCacheReview();
}

function setDetailsOpen(open) {
  chatDetails.hidden = !open;
  detailsBtn.setAttribute("aria-expanded", String(open));
  if (open) {
    fileReviewPanel.hidden = true;
    fileReviewBtn.setAttribute("aria-expanded", "false");
    tracePanel.hidden = true;
    traceBtn.setAttribute("aria-expanded", "false");
    unityPanel.hidden = true;
    unityStatusPill.setAttribute("aria-expanded", "false");
    blenderPanel.hidden = true;
    blenderStatusPill.setAttribute("aria-expanded", "false");
    renderChatDetails();
    requestCacheReview();
  }
  syncInspector(open ? "对话详情" : "");
}

function setUnityPanelOpen(open) {
  const shouldOpen = open && isCurrentUnityWorkspace();
  unityPanel.hidden = !shouldOpen;
  unityStatusPill.setAttribute("aria-expanded", String(shouldOpen));
  if (shouldOpen) {
    chatDetails.hidden = true;
    detailsBtn.setAttribute("aria-expanded", "false");
    fileReviewPanel.hidden = true;
    fileReviewBtn.setAttribute("aria-expanded", "false");
    tracePanel.hidden = true;
    traceBtn.setAttribute("aria-expanded", "false");
    blenderPanel.hidden = true;
    blenderStatusPill.setAttribute("aria-expanded", "false");
    unityPanel.scrollTop = 0;
    requestUnityStatus();
    requestUnityWorklogPreview();
  }
  syncInspector(shouldOpen ? "Unity 工具" : "");
}

function setBlenderPanelOpen(open) {
  const shouldOpen = open && shouldShowBlenderUi();
  blenderPanel.hidden = !shouldOpen;
  blenderStatusPill.setAttribute("aria-expanded", String(shouldOpen));
  if (shouldOpen) {
    chatDetails.hidden = true;
    detailsBtn.setAttribute("aria-expanded", "false");
    fileReviewPanel.hidden = true;
    fileReviewBtn.setAttribute("aria-expanded", "false");
    tracePanel.hidden = true;
    traceBtn.setAttribute("aria-expanded", "false");
    unityPanel.hidden = true;
    unityStatusPill.setAttribute("aria-expanded", "false");
    blenderPanel.scrollTop = 0;
    requestBlenderStatus();
  }
  syncInspector(shouldOpen ? "Blender 工具" : "");
}

function requestFileReview(task = null, file = null) {
  const request_id = ++reviewRequestId;
  if (!send({type: "file_review", conversation_id: sessionId, request_id, task, file})) {
    byId("reviewStatus").textContent = "连接已中断，请重新打开文件改动。";
  }
}

function refreshFileReview() {
  if (!fileReviewPanel.hidden) requestFileReview();
}

function setReviewOpen(open) {
  fileReviewPanel.hidden = !open;
  fileReviewBtn.setAttribute("aria-expanded", String(open));
  if (open) {
    chatDetails.hidden = true;
    detailsBtn.setAttribute("aria-expanded", "false");
    tracePanel.hidden = true;
    traceBtn.setAttribute("aria-expanded", "false");
    unityPanel.hidden = true;
    unityStatusPill.setAttribute("aria-expanded", "false");
    blenderPanel.hidden = true;
    blenderStatusPill.setAttribute("aria-expanded", "false");
    byId("reviewContent").hidden = true;
    byId("reviewStatus").textContent = "正在读取文件改动…";
    fileReviewPanel.scrollTop = 0;
    requestFileReview();
  }
  syncInspector(open ? "文件改动" : "");
}

function formatLatency(ms) {
  if (!ms || ms < 0) return "0 ms";
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${ms} ms`;
}

function requestTraceReview(run = null) {
  const request_id = ++traceRequestId;
  if (!send({type: "trace_review", conversation_id: sessionId, request_id, run})) {
    byId("traceStatus").textContent = "连接已中断，请重新打开运行记录。";
  }
}

function refreshTraceReview() {
  if (!tracePanel.hidden) requestTraceReview();
}

function setTraceOpen(open) {
  tracePanel.hidden = !open;
  traceBtn.setAttribute("aria-expanded", String(open));
  if (open) {
    chatDetails.hidden = true;
    detailsBtn.setAttribute("aria-expanded", "false");
    fileReviewPanel.hidden = true;
    fileReviewBtn.setAttribute("aria-expanded", "false");
    unityPanel.hidden = true;
    unityStatusPill.setAttribute("aria-expanded", "false");
    blenderPanel.hidden = true;
    blenderStatusPill.setAttribute("aria-expanded", "false");
    byId("traceContent").hidden = true;
    byId("traceStatus").textContent = "正在读取运行记录…";
    tracePanel.scrollTop = 0;
    requestTraceReview();
  }
  syncInspector(open ? "运行记录" : "");
}

function renderTraceReview(data) {
  const status = byId("traceStatus");
  const content = byId("traceContent");
  const runs = data.runs || [];
  content.hidden = !runs.length;
  status.textContent = runs.length ? "" : "本会话暂无运行记录";
  if (!runs.length) return;

  const statusLabels = {completed: "完成", error: "暂停/失败", running: "进行中"};
  const approvalLabels = {auto: "自动", approved: "已允许", denied: "已拒绝", interrupted: "中断"};

  traceRun.replaceChildren();
  for (const item of runs) {
    const label = `${item.title} · ${statusLabels[item.status] || item.status} · ${formatLatency(item.latency_ms)}`;
    addOption(traceRun, item.id, label);
  }
  traceRun.value = data.run;

  const detail = data.detail;
  traceSummary.replaceChildren();
  const statusTone = {completed: "ok", error: "err", running: "accent"}[detail.status] || "neutral";
  const tokenText = detail.total_tokens ? formatShortTokens(detail.total_tokens) : "—";
  const tokenTitle = detail.total_tokens
    ? `总 ${detail.total_tokens.toLocaleString()} (入 ${detail.input_tokens.toLocaleString()} / 出 ${detail.output_tokens.toLocaleString()})`
    : "";
  const summaryItems = [
    ["模型", detail.model || "—", null, detail.model || ""],
    ["状态", statusLabels[detail.status] || detail.status, statusTone, ""],
    ["耗时", formatLatency(detail.total_latency_ms), null, ""],
    ["Token", tokenText, null, tokenTitle],
  ];
  for (const [k, v, tone, tip] of summaryItems) {
    const cell = element("div", "trace-summary-cell");
    cell.append(element("span", "trace-summary-label", k));
    const val = element("span", "trace-summary-val");
    if (tip) val.title = tip;
    if (tone) val.append(element("span", `badge ${tone}`, v));
    else val.textContent = v;
    cell.append(val);
    traceSummary.append(cell);
  }

  traceSkills.replaceChildren();
  const skills = detail.skills || [];
  traceSkills.hidden = !skills.length;
  if (skills.length) {
    traceSkills.append(element("span", "settings-hint", "技能"));
    for (const name of skills) traceSkills.append(element("span", "trace-chip", name));
  }

  traceError.hidden = !detail.error;
  traceError.textContent = detail.error ? `暂停原因：${detail.error}` : "";

  traceTimeline.replaceChildren();
  if (!detail.turns?.length) {
    traceTimeline.append(element("p", "settings-hint", "暂无模型轮次记录"));
    return;
  }
  const totalTurns = detail.turns.length;
  for (const [idx, turn] of detail.turns.entries()) {
    const hasErr = Boolean(turn.tools?.some(t => t.is_error));
    const card = element("details", "trace-turn");
    if (idx >= totalTurns - 2 || hasErr) card.open = true;
    const head = element("summary", "trace-turn-head");
    const turnTitle = turn.turn === 0 ? "恢复工具" : `第 ${turn.turn} 轮`;
    const toolCount = turn.tools?.length ? ` · ${turn.tools.length} 工具` : "";
    const tokens = turn.usage?.total_tokens ? ` · ${formatShortTokens(turn.usage.total_tokens)}` : "";
    head.append(
      element("strong", "", turnTitle + toolCount),
      element("span", "trace-turn-meta", `${formatLatency(turn.latency_ms)}${tokens}`),
    );
    card.append(head);

    if (turn.tools?.length) {
      const list = element("div", "trace-tools");
      for (const tool of turn.tools) {
        const row = element("div", "trace-tool");
        const rowHead = element("div", "trace-tool-head");
        rowHead.append(element("span", "trace-tool-name", tool.name || "unknown"));
        if (tool.approval && tool.approval !== "auto") {
          const approvalTone = {approved: "ok", denied: "err", interrupted: "warn"}[tool.approval] || "neutral";
          rowHead.append(element("span", `badge ${approvalTone}`, approvalLabels[tool.approval] || tool.approval));
        }
        rowHead.append(element("span", `badge ${tool.is_error ? "err" : "ok"}`, tool.is_error ? "失败" : "成功"));
        rowHead.append(element("span", "trace-tool-meta", formatLatency(tool.latency_ms)));
        row.append(rowHead);
        if (tool.output_preview) {
          const preview = element("div", "trace-tool-preview", tool.output_preview);
          preview.title = "点击展开或收起输出内容";
          preview.onclick = () => preview.classList.toggle("expanded");
          row.append(preview);
        }
        list.append(row);
      }
      card.append(list);
    }
    traceTimeline.append(card);
  }
}

function renderFileReview(data) {
  const status = byId("reviewStatus");
  const content = byId("reviewContent");
  content.hidden = !data.tasks.length;
  status.textContent = data.tasks.length ? "" : "本会话暂无文件改动";
  if (!data.tasks.length) return;
  const filesFocused = reviewFiles.contains(document.activeElement);
  reviewTask.replaceChildren();
  for (const task of data.tasks) addOption(reviewTask, task.id, task.title + " · " + task.count + " 文件");
  reviewTask.value = data.task;
  reviewFiles.replaceChildren();
  for (const [index, file] of data.files.entries()) {
    const button = element("button", "button quiet review-file");
    button.type = "button";
    button.setAttribute("aria-pressed", String(index === data.file));
    const normPath = String(file.path || "").replace(/\\/g, "/");
    const slash = normPath.lastIndexOf("/");
    const baseName = slash >= 0 ? normPath.slice(slash + 1) : normPath;
    const dirName = slash > 0 ? normPath.slice(0, slash) : "";
    const meta = element("span", "review-file-meta");
    meta.append(element("span", "review-file-name", baseName));
    if (dirName) meta.append(element("span", "review-file-dir", dirName));
    button.title = file.path;
    button.append(meta, element("span", file.creating ? "badge ok" : "badge accent", file.creating ? "新建" : "修改"));
    button.onclick = () => requestFileReview(Number(reviewTask.value), index);
    reviewFiles.append(button);
  }
  if (filesFocused) reviewFiles.children[data.file]?.focus({preventScroll: true});
  reviewDiff.replaceChildren();
  if (data.segments.length > 1) {
    reviewDiff.append(element("p", "operation-note", "检测到多次写入，按顺序分段显示"));
  }
  for (const segment of data.segments) {
    if (segment.lines?.length) reviewDiff.append(diffBlock(segment.lines));
    if (segment.note) reviewDiff.append(element("p", "operation-note", segment.note));
    if (segment.truncated) reviewDiff.append(element("p", "operation-note", "差异预览已截断"));
  }
}

reviewTask.onchange = () => requestFileReview(Number(reviewTask.value));
fileReviewBtn.onclick = () => setReviewOpen(fileReviewPanel.hidden);
traceRun.onchange = () => requestTraceReview(Number(traceRun.value));
traceBtn.onclick = () => setTraceOpen(tracePanel.hidden);
detailsBtn.onclick = () => setDetailsOpen(chatDetails.hidden);
closeInspectorBtn.onclick = () => {
  setDetailsOpen(false);
  setReviewOpen(false);
  setTraceOpen(false);
  setUnityPanelOpen(false);
  setBlenderPanelOpen(false);
};
const chatPanels = [
  [detailsBtn, chatDetails, setDetailsOpen],
  [fileReviewBtn, fileReviewPanel, setReviewOpen],
  [traceBtn, tracePanel, setTraceOpen],
  [unityStatusPill, unityPanel, setUnityPanelOpen],
  [blenderStatusPill, blenderPanel, setBlenderPanelOpen],
];
const chatFindBar = byId("chatFindBar");
const chatFindBtn = byId("chatFindBtn");
const chatFindInput = byId("chatFindInput");
const chatFindCount = byId("chatFindCount");
const chatFindPrevBtn = byId("chatFindPrevBtn");
const chatFindNextBtn = byId("chatFindNextBtn");
const chatFindCloseBtn = byId("chatFindCloseBtn");
const CHAT_FIND_MAX_HITS = 1500;
const CHAT_FIND_ROOT_SELECTOR = ".entry .content, .compact-card-body, .thinking-body, .tool-summary";
let chatFindHits = [];
let chatFindIndex = -1;
let chatFindCapped = false;
let chatFindTimer = 0;
let chatFindComposing = false;

function updateChatFindUi() {
  const query = chatFindInput ? chatFindInput.value.trim() : "";
  const total = chatFindHits.length;
  if (!query) {
    chatFindCount.textContent = "";
    chatFindCount.classList.remove("is-empty");
  } else if (!total) {
    chatFindCount.textContent = "无结果";
    chatFindCount.classList.add("is-empty");
  } else {
    chatFindCount.textContent = `${chatFindIndex + 1} / ${total}${chatFindCapped ? "+" : ""}`;
    chatFindCount.classList.remove("is-empty");
  }
  const navDisabled = total === 0;
  chatFindPrevBtn.disabled = navDisabled;
  chatFindNextBtn.disabled = navDisabled;
}

function clearChatFindHighlights() {
  const parents = new Set();
  for (const mark of stream.querySelectorAll("mark.chat-find-hit")) {
    const parent = mark.parentNode;
    if (!parent) continue;
    while (mark.firstChild) parent.insertBefore(mark.firstChild, mark);
    parent.removeChild(mark);
    parents.add(parent);
  }
  for (const parent of parents) parent.normalize();
  chatFindHits = [];
  chatFindIndex = -1;
  chatFindCapped = false;
  stream.classList.remove("is-finding");
}

function revealChatFindAncestor(el) {
  let node = el?.parentElement;
  while (node && node !== stream) {
    if (node.tagName === "DETAILS" && !node.open) {
      node.open = true;
    } else if (node.classList.contains("user-bubble") && node.classList.contains("is-collapsed")) {
      const expandBtn = node.querySelector(":scope > .user-expand-btn");
      if (expandBtn) expandBtn.click();
      else node.classList.remove("is-collapsed");
    }
    node = node.parentElement;
  }
}

function jumpToChatFindHit(index, smooth = true) {
  if (!chatFindHits.length) {
    updateChatFindUi();
    return;
  }
  if (chatFindHits.some(hit => !hit.isConnected)) {
    runChatFind(false);
    if (!chatFindHits.length) return;
  }
  const prev = chatFindHits[chatFindIndex];
  if (prev) prev.classList.remove("is-current");
  chatFindIndex = ((index % chatFindHits.length) + chatFindHits.length) % chatFindHits.length;
  const current = chatFindHits[chatFindIndex];
  current.classList.add("is-current");
  revealChatFindAncestor(current);
  following = false;
  current.scrollIntoView({ block: "center", behavior: smooth ? "smooth" : "auto" });
  updateChatFindUi();
  requestAnimationFrame(updateScrollButton);
}

function stepChatFind(delta) {
  if (chatFindTimer) {
    window.clearTimeout(chatFindTimer);
    chatFindTimer = 0;
    runChatFind(true);
    return;
  }
  if (!chatFindHits.length) {
    if (chatFindInput.value.trim()) runChatFind(true);
    return;
  }
  jumpToChatFindHit(chatFindIndex + delta, true);
}

function runChatFind(jump = true) {
  if (chatFindTimer) {
    window.clearTimeout(chatFindTimer);
    chatFindTimer = 0;
  }
  clearChatFindHighlights();
  const query = chatFindInput.value.trim();
  if (!query) {
    updateChatFindUi();
    return;
  }
  const needle = query.toLowerCase();
  const needleLen = needle.length;
  const roots = stream.querySelectorAll(CHAT_FIND_ROOT_SELECTOR);
  const textNodes = [];
  for (const root of roots) {
    if (root.closest("#emptyState")) continue;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
        const parent = node.parentElement;
        if (!parent || parent.closest("button, script, style, svg, .code-block-head, .user-expand-btn, mark.chat-find-hit")) {
          return NodeFilter.FILTER_REJECT;
        }
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    let current;
    while ((current = walker.nextNode())) {
      if (current.nodeValue.toLowerCase().includes(needle)) textNodes.push(current);
    }
  }
  const hits = [];
  let capped = false;
  for (const node of textNodes) {
    if (hits.length >= CHAT_FIND_MAX_HITS) {
      capped = true;
      break;
    }
    const text = node.nodeValue;
    const lower = text.toLowerCase();
    let pos = 0;
    let matchIdx = lower.indexOf(needle, pos);
    if (matchIdx === -1) continue;
    const frag = document.createDocumentFragment();
    while (matchIdx !== -1) {
      if (hits.length >= CHAT_FIND_MAX_HITS) {
        capped = true;
        break;
      }
      if (matchIdx > pos) frag.append(document.createTextNode(text.slice(pos, matchIdx)));
      const mark = document.createElement("mark");
      mark.className = "chat-find-hit";
      mark.textContent = text.slice(matchIdx, matchIdx + needleLen);
      frag.append(mark);
      hits.push(mark);
      pos = matchIdx + needleLen;
      matchIdx = lower.indexOf(needle, pos);
    }
    if (pos < text.length) frag.append(document.createTextNode(text.slice(pos)));
    node.parentNode?.replaceChild(frag, node);
  }
  chatFindHits = hits;
  chatFindCapped = capped;
  if (hits.length) {
    stream.classList.add("is-finding");
    if (jump) {
      const chatTop = chat.getBoundingClientRect().top + 48;
      let startIdx = hits.findIndex(hit => {
        if (hit.closest("details:not([open])")) return false;
        const rect = hit.getBoundingClientRect();
        return rect.height > 0 && rect.bottom >= chatTop;
      });
      if (startIdx < 0) startIdx = 0;
      jumpToChatFindHit(startIdx, false);
    } else {
      chatFindIndex = 0;
      hits[0].classList.add("is-current");
      updateChatFindUi();
    }
  } else {
    updateChatFindUi();
  }
}

function openChatFind() {
  if (!chatFindBar) return;
  const wasOpen = !chatFindBar.hidden;
  let replacedFromSelection = false;
  const selection = document.getSelection();
  if (selection && !selection.isCollapsed && chat.contains(selection.anchorNode)) {
    const selectedText = selection.toString().trim();
    if (selectedText && selectedText.length <= 80 && !/[\r\n]/.test(selectedText)) {
      if (chatFindInput.value !== selectedText) replacedFromSelection = true;
      chatFindInput.value = selectedText;
    }
  }
  chatFindBar.hidden = false;
  if (chatFindBtn) chatFindBtn.setAttribute("aria-expanded", "true");
  chatFindInput.focus({ preventScroll: true });
  chatFindInput.select();
  if (chatFindInput.value.trim()) {
    if (!wasOpen || replacedFromSelection || !chatFindHits.length) runChatFind(true);
  } else {
    updateChatFindUi();
  }
}

function closeChatFind(restoreFocus = false) {
  if (!chatFindBar) return;
  if (chatFindTimer) {
    window.clearTimeout(chatFindTimer);
    chatFindTimer = 0;
  }
  const wasOpen = !chatFindBar.hidden;
  clearChatFindHighlights();
  chatFindBar.hidden = true;
  if (chatFindBtn) chatFindBtn.setAttribute("aria-expanded", "false");
  updateChatFindUi();
  if (restoreFocus && wasOpen) {
    promptInput.focus({ preventScroll: true });
  }
}

if (chatFindBtn) {
  chatFindBtn.onclick = () => {
    if (chatFindBar.hidden) openChatFind();
    else closeChatFind(true);
  };
}
if (chatFindPrevBtn) chatFindPrevBtn.onclick = () => stepChatFind(-1);
if (chatFindNextBtn) chatFindNextBtn.onclick = () => stepChatFind(1);
if (chatFindCloseBtn) chatFindCloseBtn.onclick = () => closeChatFind(true);
if (chatFindInput) {
  chatFindInput.addEventListener("compositionstart", () => { chatFindComposing = true; });
  chatFindInput.addEventListener("compositionend", () => {
    chatFindComposing = false;
    runChatFind(true);
  });
  chatFindInput.addEventListener("input", () => {
    if (chatFindComposing) return;
    if (chatFindTimer) window.clearTimeout(chatFindTimer);
    if (!chatFindInput.value.trim()) {
      chatFindTimer = 0;
      runChatFind(false);
      return;
    }
    chatFindTimer = window.setTimeout(() => runChatFind(true), 120);
  });
  chatFindInput.addEventListener("keydown", event => {
    if (event.isComposing) return;
    if (event.key === "Enter") {
      event.preventDefault();
      stepChatFind(event.shiftKey ? -1 : 1);
    } else if (event.key === "Escape") {
      event.preventDefault();
      closeChatFind(true);
    }
  });
}

document.addEventListener("keydown", event => {
  if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "f") {
    if (document.querySelector("dialog[open]")) return;
    event.preventDefault();
    openChatFind();
    return;
  }
  if (event.key === "F3" && chatFindBar && !chatFindBar.hidden && !document.querySelector("dialog[open]")) {
    event.preventDefault();
    stepChatFind(event.shiftKey ? -1 : 1);
    return;
  }
  if (event.key !== "Escape" || event.defaultPrevented) return;
  if (chatFindBar && !chatFindBar.hidden) {
    event.preventDefault();
    closeChatFind(true);
    return;
  }
  for (const [button, panel, setOpen] of chatPanels) {
    if (panel.hidden) continue;
    if (panel.contains(document.activeElement)) button.focus();
    setOpen(false);
  }
});
byId("closeSettings").onclick = () => settings.close();
settings.addEventListener("close", () => {
  apiKeyInput.value = "";
  visionProofs.clear();
  resetModelLookup();
  resetModelCheck();
});
fetchModelsBtn.onclick = lookupModels;
checkConnectivityBtn.onclick = () => runModelCheck("connectivity");
checkVisionBtn.onclick = () => runModelCheck("vision");
for (const field of [providerSelect, baseUrlInput, apiKeyInput, keyEnvInput, clearKeyCheck]) {
  field.addEventListener("input", resetModelLookup);
  field.addEventListener("input", resetModelCheck);
  field.addEventListener("input", () => visionProofs.clear());
}
modelInput.addEventListener("input", updateControls);
addModelBtn.onclick = () => {
  const model = modelInput.value.trim();
  if (!model) return;
  modelInput.value = "";
  addModels([model]);
  modelInput.focus();
};
modelInput.addEventListener("keydown", event => {
  if (event.key !== "Enter" || event.isComposing) return;
  event.preventDefault();
  addModelBtn.click();
});
modelResults.onchange = updateControls;
addCatalogModels.onclick = () => {
  addModels(Array.from(modelResults.querySelectorAll("input:checked"), input => input.value));
  profileModels.focus();
};
profileModels.onchange = () => {
  refreshContextBudget();
  resetModelCheck();
};
removeModelBtn.onclick = () => {
  const index = profileModels.selectedIndex;
  contextBudgetByModel.delete(profileModels.value);
  profileModels.remove(index);
  profileModels.selectedIndex = Math.min(index, profileModels.length - 1);
  refreshContextBudget();
  syncCatalogModels();
  resetModelCheck();
  (profileModels.value ? profileModels : modelInput).focus();
};
function positionModelMenu() {
  const { top, bottom, right } = currentModel.getBoundingClientRect();
  const gap = 8;
  const above = top - 2 * gap;
  const below = window.innerHeight - bottom - 2 * gap;
  const openAbove = above >= Math.min(300, below);
  modelMenu.style.maxHeight = Math.min(380, Math.max(120, openAbove ? above : below)) + "px";
  const measured = modelMenu.offsetWidth || Math.min(304, window.innerWidth - 2 * gap);
  const clampedLeft = Math.max(gap, Math.min(right - measured, window.innerWidth - measured - gap));
  modelMenu.style.left = clampedLeft + "px";
  modelMenu.style.top = openAbove ? "auto" : (bottom + gap) + "px";
  modelMenu.style.bottom = openAbove ? (window.innerHeight - top + gap) + "px" : "auto";
  modelMenu.dataset.side = openAbove ? "above" : "below";
}
modelMenu.addEventListener("beforetoggle", event => {
  const open = event.newState === "open";
  currentModel.setAttribute("aria-expanded", String(open));
  if (open) {
    positionModelMenu();
    requestAnimationFrame(() => { if (modelMenu.matches(":popover-open")) positionModelMenu(); });
  }
});
window.addEventListener("resize", () => {
  if (modelMenu.matches(":popover-open")) positionModelMenu();
  if (chatSkillMenu.matches(":popover-open")) positionSkillMenu();
});
chat.addEventListener("scroll", () => {
  if (modelMenu.matches(":popover-open")) positionModelMenu();
  if (chatSkillMenu.matches(":popover-open")) positionSkillMenu();
});
modelMenu.addEventListener("keydown", event => {
  const inPills = modelMenuEffortPills.contains(event.target);
  if (inPills && (event.key === "ArrowLeft" || event.key === "ArrowRight")) {
    const pills = Array.from(modelMenuEffortPills.querySelectorAll("button"));
    if (!pills.length) return;
    const idx = pills.indexOf(document.activeElement);
    const next = event.key === "ArrowRight" ? idx + 1 : idx - 1;
    event.preventDefault();
    pills[(next + pills.length) % pills.length].focus();
    return;
  }
  if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
  const buttons = Array.from(modelMenuList.querySelectorAll("button"));
  if (!buttons.length) return;
  const index = buttons.indexOf(document.activeElement);
  let next = event.key === "ArrowDown" ? index + 1 : index - 1;
  if (event.key === "Home") next = 0;
  if (event.key === "End") next = buttons.length - 1;
  event.preventDefault();
  buttons[(next + buttons.length) % buttons.length].focus();
});
profileSelect.onchange = () => showProfileEditor(profileSelect.value);
deleteProfileBtn.onclick = () => {
  const profile = modelState?.profiles?.find(item => item.id === profileSelect.value);
  if (!profile) return;
  deleteProfileForm.dataset.profileId = profile.id;
  byId("deleteProfileHint").textContent = `确定删除模型配置「${profile.name}」吗？已有会话的历史快照不受影响。`;
  deleteProfileDialog.showModal();
};
deleteProfileForm.onsubmit = event => {
  event.preventDefault();
  const profile_id = deleteProfileForm.dataset.profileId;
  deleteProfileDialog.close();
  if (!profile_id) return;
  requestSession({ type: "delete_profile", profile_id });
};
byId("settingsForm").onsubmit = event => {
  event.preventDefault();
  if (!profileName.value.trim()) {
    setConfigStatus("请输入配置名称。", true);
    profileName.focus();
    return;
  }
  if (!profileModels.value) {
    setConfigStatus("请先添加至少一个模型。", true);
    modelInput.focus();
    return;
  }
  if (contextBudgetSelect.value === "custom") {
    const parsedBudget = parseContextBudgetText(contextBudgetInput.value);
    if (parsedBudget !== null && (!Number.isInteger(parsedBudget) || parsedBudget < 4096 || parsedBudget > 2000000)) {
      setConfigStatus("上下文预算需为 4,096 ～ 2,000,000 之间的整数（支持如 128k、1m）。", true);
      contextBudgetInput.focus();
      return;
    }
    if (parsedBudget !== null && profileModels.value) {
      contextBudgetByModel.set(profileModels.value, parsedBudget);
    }
  }
  requestSession({
    type: "save_profile", ...connectionFields(),
    name: profileName.value.trim(),
    models: Array.from(profileModels.options, option => option.value),
    vision_proofs: Object.fromEntries(visionProofs),
    model_context_budgets: Object.fromEntries(contextBudgetByModel),
    model: profileModels.value,
    make_default: defaultProfileCheck.checked,
  });
};
byId("settingsForm").addEventListener("input", () => {
  setConfigStatus(running ? "本轮结束后可应用配置。" : "");
});
byId("permissionsForm").onsubmit = event => {
  event.preventDefault();
  requestSession({ type: "update_permissions", auto_approve: autoApproveCheck.checked });
};
autoApproveCheck.onchange = () => setPermissionStatus("");
let updateCheckInfo = null;
let updateRuntimeState = null;
let updatePollTimer = 0;
let updateAutoChecked = false;
let updateChecking = false;

function formatBytesMB(bytes) {
  if (!bytes || bytes <= 0) return "";
  return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}

function setUpdateIndicators(hasUpdate) {
  byId("settingsUpdateDot").hidden = !hasUpdate;
  byId("aboutUpdateDot").hidden = !hasUpdate;
}

function renderUpdateCard(errorText = "") {
  const card = byId("aboutUpdateCard");
  const badge = byId("aboutUpdateBadge");
  const msg = byId("aboutUpdateMessage");
  const checkBtn = byId("checkUpdateBtn");
  const progWrap = byId("aboutUpdateProgress");
  const bar = byId("aboutUpdateBar");
  const pct = byId("aboutUpdatePct");
  const summaryEl = byId("aboutUpdateSummary");
  const notesWrap = byId("aboutUpdateNotesWrap");
  const notesEl = byId("aboutUpdateNotes");
  const actions = byId("aboutUpdateActions");
  const installBtn = byId("installUpdateBtn");
  const openBtn = byId("openReleaseBtn");

  const renderUpdateSummaryList = items => {
    if (!summaryEl) return;
    summaryEl.replaceChildren();
    if (!Array.isArray(items) || !items.length) {
      summaryEl.hidden = true;
      return;
    }
    for (const item of items) {
      const li = element("li");
      if (typeof item === "string") {
        li.textContent = item;
      } else if (item && item.title) {
        li.append(element("strong", "", item.title));
        if (item.detail) {
          li.append(element("span", "about-update-summary-detail", `：${item.detail}`));
        }
      }
      if (li.childNodes.length || li.textContent) summaryEl.append(li);
    }
    summaryEl.hidden = !summaryEl.childElementCount;
  };

  const st = updateRuntimeState?.state || "idle";
  const busy = updateChecking || st === "downloading" || st === "extracting" || st === "applying";
  checkBtn.disabled = busy;
  checkBtn.textContent = updateChecking ? "检查中…" : "检查更新";

  const hasUpdate = Boolean(updateCheckInfo?.has_update);
  card.classList.toggle("has-update", hasUpdate);
  setUpdateIndicators(hasUpdate);
  msg.classList.toggle("is-error", Boolean(errorText) || st === "error");

  if (errorText) {
    badge.hidden = true;
    msg.textContent = errorText;
    renderUpdateSummaryList([]);
    progWrap.hidden = true;
    notesWrap.hidden = true;
    actions.hidden = false;
    installBtn.hidden = true;
    openBtn.dataset.url = updateCheckInfo?.release_url || "https://github.com/isGf/GameDevHarness/releases";
    return;
  }

  if (st === "downloading" || st === "extracting" || st === "ready_to_restart" || st === "applying" || st === "error") {
    badge.hidden = false;
    badge.classList.add("is-new");
    badge.textContent = "v" + (updateRuntimeState.version || updateCheckInfo?.latest_version || "");
    const dlText = updateRuntimeState.total_bytes
      ? `（${formatBytesMB(updateRuntimeState.downloaded_bytes)} / ${formatBytesMB(updateRuntimeState.total_bytes)}）`
      : "";
    msg.textContent = (updateRuntimeState.message || "") + (st === "downloading" ? dlText : "");
    renderUpdateSummaryList(updateCheckInfo?.summary || []);
    progWrap.hidden = !(st === "downloading" || st === "extracting");
    bar.style.width = Math.max(0, Math.min(100, Number(updateRuntimeState.percent) || 0)) + "%";
    pct.textContent = (Number(updateRuntimeState.percent) || 0) + "%";
    actions.hidden = false;
    openBtn.dataset.url = updateCheckInfo?.release_url || "https://github.com/isGf/GameDevHarness/releases";
    if (st === "ready_to_restart") {
      installBtn.hidden = false;
      installBtn.disabled = false;
      installBtn.textContent = `立即重启并更新到 v${updateRuntimeState.version}`;
    } else if (st === "error") {
      installBtn.hidden = !updateCheckInfo?.can_self_update;
      installBtn.disabled = false;
      installBtn.textContent = "重试下载";
    } else {
      installBtn.hidden = false;
      installBtn.disabled = true;
      installBtn.textContent = st === "applying" ? "正在重启…" : "正在准备更新…";
    }
    return;
  }

  progWrap.hidden = true;
  if (!updateCheckInfo) {
    badge.hidden = true;
    msg.textContent = "点击「检查更新」从 GitHub Releases 检查最新版本";
    renderUpdateSummaryList([]);
    notesWrap.hidden = true;
    actions.hidden = true;
    return;
  }

  openBtn.dataset.url = updateCheckInfo.release_url || "https://github.com/isGf/GameDevHarness/releases";
  if (hasUpdate) {
    badge.hidden = false;
    badge.classList.add("is-new");
    badge.textContent = `新版本 v${updateCheckInfo.latest_version}`;
    const sizeLabel = updateCheckInfo.asset_size ? ` · ${formatBytesMB(updateCheckInfo.asset_size)}` : "";
    msg.textContent = updateCheckInfo.can_self_update
      ? `发现新版本 v${updateCheckInfo.latest_version}${sizeLabel}，下载后自动替换并重启（历史数据与配置完整保留）`
      : `发现新版本 v${updateCheckInfo.latest_version}，${updateCheckInfo.self_update_reason || ""}`;
    renderUpdateSummaryList(updateCheckInfo.summary || []);
    if (updateCheckInfo.notes) {
      notesEl.textContent = updateCheckInfo.notes;
      notesWrap.hidden = false;
    } else {
      notesWrap.hidden = true;
    }
    actions.hidden = false;
    installBtn.hidden = !updateCheckInfo.can_self_update;
    installBtn.disabled = false;
    installBtn.textContent = `下载并更新到 v${updateCheckInfo.latest_version}`;
  } else {
    badge.hidden = false;
    badge.classList.remove("is-new");
    badge.textContent = "已是最新";
    msg.textContent = updateCheckInfo.no_releases
      ? `当前版本 v${updateCheckInfo.current_version}（GitHub Releases 暂未发布正式版本）`
      : `当前已是最新版本 v${updateCheckInfo.current_version}`;
    renderUpdateSummaryList([]);
    notesWrap.hidden = true;
    actions.hidden = false;
    installBtn.hidden = true;
  }
}

async function pollUpdateStatus() {
  clearTimeout(updatePollTimer);
  try {
    const res = await fetch("/api/update/status", { cache: "no-store" });
    if (!res.ok) return;
    updateRuntimeState = await res.json();
    renderUpdateCard();
    if (updateRuntimeState.state === "downloading" || updateRuntimeState.state === "extracting") {
      updatePollTimer = setTimeout(pollUpdateStatus, 400);
    }
  } catch {
    updatePollTimer = setTimeout(pollUpdateStatus, 1000);
  }
}

async function checkAppUpdate(silent = false) {
  if (updateChecking) return;
  updateChecking = true;
  let errorText = "";
  if (!silent) renderUpdateCard();
  try {
    const res = await fetch("/api/update/check", { cache: "no-store" });
    const data = await res.json();
    if (!res.ok) {
      if (!silent) errorText = data.error || "检查更新失败。";
      return;
    }
    updateCheckInfo = data;
    updateRuntimeState = data.status || updateRuntimeState;
    if (updateRuntimeState?.state === "downloading" || updateRuntimeState?.state === "extracting") {
      pollUpdateStatus();
    }
  } catch {
    if (!silent) errorText = "无法连接本地服务检查更新，请稍后重试。";
  } finally {
    updateChecking = false;
    if (!silent || updateCheckInfo) renderUpdateCard(errorText);
  }
}

byId("checkUpdateBtn").onclick = () => checkAppUpdate(false);
byId("installUpdateBtn").onclick = async () => {
  const st = updateRuntimeState?.state || "idle";
  const endpoint = st === "ready_to_restart" ? "/api/update/apply" : "/api/update/start";
  byId("installUpdateBtn").disabled = true;
  try {
    const res = await fetch(endpoint, { method: "POST", headers: { "Content-Type": "application/json" } });
    const data = await res.json();
    if (!res.ok) {
      renderUpdateCard(data.error || "操作失败。");
      return;
    }
    updateRuntimeState = data;
    renderUpdateCard();
    if (data.state === "downloading" || data.state === "extracting") {
      pollUpdateStatus();
    }
  } catch {
    renderUpdateCard("请求更新失败，请稍后重试。");
  }
};
byId("openReleaseBtn").onclick = async event => {
  const url = event.currentTarget.dataset.url || "https://github.com/isGf/GameDevHarness/releases";
  try {
    await fetch("/api/update/open-release", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
  } catch {}
};

function renderAboutInfo(info) {
  const copyBtn = byId("copyAboutInfoBtn");
  if (!info) {
    copyBtn.disabled = true;
    return;
  }
  byId("aboutVersion").textContent = "v" + (info.version || "0.1.0");
  byId("aboutRuntime").textContent = info.runtime || "—";
  byId("aboutPlatform").textContent = info.platform || "—";
  byId("aboutPython").textContent = info.python || "—";
  const mcpParts = [];
  if (info.unity_tool_count) mcpParts.push(`Unity ${info.unity_tool_count}`);
  if (info.blender_tool_count) mcpParts.push(`Blender ${info.blender_tool_count}`);
  byId("aboutUnityTools").textContent = mcpParts.length ? mcpParts.join(" · ") + " 工具" : "—";
  byId("aboutStorageRoot").textContent = info.storage_root || "—";
  const logRow = byId("aboutLogRow");
  if (info.log_file) {
    byId("aboutLogFile").textContent = info.log_file;
    logRow.hidden = false;
  } else {
    logRow.hidden = true;
  }
  copyBtn.disabled = false;
  if (!updateAutoChecked) {
    updateAutoChecked = true;
    checkAppUpdate(true);
  }
}

byId("compactContextBtn").onclick = () => {
  if (!ready || running || pending) return;
  setCompactStatus("正在调用当前模型生成摘要…", false);
  requestSession({ type: "compact_conversation" });
};
byId("copyPathBtn").onclick = event => copyText(dataPath.textContent, event.currentTarget);
byId("copyAboutInfoBtn").onclick = event => {
  const info = modelState?.app_info;
  if (!info) return;
  const lines = [
    `${info.name || "GameDevHarness"} v${info.version || "0.1.0"}`,
    `运行方式: ${info.runtime || "—"}`,
    `操作系统: ${info.platform || "—"}`,
    `Python: ${info.python || "—"}`,
    `当前模型: ${modelState?.provider || "—"} / ${modelState?.model || "—"}`,
    `Unity MCP: ${info.unity_tool_count ?? 0} 个内置工具`,
    `数据目录: ${info.storage_root || "—"}`,
  ];
  if (info.log_file) lines.push(`运行日志: ${info.log_file}`);
  copyText(lines.join("\n"), event.currentTarget);
};
for (const button of document.querySelectorAll("[data-prompt]")) {
  button.onclick = () => {
    promptInput.value = button.dataset.prompt;
    resizeComposer();
    promptInput.focus();
  };
}

function enhanceSelect(select) {
  if (!select || select.dataset.enhanced === "true") return;
  select.dataset.enhanced = "true";
  const wrap = element("span", "custom-select");
  const trigger = element("button", "button custom-select-btn");
  trigger.type = "button";
  const triggerId = (select.id || "select-" + Math.random().toString(36).slice(2, 8)) + "__trigger";
  const menuId = triggerId + "__menu";
  trigger.id = triggerId;
  trigger.setAttribute("popovertarget", menuId);
  trigger.setAttribute("aria-haspopup", "listbox");
  trigger.setAttribute("aria-expanded", "false");
  const describedBy = select.getAttribute("aria-describedby");
  if (describedBy) trigger.setAttribute("aria-describedby", describedBy);

  const labelSpan = element("span", "custom-select-label");
  const chevron = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  chevron.setAttribute("class", "agent-chevron");
  chevron.setAttribute("width", "12");
  chevron.setAttribute("height", "12");
  chevron.setAttribute("viewBox", "0 0 24 24");
  chevron.setAttribute("fill", "none");
  chevron.setAttribute("stroke", "currentColor");
  chevron.setAttribute("stroke-width", "2");
  chevron.setAttribute("stroke-linecap", "round");
  chevron.setAttribute("stroke-linejoin", "round");
  chevron.setAttribute("aria-hidden", "true");
  const chevronPath = document.createElementNS("http://www.w3.org/2000/svg", "path");
  chevronPath.setAttribute("d", "m6 9 6 6 6-6");
  chevron.append(chevronPath);
  trigger.append(labelSpan, chevron);

  const menu = element("div", "custom-select-menu");
  menu.id = menuId;
  menu.setAttribute("popover", "auto");
  menu.setAttribute("role", "listbox");

  select.parentNode.insertBefore(wrap, select);
  wrap.append(trigger, select);
  select.classList.add("native-select-hidden");
  select.tabIndex = -1;
  select.setAttribute("aria-hidden", "true");

  if (select.id) {
    const explicitLabel = document.querySelector(`label[for="${CSS.escape(select.id)}"]`);
    if (explicitLabel) explicitLabel.htmlFor = triggerId;
  }

  const hostDialog = select.closest("dialog");
  (hostDialog || document.body).append(menu);
  if (hostDialog) {
    hostDialog.addEventListener("close", () => {
      if (menu.matches(":popover-open")) menu.hidePopover();
    });
  }

  const valueDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  const indexDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "selectedIndex");
  const disabledDesc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "disabled");

  function isSelectDisabled() {
    return Boolean(disabledDesc.get.call(select)) || Boolean(select.closest("fieldset:disabled"));
  }

  function sync() {
    const options = select.options;
    const selected = options[indexDesc.get.call(select)] || options[0] || null;
    const empty = options.length === 0;
    const text = selected ? selected.textContent : "暂无可选项";
    labelSpan.textContent = text;
    trigger.title = empty ? "" : text;
    trigger.classList.toggle("is-empty", empty);
    trigger.disabled = empty || isSelectDisabled();
    if (trigger.disabled && menu.matches(":popover-open")) menu.hidePopover();
  }

  function positionMenu() {
    const rect = trigger.getBoundingClientRect();
    const gap = 6;
    const above = rect.top - 2 * gap;
    const below = window.innerHeight - rect.bottom - 2 * gap;
    const openAbove = below < 180 && above > below;
    const maxWidth = Math.min(window.innerWidth - 2 * gap, 420);
    const width = Math.min(Math.max(rect.width, 160), maxWidth);
    menu.style.width = width + "px";
    menu.style.maxHeight = Math.min(280, Math.max(110, openAbove ? above : below)) + "px";
    menu.style.left = Math.max(gap, Math.min(rect.left, window.innerWidth - width - gap)) + "px";
    menu.style.top = openAbove ? "auto" : (rect.bottom + gap) + "px";
    menu.style.bottom = openAbove ? (window.innerHeight - rect.top + gap) + "px" : "auto";
  }

  function renderOptions() {
    menu.replaceChildren();
    const currentValue = valueDesc.get.call(select);
    const currentIndex = indexDesc.get.call(select);
    Array.from(select.options).forEach((opt, idx) => {
      const btn = element("button", "button custom-select-option");
      btn.type = "button";
      btn.setAttribute("role", "option");
      const active = idx === currentIndex && opt.value === currentValue;
      btn.setAttribute("aria-pressed", String(active));
      btn.setAttribute("aria-selected", String(active));
      btn.disabled = opt.disabled;
      const textEl = element("span", "custom-select-option-label", opt.textContent);
      const checkEl = element("span", "custom-select-check", active ? "✓" : "");
      checkEl.setAttribute("aria-hidden", "true");
      btn.append(textEl, checkEl);
      btn.onclick = () => {
        const changed = valueDesc.get.call(select) !== opt.value || indexDesc.get.call(select) !== idx;
        indexDesc.set.call(select, idx);
        sync();
        menu.hidePopover();
        if (changed) {
          select.dispatchEvent(new Event("input", { bubbles: true }));
          select.dispatchEvent(new Event("change", { bubbles: true }));
        }
        trigger.focus({ preventScroll: true });
      };
      menu.append(btn);
    });
  }

  menu.addEventListener("beforetoggle", event => {
    const open = event.newState === "open";
    trigger.setAttribute("aria-expanded", String(open));
    if (open) {
      if (trigger.disabled) {
        event.preventDefault();
        return;
      }
      renderOptions();
      positionMenu();
      queueMicrotask(() => {
        const current = menu.querySelector('[aria-pressed="true"]') || menu.firstElementChild;
        current?.scrollIntoView({ block: "nearest" });
      });
    }
  });

  menu.addEventListener("keydown", event => {
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    const buttons = Array.from(menu.querySelectorAll("button:not(:disabled)"));
    if (!buttons.length) return;
    event.preventDefault();
    const index = buttons.indexOf(document.activeElement);
    let next = event.key === "ArrowDown" ? index + 1 : index - 1;
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = buttons.length - 1;
    buttons[(next + buttons.length) % buttons.length].focus();
  });

  trigger.addEventListener("keydown", event => {
    if ((event.key === "ArrowDown" || event.key === "ArrowUp") && !trigger.disabled && !menu.matches(":popover-open")) {
      event.preventDefault();
      menu.showPopover();
      const target = menu.querySelector('[aria-pressed="true"]') || menu.firstElementChild;
      target?.focus();
    }
  });

  const scrollHost = select.closest(".settings-panel, .chat-panel");
  if (scrollHost) {
    scrollHost.addEventListener("scroll", () => {
      if (menu.matches(":popover-open")) menu.hidePopover();
    }, { passive: true });
  }
  window.addEventListener("resize", () => {
    if (menu.matches(":popover-open")) positionMenu();
  });

  Object.defineProperty(select, "value", {
    configurable: true,
    get() { return valueDesc.get.call(this); },
    set(next) { valueDesc.set.call(this, next); sync(); },
  });
  Object.defineProperty(select, "selectedIndex", {
    configurable: true,
    get() { return indexDesc.get.call(this); },
    set(next) { indexDesc.set.call(this, next); sync(); },
  });
  Object.defineProperty(select, "disabled", {
    configurable: true,
    get() { return disabledDesc.get.call(this); },
    set(next) { disabledDesc.set.call(this, next); sync(); },
  });
  select.focus = opts => trigger.focus(opts);
  select.addEventListener("change", sync);

  const observer = new MutationObserver(sync);
  observer.observe(select, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["disabled"] });
  let fieldset = select.closest("fieldset");
  while (fieldset) {
    observer.observe(fieldset, { attributes: true, attributeFilter: ["disabled"] });
    fieldset = fieldset.parentElement?.closest("fieldset") || null;
  }
  sync();
}

function enhanceAllSelects() {
  for (const select of document.querySelectorAll("select")) enhanceSelect(select);
}

enhanceAllSelects();
setEmptyState(true);
updateControls();
loadAppearance();
connect();
