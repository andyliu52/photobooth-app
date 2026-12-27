// Paid sessions: covers the app until a receipt number or a staff code unlocks it, and shows what is left of the session.
// The backend enforces the limits, this script only shows them. It does nothing unless paid sessions are enabled.
// Kept apart from the bundled frontend, which its build replaces. The backend adds this script to index.html.
// It has to load after background-picker.js, so that it sees a photo request before that asks for a scene.
(() => {
  const POLL = 2000; // ms
  const TOUCH_EVERY = 5000; // ms
  const WARN_BELOW = 30; // seconds
  const MAX_LENGTH = 8;
  const NOTICE_CLOSES_AFTER = 8000; // ms
  const ADMIN_TAPS = 5;
  const ADMIN_MAX_GAP = 500; // ms, same as the invisible admin button of the app
  const ROWS = ['1234567890', 'QWERTYUIOP', 'ASDFGHJKL', 'ZXCVBNM'];
  const nextFetch = window.fetch.bind(window); // the other scripts
  let status = { enabled: false, locked: false };
  let code = '';
  let busy = false;
  let lastTouch = 0;
  const printed = new Set(); // ids of photos, which cannot be retaken anymore
  let timer;

  const style = document.createElement('style');
  style.textContent = `
    #payment-lock, #payment-notice, #payment-bar { font-family: inherit; color: var(--gg-bronze, #222); touch-action: manipulation; user-select: none; }
    #payment-lock {
      position: fixed; inset: 0; z-index: 8000; display: flex; flex-direction: column; align-items: center; justify-content: center;
      gap: 2.4vmin; padding: 3vmin; text-align: center; background: var(--gg-cream, #fff);
    }
    #payment-lock .logo { font-size: 7vmin; min-height: 1em; }
    #payment-lock h1, #payment-notice p:first-child { margin: 0; letter-spacing: 0; font: 400 5.4vmin/1.25 "Playfair Display", serif; }
    #payment-lock p { margin: 0; font-size: 3vmin; line-height: 1.35; }
    #payment-lock .code {
      display: flex; align-items: center; justify-content: center; width: 62vmin; height: 11vmin; border-radius: 1.8vmin;
      font-size: 7vmin; font-weight: 500; letter-spacing: .16em; text-indent: .16em; background: var(--gg-cream-dark, #ddd);
    }
    #payment-lock .message { min-height: 2.7em; max-width: 120vmin; display: flex; align-items: center; font-weight: 500; }
    #payment-lock .keys { display: flex; flex-direction: column; gap: 1.2vmin; }
    #payment-lock .keys div { display: flex; justify-content: center; gap: 1.2vmin; }
    #payment-lock button, #payment-bar button, #payment-notice button {
      font: inherit; font-weight: 500; line-height: 1.2; cursor: pointer; border: 0; border-radius: 1.4vmin; touch-action: manipulation;
      color: var(--gg-cream, #fff); background: var(--gg-bronze, var(--q-primary, #333));
    }
    #payment-lock .keys button { width: 8.4vmin; height: 8.4vmin; padding: 0; font-size: 4vmin; color: inherit; background: var(--gg-cream-dark, #ddd); }
    #payment-lock .keys button.wide { width: 18vmin; font-size: 3vmin; }
    #payment-lock .keys button.start { color: var(--gg-cream, #fff); background: var(--gg-bronze, var(--q-primary, #333)); }
    #payment-lock button:disabled { opacity: .45; }
    #payment-lock button:active, #payment-bar button:active { outline: .7vmin solid var(--gg-gold, var(--q-secondary, #888)); outline-offset: -.7vmin; }
    #payment-bar {
      position: fixed; left: 2.4vmin; bottom: 2.4vmin; z-index: 6000; display: flex; align-items: center; gap: 2.4vmin; padding: 1.2vmin 1.2vmin 1.2vmin 2.4vmin;
      border-radius: 1.8vmin; font-size: 2.6vmin; line-height: 1.3; background: var(--gg-cream-dark, #ddd);
    }
    #payment-bar button { padding: 1.7vmin 3vmin; }
    /* not during the countdown, when the start screen has no text */
    body:not(:has(#frontpage_text, #gallery-toolbar)) #payment-bar:not(.warning) { display: none; }
    #payment-bar.warning { left: 50%; top: 2.4vmin; bottom: auto; transform: translateX(-50%); white-space: nowrap; z-index: 7700; color: var(--gg-cream, #fff); background: var(--gg-bronze, #333); font-size: 4vmin; }
    #payment-bar.warning button { display: none; }
    #payment-bar.warning { padding: 2.4vmin 3vmin; }
    body.payment-no-retakes #gallery-toolbar .action-buttons .action-buttons .action-button { display: none; } /* Retake */
    #payment-notice { position: fixed; inset: 0; z-index: 7600; display: flex; align-items: center; justify-content: center; background: rgb(0 0 0 / 55%); }
    #payment-notice div {
      display: flex; flex-direction: column; align-items: center; gap: 4vmin; max-width: 90vmin; padding: 5vmin; text-align: center;
      border-radius: 2.4vmin; background: var(--gg-cream, #fff);
    }
    #payment-notice p { margin: 0; font-size: 3.4vmin; line-height: 1.4; white-space: pre-line; }
    #payment-notice footer { display: flex; flex-direction: row-reverse; gap: 2.4vmin; }
    #payment-notice button { padding: 2vmin 6vmin; font-size: 3vmin; }
    #payment-notice button.second { color: inherit; background: var(--gg-cream-dark, #ddd); }
    #payment-test {
      position: fixed; right: 0; top: 0; z-index: 7700; padding: 1vmin 2.4vmin; pointer-events: none; border-radius: 0 0 0 1.8vmin;
      font-size: 2.6vmin; font-weight: 600; line-height: 1.3; font-family: inherit; color: #fff; background: #b3261e;
    }
    @media (orientation: portrait) { #payment-lock .keys { gap: 1vmin; } #payment-lock .keys div { gap: 1vmin; } }`;
  document.head.append(style);

  const element = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const button = (textContent, onClick, className = '') => {
    const node = element('button', { type: 'button', textContent, className });
    node.addEventListener('click', onClick);
    return node;
  };
  const post = (path, body) => nextFetch(`/api/payment/${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}),
  });
  const inAdmin = () => /^#\/(admin|auth)/.test(location.hash);

  // --- lock screen ---

  const display = element('div', { className: 'code' });
  const message = element('p', { className: 'message' });
  message.setAttribute('role', 'alert');
  const start = button('Start', () => unlock(), 'wide start');
  const erase = button('Delete', () => type(code.slice(0, -1)), 'wide');

  const type = (value) => {
    if (busy) return;
    code = value.slice(0, MAX_LENGTH);
    message.textContent = '';
    render();
  };
  const render = () => {
    display.textContent = code;
    start.disabled = busy || code.length < 4;
  };

  const logo = element('div', { className: 'logo gg-logo' }, element('b', { textContent: 'gugu' }), element('span', { textContent: 'gifts' }));
  const keys = element('div', { className: 'keys' }, ...ROWS.map((row, index) =>
    element('div', {}, ...(index === 3 ? [erase] : []), ...[...row].map((key) => button(key, () => type(code + key))), ...(index === 3 ? [start] : []))));
  const lock = element('div', { id: 'payment-lock' }, logo,
    element('h1', { textContent: 'Buy your photo session at the register' }),
    element('p', { textContent: 'Then type the # number from your receipt, such as R2B3.' }), display, message, keys);

  // The lock covers the invisible admin button on the logo, so it needs the same five quick taps.
  let taps = 0;
  let lastTap = 0;
  logo.addEventListener('pointerup', (event) => {
    taps = event.timeStamp - lastTap <= ADMIN_MAX_GAP ? taps + 1 : 1;
    lastTap = event.timeStamp;
    if (taps < ADMIN_TAPS) return;
    taps = 0;
    location.hash = '#/admin';
  });

  const unlock = async () => {
    if (busy || code.length < 4) return;
    busy = true;
    message.textContent = 'Checking…';
    render();
    let text = '';
    try {
      const response = await post('unlock', { code });
      const answer = await response.json();
      if (response.ok) {
        code = '';
        await openLatestPhoto(answer);
        show(answer);
        confirmPurchase();
      } else {
        code = '';
        text = typeof answer.detail === 'string' ? answer.detail : 'Something went wrong. Please ask our staff for help.';
      }
    } catch (error) {
      console.warn('could not unlock', error);
      text = 'Something went wrong. Please ask our staff for help.';
    } finally {
      busy = false;
      message.textContent = text;
      render();
    }
  };

  // For a session that was locked too early, and for a print that has to be done again.
  const openLatestPhoto = async ({ photos = {}, ...sizes }) => {
    const [id, size] = Object.entries(photos).at(-1) ?? [];
    if (id && sizes[size]?.prints && (await nextFetch(`/api/mediacollection/${id}`)).ok) location.hash = `#/itempresenter/${id}`;
  };

  window.addEventListener('keydown', (event) => {
    if (!lock.isConnected) return;
    event.stopImmediatePropagation(); // no shortcuts of the app behind the lock
    if (event.ctrlKey || event.altKey || event.metaKey) return;
    if (event.key === 'Enter') { event.preventDefault(); unlock(); }
    else if (event.key === 'Backspace') type(code.slice(0, -1));
    else if (/^[a-z0-9]$/i.test(event.key)) type(code + event.key.toUpperCase());
  }, true);
  window.addEventListener('keyup', (event) => { if (lock.isConnected) event.stopImmediatePropagation(); }, true);

  // --- open session ---

  const barText = element('span');
  const bar = element('div', { id: 'payment-bar' }, barText, button("I'm done", () => finish()));
  const testLabel = element('div', { id: 'payment-test', textContent: 'TEST: nothing is printed' });
  const lockNow = async () => { await post('lock'); await refresh(); };
  const count = (number, one) => `${number} ${one}${number === 1 ? '' : 's'}`;

  const shownPhoto = () => location.hash.match(/^#\/itempresenter\/([^/?]+)/)?.[1];
  // Size of the photo on the screen, if it was taken in this session.
  const shownSize = () => status.photos[shownPhoto()];
  const countTries = () => (shownSize() ? [shownSize()] : ['standard', 'large']).reduce((total, name) => total + status[name].tries, 0);

  const describe = () => {
    if (status.override) return 'Opened by staff';
    const size = shownSize();
    return `Prints left: ${size ? status[size].prints : status.prints_left}  ·  Photos left: ${countTries()}`;
  };

  // The first of the buttons, given as [text, action], is the suggested one.
  const dialog = (title, text, ...buttons) => {
    document.getElementById('payment-notice')?.remove();
    const node = element('div', { id: 'payment-notice' }, element('div', {}, element('p', { textContent: title }), ...(text ? [element('p', { textContent: text })] : []),
      element('footer', {}, ...buttons.map(([label, action], index) => button(label, () => { node.remove(); action?.(); }, index ? 'second' : '')))));
    node.firstChild.setAttribute('role', 'dialog');
    document.body.append(node);
    return node;
  };
  const notice = (title, text) => {
    const node = dialog(title, text, ['OK']);
    setTimeout(() => node.remove(), NOTICE_CLOSES_AFTER);
  };

  const confirmPurchase = () => {
    if (status.locked || status.override || inAdmin()) return;
    if (Object.keys(status.photos).length) {
      dialog('Welcome back!', `You have ${count(status.prints_left, 'print')} left.`, ['Continue']);
      return;
    }
    const { standard, large, extra } = status.bought;
    const lines = [
      standard && `${count(standard, 'photo session')} (4x6 or strips)`,
      large && `${count(large, 'large photo session')} (6x8)`,
      extra && count(extra, 'extra print'),
    ].filter(Boolean);
    if (lines.length > 1 || extra) lines.push(`${count(status.prints_left, 'print')} in total`);
    dialog('You paid for', lines.join('\n'), ["That's right", null], ['Something is wrong', async () => {
      await lockNow();
      message.textContent = 'Please ask our staff for help. Nothing on your receipt is used yet.';
    }]);
  };

  const finish = () => {
    if (status.override || !status.prints_left) return lockNow();
    return dialog(`You still have ${count(status.prints_left, 'print')} left`, 'Print now, or type the same number again later.',
      ['Keep going', null], ["I'm done", lockNow]);
  };

  const confirmPrint = (id, before) => {
    if (status.locked || status.override || !(status.prints_left < before)) return;
    printed.add(id);
    show(status);
    const left = status.prints_left ? `You have ${count(status.prints_left, 'print')} left.` : 'That was your last print.';
    notice(status.test ? 'Test: nothing was printed' : 'Your photo is printing!', left);
  };

  const show = (next) => {
    const wasLocked = status.locked;
    status = next;
    document.body.classList.toggle('payment-no-retakes', status.enabled && !status.locked && !status.override && (!countTries() || printed.has(shownPhoto())));
    if (!status.enabled || inAdmin()) {
      lock.remove();
      bar.remove();
      testLabel.remove();
      return;
    }
    if (status.locked) {
      bar.remove();
      testLabel.remove();
      document.getElementById('payment-notice')?.remove();
      if (!lock.isConnected) {
        code = '';
        message.textContent = '';
        render();
        document.body.append(lock);
      }
      if (!wasLocked && location.hash !== '#/') location.hash = '#/'; // the next guest does not see the last photo
      return;
    }
    lock.remove();
    const warning = status.seconds_left <= WARN_BELOW;
    bar.classList.toggle('warning', warning);
    barText.textContent = warning ? `Still there? Touch the screen, or the booth locks in ${status.seconds_left} seconds.` : describe();
    if (!bar.isConnected) document.body.append(bar);
    if (!status.test) testLabel.remove();
    else if (!testLabel.isConnected) document.body.append(testLabel);
  };

  const refresh = async () => {
    clearTimeout(timer);
    try {
      const response = await nextFetch('/api/payment/status');
      if (response.ok) show(await response.json());
    } catch {
      // the app restarts, try again
    }
    clearTimeout(timer);
    timer = setTimeout(refresh, status.seconds_left <= WARN_BELOW ? 1000 : POLL);
  };

  document.addEventListener('pointerdown', () => {
    if (!status.enabled || status.locked) return;
    const now = Date.now();
    if (status.seconds_left > WARN_BELOW && now - lastTouch < TOUCH_EVERY) return;
    lastTouch = now;
    post('touch').then(refresh, () => {});
  }, true);
  window.addEventListener('hashchange', refresh);

  window.fetch = async (input, init) => {
    if (typeof input !== 'string' || !status.enabled) return nextFetch(input, init);

    const capture = input.match(/^\/api\/actions\/([^/?]+)$/);
    const print = input.match(/^\/api\/share\/actions\/([^/?]+)/);
    if (!capture && !print) return nextFetch(input, init);

    const before = status.prints_left;
    const response = await nextFetch(capture ? `/api/payment/check/${capture[1]}` : input, init);
    if (response.status === 402) {
      notice((await response.json()).detail);
      return new Response('"OK"'); // the guest knows already
    }
    if (print) refresh().then(() => confirmPrint(print[1], before));
    return capture ? nextFetch(input, init) : response;
  };

  refresh();
})();
