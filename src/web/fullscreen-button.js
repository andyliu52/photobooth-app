// Adds a full-screen button to the start screen, for touchscreens without a keyboard to press F11.
// Kept apart from the bundled frontend, which its build replaces. The backend adds this script to index.html.
(() => {
  if (!document.fullscreenEnabled) return; // for example iPhones

  const ENTER = 'M5 14H3v7h7v-2H5zM3 10h2V5h5V3H3zM19 19h-5v2h7v-7h-2zM14 3v2h5v5h2V3z';
  const EXIT = 'M3 16h5v5h2v-7H3zM8 8H3v2h7V3H8zM14 21h2v-5h5v-2h-7zM16 8V3h-2v7h7V8z';

  const style = document.createElement('style');
  style.textContent = `
    #fullscreen-button {
      position: fixed; right: 24px; bottom: 24px; z-index: 2000;
      width: 64px; height: 64px; padding: 14px;
      border: 0; border-radius: 50%; cursor: pointer;
      color: #fff; background: rgba(0, 0, 0, .45);
    }
    #fullscreen-button.active { opacity: .35; }
    #fullscreen-button[hidden] { display: none; }
    @media (max-width: 1023px) { #fullscreen-button { display: none; } }
  `;

  const button = document.createElement('button');
  button.id = 'fullscreen-button';
  button.type = 'button';
  button.innerHTML = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path/></svg>';

  const update = () => {
    const active = document.fullscreenElement !== null;
    button.hidden = !['', '#/'].includes(location.hash.split('?')[0]);
    button.classList.toggle('active', active);
    button.setAttribute('aria-label', active ? 'Exit full screen' : 'Full screen');
    button.querySelector('path').setAttribute('d', active ? EXIT : ENTER);
  };

  button.addEventListener('click', () => {
    const change = document.fullscreenElement
      ? document.exitFullscreen()
      : document.documentElement.requestFullscreen({ navigationUI: 'hide' });
    change.catch((error) => console.warn('could not change full screen', error));
    button.blur(); // a keyboard or remote trigger must not press it again
  });
  document.addEventListener('fullscreenchange', update);

  // The frontend's router changes the address without an event, so follow its calls as well.
  for (const name of ['pushState', 'replaceState']) {
    const original = history[name];
    history[name] = function (...args) {
      const result = original.apply(this, args);
      update();
      return result;
    };
  }
  addEventListener('popstate', update);
  addEventListener('hashchange', update);

  document.head.append(style);
  document.body.append(button);
  update();
})();
