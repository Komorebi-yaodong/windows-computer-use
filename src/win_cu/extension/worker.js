const pages = new Map();       // tabId -> {token, groupId}
const windowGroups = new Map(); // windowId -> groupId
const pendingUploads = new Map(); // uploadId -> {tabId, files: [{name, type, size, chunks}]}
const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
let connection;

function badge(text, title) {
  chrome.action.setBadgeText({text});
  chrome.action.setTitle({title});
}

function removeOverlay() {
  if (typeof window.__wincuCleanup === "function") window.__wincuCleanup();
  document.getElementById("__wincu_host")?.remove();
  delete window.__wincuOverlayToken;
  delete window.__wincuCleanup;
}

function installOverlay(token) {
  if (!document.documentElement) return;
  if (window.__wincuOverlayToken === token && document.getElementById("__wincu_host")) return;
  if (typeof window.__wincuCleanup === "function") window.__wincuCleanup();
  document.getElementById("__wincu_host")?.remove();

  const host = document.createElement("div");
  host.id = "__wincu_host";
  host.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483647;";
  const shadow = host.attachShadow({mode: "open"});
  shadow.innerHTML = `
    <style>
      .frame { position:fixed; inset:0; box-shadow:inset 0 0 0 3px rgba(139,92,246,0.88); pointer-events:none; }
      .bar {
        position:fixed; top:10px; left:50%; transform:translateX(-50%);
        display:flex; align-items:center; gap:10px;
        padding:6px 12px 6px 14px; border-radius:999px;
        background:rgba(24,24,27,0.92); color:#fafafa;
        border:1px solid rgba(167,139,250,0.65);
        box-shadow:0 6px 20px rgba(0,0,0,0.28);
        font:500 12px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;
        pointer-events:auto; user-select:none;
      }
      .dot { width:8px; height:8px; border-radius:50%; background:#a78bfa; flex:none; }
      .btn {
        border:none; border-radius:999px; padding:3px 10px; cursor:pointer;
        background:#8b5cf6; color:#fff; font:600 12px/1.3 system-ui,sans-serif;
      }
      .btn:hover { background:#7c3aed; }
    </style>
    <div class="frame"></div>
    <div class="bar">
      <span class="dot"></span>
      <span>WinCU 正在操作此标签页 · 点击页面、按 Esc 或拖出分组即可接管</span>
      <button class="btn" type="button">接管此页</button>
    </div>
  `;

  let released = false;
  const cleanup = () => {
    window.removeEventListener("pointerdown", onUserAction, true);
    window.removeEventListener("keydown", onUserAction, true);
    host.remove();
    delete window.__wincuOverlayToken;
    delete window.__wincuCleanup;
  };
  const takeover = () => {
    if (released) return;
    released = true;
    cleanup();
    chrome.runtime.sendMessage({type: "takeover", token}).catch(() => {});
  };
  const onUserAction = event => {
    if (!event.isTrusted) return;
    takeover();
  };
  shadow.querySelector(".btn")?.addEventListener("click", event => {
    if (!event.isTrusted) return;
    event.stopPropagation();
    takeover();
  });
  window.addEventListener("pointerdown", onUserAction, true);
  window.addEventListener("keydown", onUserAction, true);
  document.documentElement.appendChild(host);
  window.__wincuOverlayToken = token;
  window.__wincuCleanup = cleanup;
}

function syncOverlay(tabId) {
  const entry = pages.get(tabId);
  if (!entry) return;
  chrome.scripting.executeScript({
    target: {tabId}, func: installOverlay, args: [entry.token]
  }).catch(() => {});
}

