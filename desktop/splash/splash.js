// The window puts a message after # when the service cannot start.
function show() {
  const why = decodeURIComponent(location.hash.slice(1));
  document.getElementById('why').textContent = why;
  document.getElementById('fault').hidden = !why;
  document.getElementById('wait').hidden = !!why;
}
addEventListener('hashchange', show);
show();
