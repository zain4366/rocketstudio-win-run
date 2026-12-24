"use strict";
// The shell puts the start-up error in the URL fragment (main.rs launch); older builds set
// window.__SHELL_ERROR with an initialisation script.
document.addEventListener("DOMContentLoaded", () => {
  let msg = typeof window.__SHELL_ERROR === "string" ? window.__SHELL_ERROR : "";
  if (!msg && location.hash.length > 1) {
    try { msg = decodeURIComponent(location.hash.slice(1)); } catch (e) { msg = location.hash.slice(1); }
  }
  if (msg) document.getElementById("msg").textContent = msg;
});
