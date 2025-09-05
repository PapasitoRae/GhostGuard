// Minimal background to keep service worker alive and ready for future badge updates.
chrome.runtime.onInstalled.addListener(() => {
  console.log("GhostGuard installed.");
});
