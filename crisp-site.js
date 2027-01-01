// Optional. Load on the navigation page after the Crisp widget bootstrap.
// Only a public host is needed. Never pass the current URL or its parameters.
(function () {
  const host = window.location.hostname.toLowerCase();
  const sites = [
    "bnsrf.com", "www.bnsrf.com", "ym.bnsrf.com", "mm.bnsrf.com",
    "nx.bnsrf.com", "xhj.bnsrf.com"
  ];
  if (!sites.includes(host)) return;
  window.$crisp = window.$crisp || [];
  window.$crisp.push(["set", "session:data", [[["support_site_host", host]]]]);
})();