// Explicit takeover: dragging out of WinCU group, clicking/typing/Esc in page, or closing tab.
function release(tabId, {ungroup = false, clearOverlay = false} = {}) {
  const entry = pages.get(tabId);
  if (!entry) return;
  pages.delete(tabId);
  for (const [uid, up] of pendingUploads.entries()) {
    if (up.tabId === tabId) pendingUploads.delete(uid);
  }
  if (ungroup && entry.groupId != null) {
    chrome.tabs.ungroup(tabId).catch(() => {});
  }
  if (clearOverlay) {
    chrome.scripting.executeScript({target: {tabId}, func: removeOverlay}).catch(() => {});
  }
}

function releaseAll() {
  const tabIds = Array.from(pages.keys());
  for (const tabId of tabIds) {
    release(tabId, {ungroup: true, clearOverlay: true});
  }
  pendingUploads.clear();
  windowGroups.clear();
}

chrome.tabs.onRemoved.addListener(tabId => release(tabId));
chrome.tabs.onReplaced.addListener((added, removed) => release(removed));
chrome.tabs.onDetached.addListener(tabId => release(tabId, {clearOverlay: true}));
chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  const entry = pages.get(tabId);
  if (!entry) return;
  if ("groupId" in changeInfo && entry.groupId != null && changeInfo.groupId !== entry.groupId) {
    release(tabId, {clearOverlay: true});
    return;
  }
  if (changeInfo.status === "loading" || changeInfo.status === "complete") {
    syncOverlay(tabId);
  }
});
if (chrome.tabGroups?.onRemoved) {
  chrome.tabGroups.onRemoved.addListener(group => {
    for (const [winId, gid] of windowGroups.entries()) {
      if (gid === group.id) windowGroups.delete(winId);
    }
  });
}
chrome.runtime.onMessage.addListener((message, sender) => {
  const tabId = sender.tab?.id;
  if (message?.type !== "takeover" || tabId == null) return;
  const entry = pages.get(tabId);
  if (!entry || entry.token !== message.token) return;
  release(tabId, {ungroup: true, clearOverlay: false});
});

function toggleConnection() {
  if (connection) {
    connection.disconnect();
    connection = undefined;
    releaseAll();
    badge("", "连接 Windows Computer Use 后台标签页");
    return;
  }
  const port = chrome.runtime.connectNative("io.github.windows_computer_use.browser");
  connection = port;
  port.onDisconnect.addListener(() => {
    const reason = chrome.runtime.lastError?.message;
    if (connection !== port) return;
    connection = undefined;
    releaseAll();
    badge("!", reason || "连接已断开，请确认本机桥接已安装且其他浏览器未连接。");
  });
  port.onMessage.addListener(async message => {
    if (connection !== port) return;
    if (message.fatal) {
      toggleConnection();
      badge("!", "请求超时或响应异常。请检查页面状态后重新连接。");
      return;
    }
    if (message.ready) {
      badge("ON", "后台标签页已连接，点击断开并释放所有标签页");
      return;
    }
    const reply = {id: message.id};
    try {
      reply.result = await execute(message, port);
    } catch (error) {
      reply.error = error.message;
    }
    if (connection === port) port.postMessage(reply);
  });
}
chrome.action.onClicked.addListener(toggleConnection);

function webURL(value) {
  const url = new URL(value);
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) {
    throw new Error("Expected HTTP(S) URL without embedded credentials");
  }
  return url.href;
}

async function ensureGroup(tab) {
  if (!chrome.tabs.group) return null;
  let gid = windowGroups.get(tab.windowId);
  if (gid != null) {
    try {
      await chrome.tabs.group({groupId: gid, tabIds: [tab.id]});
      return gid;
    } catch {
      windowGroups.delete(tab.windowId);
    }
  }
  try {
    gid = await chrome.tabs.group({tabIds: [tab.id]});
    if (chrome.tabGroups?.update) {
      await chrome.tabGroups.update(gid, {title: "WinCU", color: "purple", collapsed: false});
    }
    windowGroups.set(tab.windowId, gid);
    return gid;
  } catch {
    return null;
  }
}

