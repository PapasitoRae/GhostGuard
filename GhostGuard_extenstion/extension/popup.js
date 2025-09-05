const ATS_URL_RE =
  /(boards\.greenhouse\.io\/.+\/jobs\/\d+|jobs\.lever\.co\/[^/]+\/[A-Za-z0-9\-]+|\.icims\.com\/jobs\/\d+)/i;

// Fixed API base (hidden from UI). Change here later if you deploy.
const DEFAULT_API = "https://ghostguard-api.onrender.com";

const els = {
  input: document.getElementById("url"),
  check: document.getElementById("check"),
  res: document.getElementById("result"),
  label: document.getElementById("label"),
  provider: document.getElementById("provider"),
  prob: document.getElementById("prob"),
  evidence: document.getElementById("evidence"),
  raw: document.getElementById("raw"),
  chip: document.getElementById("statusChip"),
  themeToggle: document.getElementById("themeToggle"),
};

function setBadge(label) {
  els.label.className = "badge";
  if (/Likely scam/i.test(label)) els.label.classList.add("bad");
  else if (/Likely real/i.test(label)) els.label.classList.add("ok");
  else if (/Likely ghost/i.test(label)) els.label.classList.add("warn");
  els.label.textContent = label || "?";
}

function setChip(text) {
  els.chip.textContent = text;
}

function evidenceList(items) {
  return (items || []).map((x) => `<li>${x}</li>`).join("");
}

async function analyze(url) {
  const endpoint = `${DEFAULT_API.replace(/\/+$/, "")}/analyze_url`;
  const res = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
  if (!res.ok) throw new Error(`API ${res.status}: ${await res.text()}`);
  return await res.json();
}

async function runAnalysis() {
  const url = els.input.value.trim();
  if (!/^https?:\/\//i.test(url)) {
    setChip("Invalid URL");
    return;
  }

  setChip("Analyzing...");
  els.res.hidden = true;
  try {
    const data = await analyze(url);
    setChip("Done");
    els.res.hidden = false;
    setBadge(data.label || "?");
    els.provider.textContent = `provider: ${data.ats_provider ?? "-"}`;
    els.prob.textContent = `scam prob: ${data.scam_prob ?? "-"}`;
    els.evidence.innerHTML = evidenceList(data.evidence);
    els.raw.textContent = JSON.stringify(data, null, 2);
  } catch (e) {
    setChip("Error");
    els.res.hidden = false;
    setBadge("Error");
    els.provider.textContent = "provider: -";
    els.prob.textContent = "scam prob: -";
    els.evidence.innerHTML = `<li>${e.message}</li>`;
    els.raw.textContent = "";
  }
}

// Analyze button click
els.check.onclick = runAnalysis;

// 🔑 Enter key triggers analysis too
els.input.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    runAnalysis();
  }
});

// Prefill current tab URL only if it looks like an ATS job link
chrome.tabs.query({ active: true, currentWindow: true }, async (tabs) => {
  const tab = tabs?.[0];
  const url = tab?.url || "";

  // Respect system preference initially
  const systemDark =
    window.matchMedia &&
    window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.body.classList.toggle("dark", systemDark);

  // Restore user override
  chrome.storage.sync.get({ forcedDark: null }, ({ forcedDark }) => {
    if (forcedDark !== null) {
      document.body.classList.toggle("dark", !!forcedDark);
      els.themeToggle.checked = !!forcedDark;
    } else {
      els.themeToggle.checked = systemDark;
    }
  });

  // Only prefill if it's a recognized ATS job posting
  if (ATS_URL_RE.test(url)) {
    els.input.value = url;
    els.check.click();
  }
});

// Theme toggle (store preference)
els.themeToggle.addEventListener("change", async (e) => {
  const on = e.target.checked;
  document.body.classList.toggle("dark", on);
  chrome.storage.sync.set({ forcedDark: on });
});
