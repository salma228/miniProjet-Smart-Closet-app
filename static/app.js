// Favourite / hide buttons and the outfit tabs
document.addEventListener('click', async e => {
  const tab = e.target.closest('.otab');
  if (tab) {
    document.querySelectorAll('.otab').forEach(x => x.setAttribute('aria-selected', x === tab));
    document.querySelectorAll('.opt').forEach(p => p.hidden = p.id !== tab.dataset.t);
    return;
  }
  const b = e.target.closest('.pref');
  if (!b) return;
  const on = b.getAttribute('aria-pressed') !== 'true';
  const fd = new FormData();
  fd.append('item_id', b.dataset.id);
  fd.append('pref', b.dataset.pref);
  fd.append('value', on ? '1' : '0');
  fd.append('csrf_token', document.querySelector('meta[name=csrf-token]').content);
  try {
    const r = await fetch('/api/pref', { method: 'POST', body: fd });
    if (!r.ok) return;
    document.querySelectorAll('.pref[data-id="' + b.dataset.id + '"][data-pref="' + b.dataset.pref + '"]')
      .forEach(x => x.setAttribute('aria-pressed', on));
    if (b.dataset.pref === 'blocked')
      document.querySelectorAll('[data-item="' + b.dataset.id + '"]').forEach(x => x.classList.toggle('is-hidden', on));
  } catch (err) { /* offline: nothing changes */ }
});