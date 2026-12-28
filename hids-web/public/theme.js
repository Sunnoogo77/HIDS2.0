try {
  const theme = localStorage.getItem("hids.theme");
  if (theme) document.documentElement.dataset.theme = theme;
} catch { /* stockage refusé : on garde le thème du système */ }
