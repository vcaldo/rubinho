(() => {
  const el = selector => document.querySelector(selector);
  const course = el('#course');
  course.onchange = () => {
    const page = location.pathname === '/leaderboard' ? '/leaderboard' : '/';
    location.assign(page + '?' + course.value);
  };
  window.addEventListener('pageshow', () => { course.value = course.querySelector('[selected]').value; });
  el(location.pathname === "/leaderboard" ? "#ranking" : "#library").setAttribute(
    "aria-current", ["/", "/leaderboard"].includes(location.pathname) ? "page" : "location");
  const dialog = el('#downloads');
  el('#recorder').onclick = () => {
    dialog.showModal();
    dialog.scrollTop = 0;
  };
  el('#close').onclick = () => dialog.close();
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const box = dialog.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right ||
        event.clientY < box.top || event.clientY > box.bottom) dialog.close();
  });
})();
