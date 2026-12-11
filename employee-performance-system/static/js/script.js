const COL = {teal:'#0E7C74', amber:'#C98A0B', coral:'#BF4437', ink:'#13232B', grey:'#8CA0A8'};
if (window.Chart) {
  Chart.defaults.font.family = "'IBM Plex Sans', sans-serif"; Chart.defaults.color = '#566870';
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) Chart.defaults.animation = false;
}
function draw(id, type, labels, sets, opts) {
  const el = document.getElementById(id); if (!el || !window.Chart) return;
  new Chart(el, {type, data: {labels, datasets: sets},
    options: Object.assign({responsive: true, maintainAspectRatio: false, plugins: {legend: {display: sets.length > 1}}}, opts || {})});
}
const askForm = document.getElementById('ask-form');
if (askForm) askForm.addEventListener('submit', async e => {
  e.preventDefault();
  const out = document.getElementById('ask-reply'), q = document.getElementById('ask-q').value;
  const r = await fetch('/api/ask', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF': document.querySelector('meta[name=csrf]').content}, body: JSON.stringify({question: q})});
  out.textContent = r.ok ? (await r.json()).answer : 'Could not get an answer. Try again.'; out.style.display = 'block';
});
