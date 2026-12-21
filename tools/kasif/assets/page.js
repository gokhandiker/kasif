/* kasif page behaviour. No data lives here: everything is server-rendered HTML. */
(() => {
  const links = [...document.querySelectorAll('nav.toc ol a')];
  const byId = new Map(links.map(a => [a.getAttribute('href').slice(1), a]));
  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver(es => {
      for (const e of es) if (e.isIntersecting) {
        links.forEach(a => a.classList.remove('on'));
        const a = byId.get(e.target.id); if (a) a.classList.add('on');
      }
    }, { rootMargin: '-20% 0px -70% 0px' });
    document.querySelectorAll('main section[id]').forEach(s => io.observe(s));
  }
  const press = (group, btn) => { group.querySelectorAll('.chip').forEach(c => c.setAttribute('aria-pressed', String(c === btn))); };
  document.querySelectorAll('.chips[data-switch]').forEach(group => {
    const key = group.dataset.switch;
    group.addEventListener('click', ev => {
      const btn = ev.target.closest('.chip'); if (!btn) return;
      press(group, btn);
      document.querySelectorAll(`[data-group="${key}"]`).forEach(p => { p.hidden = p.dataset.val !== btn.dataset.val; });
    });
  });
  document.querySelectorAll('.chips[data-filter]').forEach(group => {
    const table = document.getElementById(group.dataset.filter);
    group.addEventListener('click', ev => {
      const btn = ev.target.closest('.chip'); if (!btn || !table) return;
      press(group, btn);
      table.querySelectorAll('tbody tr').forEach(r => { r.hidden = btn.dataset.val !== 'all' && r.dataset.v !== btn.dataset.val; });
    });
  });
  document.querySelectorAll('.viz').forEach(viz => {
    const tip = viz.querySelector('.tip');
    viz.querySelectorAll('[data-tip]').forEach(node => {
      node.addEventListener('mousemove', ev => {
        if (!tip) return;
        const b = viz.getBoundingClientRect();
        tip.textContent = node.dataset.tip;
        tip.style.left = (ev.clientX - b.left + 12) + 'px';
        tip.style.top = (ev.clientY - b.top - 30) + 'px';
        tip.style.opacity = 1;
      });
      node.addEventListener('mouseleave', () => { if (tip) tip.style.opacity = 0; });
    });
    const btn = viz.querySelector('.tbtn');
    if (btn) btn.addEventListener('click', () => {
      const chart = viz.querySelector('.bars'), table = viz.querySelector('.vtable');
      const showTable = table.hidden;
      table.hidden = !showTable; chart.hidden = showTable;
      btn.setAttribute('aria-pressed', String(showTable));
      btn.textContent = showTable ? btn.dataset.chart : btn.dataset.table;
    });
  });
})();