async function execute(command, port) {
  const {op, tabId, token} = command;
  if (op === "open") {
    const tab = await chrome.tabs.create({url: webURL(command.url), active: false});
    if (tab.active || connection !== port) throw new Error("Background tab unavailable");
    const groupId = await ensureGroup(tab);
    if (connection !== port) throw new Error("Background tab unavailable");
    const key = crypto.randomUUID();
    pages.set(tab.id, {token: key, groupId});
    syncOverlay(tab.id);
    return {tabId: tab.id, token: key};
  }
  const entry = pages.get(tabId);
  if (!token || !entry || entry.token !== token) throw new Error("Tab closed or taken over by user");
  const tab = await chrome.tabs.get(tabId);
  if (entry.groupId != null && tab.groupId !== entry.groupId) {
    release(tabId, {clearOverlay: true});
    throw new Error("Tab taken over by user");
  }
  if (op === "close") {
    release(tabId);
    await chrome.tabs.remove(tabId);
    return;
  }
  if (op === "upload_begin") {
    const files = Array.isArray(command.files) ? command.files : [];
    const total = files.reduce((acc, f) => acc + (Number(f.size) || 0), 0);
    if (!command.uploadId || !files.length || total > MAX_UPLOAD_BYTES) {
      throw new Error("Invalid or oversized upload");
    }
    pendingUploads.set(command.uploadId, {
      tabId,
      files: files.map(f => ({name: String(f.name || "file"), type: String(f.type || "application/octet-stream"), chunks: []})),
    });
    return {ok: true};
  }
  if (op === "upload_chunk") {
    const up = pendingUploads.get(command.uploadId);
    if (!up || up.tabId !== tabId) throw new Error("Unknown upload session");
    const slot = up.files[command.fileIndex];
    if (!slot || typeof command.data !== "string") throw new Error("Invalid upload chunk");
    slot.chunks.push(command.data);
    return {ok: true};
  }
  if (op === "upload_abort") {
    const up = pendingUploads.get(command.uploadId);
    if (up && up.tabId === tabId) pendingUploads.delete(command.uploadId);
    return {ok: true};
  }
  if (op === "goto") command.url = webURL(command.url);
  if (tab.frozen || tab.discarded) throw new Error("Background tab frozen or discarded");
  if (tab.status !== "complete" || tab.pendingUrl) return {loading: true};
  webURL(tab.url);
  syncOverlay(tabId);
  let execCommand = command;
  if (op === "upload_commit") {
    const up = pendingUploads.get(command.uploadId);
    if (!up || up.tabId !== tabId) throw new Error("Unknown upload session");
    execCommand = {op: "upload", target: command.target || "", files: up.files};
  }
  const [{result}] = await chrome.scripting.executeScript({
    target: {tabId}, func: inPage, args: [execCommand]
  });
  if (op === "upload_commit" && result && !result.missing && !result.loading) {
    pendingUploads.delete(command.uploadId);
  }
  if (!result) throw new Error("Page changed during action. Check state before continuing.");
  if (result.error) throw new Error(result.error);
  return result;
}

