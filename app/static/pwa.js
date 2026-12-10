/* Café POS — PWA registration + discreet "Installer l'app" button.
   Loaded by both caisse.html and serveur.html. The button (#install-btn)
   only appears when the browser offers installation (beforeinstallprompt)
   and hides once installed / running standalone. Note: on plain http://
   LAN addresses some browsers never offer install (secure-context rule);
   "Ajouter à l'écran d'accueil" from the browser menu still works. */
(function () {
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js", { scope: "/" })
        .catch(() => { /* non-secure context or unsupported: app still works */ });
    });
  }

  const btn = document.getElementById("install-btn");
  if (!btn) return;
  let deferred = null;

  const standalone = window.matchMedia("(display-mode: standalone)").matches ||
    window.navigator.standalone === true;
  if (standalone) { btn.hidden = true; return; }

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferred = e;
    btn.hidden = false;
  });

  btn.addEventListener("click", async () => {
    if (!deferred) return;
    deferred.prompt();
    try { await deferred.userChoice; } catch (_) { /* dismissed */ }
    deferred = null;
    btn.hidden = true;
  });

  window.addEventListener("appinstalled", () => {
    deferred = null;
    btn.hidden = true;
  });
})();
