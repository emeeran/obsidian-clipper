// Obsidian Clipper — sends the selection, title and URL of the current tab to
// the obsidian-clipper app (native messaging host), which saves it to Obsidian
// with the same citations, templates, notifications and offline queue as the CLI.

const HOST = "com.obsidian_clipper.host";

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: "clip",
      title: "Clip to Obsidian",
      contexts: ["selection", "page", "link"],
    });
    chrome.contextMenus.create({
      id: "clip-daily",
      title: "Clip to today's daily note",
      contexts: ["selection", "page", "link"],
    });
  });
});

chrome.action.onClicked.addListener((tab) => clip(tab, {}));
chrome.commands.onCommand.addListener((command, tab) => {
  if (command === "clip") clip(tab, {});
});
chrome.contextMenus.onClicked.addListener((info, tab) => {
  clip(tab, {
    daily: info.menuItemId === "clip-daily",
    selection: info.selectionText || "",
    url: info.linkUrl || "",
  });
});

// Which browser this is ("Google Chrome", "Brave", "Chromium", ...).
function browserName() {
  const brands = (navigator.userAgentData && navigator.userAgentData.brands) || [];
  const real = brands.map((b) => b.brand).filter((b) => !/not.?a.?brand/i.test(b));
  return real.find((b) => b !== "Chromium") || real[0] || "Chrome";
}

async function readSelection(tab) {
  try {
    const [result] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => String(window.getSelection() || ""),
    });
    return (result && result.result) || "";
  } catch (e) {
    return ""; // chrome:// pages, the Web Store, PDFs: no script access
  }
}

async function clip(tab, opts) {
  if (!tab || !tab.id) return;
  const text = opts.selection || (await readSelection(tab));
  const message = {
    type: "clip",
    text: text.trim(),
    title: tab.title || "",
    url: opts.url || tab.url || "",
    browser: browserName(),
    daily: !!opts.daily,
  };
  chrome.runtime.sendNativeMessage(HOST, message, (response) => {
    const error = chrome.runtime.lastError;
    if (error || !response || !response.ok) {
      const why = error
        ? `${error.message} — run: obsidian-clipper --install-extension`
        : (response && response.message) || "Capture failed";
      flash(tab.id, "!", "#c0392b", why);
    } else {
      flash(tab.id, "✓", "#7c3aed", response.message || "Clipped to Obsidian");
    }
  });
}

function flash(tabId, text, color, title) {
  chrome.action.setBadgeBackgroundColor({ tabId, color });
  chrome.action.setBadgeText({ tabId, text });
  chrome.action.setTitle({ tabId, title });
  setTimeout(() => {
    chrome.action.setBadgeText({ tabId, text: "" });
    chrome.action.setTitle({ tabId, title: "Clip selection to Obsidian" });
  }, 4000);
}