// Runs in Chrome's isolated world in the main frame. Never evaluate caller code.
function inPage({op, target, value, limit, url, files}) {
  if (op === "goto") {
    location.assign(url);
    return {};
  }
  if (op === "upload") {
    const css = target && target.startsWith("css=");
    let matches;
    try {
      const nodes = Array.from(document.querySelectorAll(css ? target.slice(4) : "input[type=file]"));
      matches = nodes.filter(node => {
        if (!node.matches("input[type=file]") || node.disabled) return false;
        if (!target || css) return true;
        const lbl = (node.getAttribute("aria-label") || node.labels?.[0]?.textContent ||
          node.title || node.name || node.accept || "").trim();
        return lbl === target;
      });
    } catch {
      return {error: "Invalid CSS selector"};
    }
    if (!matches.length) return {missing: true};
    if (matches.length !== 1) return {error: "Ambiguous target; supply a unique css= selector"};
    const input = matches[0];
    if (files.length > 1 && !input.multiple) {
      return {error: "File input does not accept multiple files"};
    }
    const dt = new DataTransfer();
    const names = [];
    for (const item of files) {
      const parts = item.chunks.map(b64 => {
        const bin = atob(b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        return bytes;
      });
      dt.items.add(new File(parts, item.name, {type: item.type, lastModified: Date.now()}));
      names.push(item.name);
    }
    input.files = dt.files;
    input.dispatchEvent(new Event("input", {bubbles: true}));
    input.dispatchEvent(new Event("change", {bubbles: true}));
    return {files: names};
  }
  const controls = "button,a[href],input,textarea,select,[role=button],[role=link],[role=menuitem],[role=menuitemradio],[role=menuitemcheckbox],[role=option],[role=tab],[role=textbox],[contenteditable=true],[contenteditable='']";
  const skipTags = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "SVG", "HEAD"]);
  const blockTags = new Set([
    "DIV", "P", "LI", "TR", "SECTION", "ARTICLE", "HEADER", "FOOTER", "MAIN",
    "ASIDE", "NAV", "H1", "H2", "H3", "H4", "H5", "H6", "BR", "HR", "TABLE"
  ]);
  const visible = el => el.getClientRects().length && getComputedStyle(el).visibility === "visible";
  const readText = (root, maxLen) => {
    if (!root || maxLen <= 0) return "";
    const raw = root.innerText || "";
    if (!root.children?.length && raw.trim()) return raw.slice(0, maxLen);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (node.nodeType === 1) {
          if (node.id === "__wincu_host" || skipTags.has(node.tagName) || node.hidden) {
            return NodeFilter.FILTER_REJECT;
          }
          if (getComputedStyle(node).display === "none") return NodeFilter.FILTER_REJECT;
          return blockTags.has(node.tagName) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
        }
        return node.nodeValue && node.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
      }
    });
    let out = "", needBreak = false;
    while (walker.nextNode() && out.length < maxLen) {
      const node = walker.currentNode;
      if (node.nodeType === 1) {
        if (out && !out.endsWith("\n")) needBreak = true;
        continue;
      }
      const parent = node.parentElement;
      if (parent && getComputedStyle(parent).visibility !== "visible") continue;
      const chunk = node.nodeValue.replace(/\s+/g, " ").trim();
      if (!chunk) continue;
      if (needBreak) { out += "\n"; needBreak = false; }
      else if (out && !out.endsWith("\n") && !out.endsWith(" ")) out += " ";
      out += chunk;
    }
    return (out.length > raw.trim().length ? out : raw).slice(0, maxLen);
  };
  const label = el => (el.getAttribute("aria-label") || (el.labels?.[0] && readText(el.labels[0], 200)) ||
    el.placeholder || readText(el, 200) || (["button", "submit"].includes(el.type) && el.value) ||
    el.title || el.name || "").trim();
  const info = {title: document.title, url: location.href};
  if (op === "snapshot") {
    const isFileInput = el => el.matches("input[type=file]:not(:disabled)");
    const elements = Array.from(document.querySelectorAll(controls))
      .filter(el => visible(el) || isFileInput(el))
      .slice(0, 100);
    return {...info, elements: elements.map(el => ({
      role: el.getAttribute("role") || el.type || el.localName,
      name: label(el).slice(0, 120),
      ...(el.id && {selector: "css=#" + CSS.escape(el.id)}),
      ...(isFileInput(el) && el.accept && {accept: el.accept}),
      ...(isFileInput(el) && el.multiple && {multiple: true}),
      ...(el.matches(":disabled") && {disabled: true})
    })), text: readText(document.body, limit)};
  }
  if (op === "wait_text") {
    const bodyText = document.body?.innerText || "";
    return {found: bodyText.includes(value) || readText(document.body, 200000).includes(value)};
  }
  if (op === "scroll" && !target) {
    const before = window.scrollY;
    window.scrollBy({top: value, behavior: "instant"});
    if (window.scrollY !== before || document.documentElement.scrollHeight > window.innerHeight + 2) {
      return {y: window.scrollY};
    }
    let best = null, bestArea = 0;
    for (const node of document.querySelectorAll("div,main,section,[role=main]")) {
      if (node.scrollHeight <= node.clientHeight + 20 || !visible(node)) continue;
      const oy = getComputedStyle(node).overflowY;
      if (!["auto", "scroll", "overlay"].includes(oy)) continue;
      const area = node.clientWidth * node.clientHeight;
      if (area > bestArea) { best = node; bestArea = area; }
    }
    if (best) {
      best.scrollBy({top: value, behavior: "instant"});
      return {y: best.scrollTop};
    }
    return {y: window.scrollY};
  }
  let el = document.body;
  if (target) {
    const css = target.startsWith("css=");
    let matches;
    try {
      matches = Array.from(document.querySelectorAll(css ? target.slice(4) : controls))
        .filter(node => visible(node) && (css || label(node) === target));
    } catch {
      return {error: "Invalid CSS selector"};
    }
    if (!matches.length) return {missing: true};
    if (matches.length !== 1) return {error: "Ambiguous target; supply a unique css= selector"};
    el = matches[0];
  }
  if (op === "scroll") {
    el.scrollBy({top: value, behavior: "instant"});
    return {y: el.scrollTop};
  }
  if (op === "text") return {text: readText(el, limit)};
  if (!target || el.matches(":disabled,[aria-disabled=true],input[type=password],input[type=file]")) {
    return {error: "Missing or unsupported target"};
  }
  if (op === "click") {
    const link = el.closest("a[href]");
    if (link && (!/^https?:$/.test(link.protocol) || link.hasAttribute("download"))) {
      return {error: "Unsupported link or download"};
    }
    const base = document.querySelector("base[target]")?.target;
    const otherTab = name => name && !["_self", "_top", "_parent"].includes(name.toLowerCase());
    const button = el.closest("button,input");
    if (button?.form && otherTab(button.formTarget || button.form.target || base)) {
      return {error: "Form targets another tab"};
    }
    if (link && otherTab(link.target || base)) location.assign(link.href);
    else el.click();
    return {};
  }
  if (op === "fill") {
    const dispatchPaste = node => {
      try {
        const dt = new DataTransfer();
        dt.setData("text/plain", value);
        const ev = new ClipboardEvent("paste", {clipboardData: dt, bubbles: true, cancelable: true});
        return !node.dispatchEvent(ev); // true if editor called preventDefault() and handled paste
      } catch {
        return false;
      }
    };
    if (el.isContentEditable) {
      el.focus();
      const selection = window.getSelection();
      if (selection) {
        const range = document.createRange();
        range.selectNodeContents(el);
        selection.removeAllRanges();
        selection.addRange(range);
      }
      const handledByPaste = dispatchPaste(el);
      if (!handledByPaste) {
        document.execCommand?.("insertText", false, value);
        if (value.trim() && !el.textContent.trim()) {
          el.textContent = value;
          el.dispatchEvent(new InputEvent("input", {bubbles: true, inputType: "insertText", data: value}));
        }
      }
      el.dispatchEvent(new Event("change", {bubbles: true}));
      return {};
    }
    if (el.readOnly || !el.matches("textarea,input:is([type=text],[type=search],[type=email],[type=url],[type=tel],[type=number],:not([type]))")) {
      return {error: "Expected an editable text field"};
    }
    if (el.localName === "textarea" && el.closest(".CodeMirror")) {
      el.focus();
      if (dispatchPaste(el)) return {};
    }
    el.value = value;
    el.dispatchEvent(new InputEvent("input", {bubbles: true, inputType: "insertText", data: value}));
    el.dispatchEvent(new Event("change", {bubbles: true}));
    return {};
  }
  return {error: "Unsupported browser action"};
}
