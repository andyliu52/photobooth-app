// Buttons below a finished photo: "Print" asks for 1 to 4 prints, and the button to take another photo becomes "Retake".
// Kept apart from the bundled frontend, which its build replaces. The backend adds this script to index.html.
// It has to load before background-picker.js, so that it sees a photo request only after a scene was chosen.
(() => {
  const CLOSE_AFTER = 45000; // ms without a touch, then back to the photo
  const MAX_CHOICES = 6;
  const STRIP_MIN_RATIO = 2.5; // same as in dnp_print.py, which prints strips as pairs
  const RETAKE = '#gallery-toolbar .action-buttons .action-buttons .action-button';
  const originalFetch = window.fetch.bind(window);
  let open = false;
  let replaces = null; // id of the photo whose "Retake" was tapped

  const style = document.createElement('style');
  style.textContent = `
    #gallery-toolbar .q-badge { display: none; } /* the number of the photo, like "1 of 4" */
    ${RETAKE} .q-icon > *, ${RETAKE} .q-btn__content > :not(.q-icon) { display: none !important; }
    ${RETAKE} .q-icon::before { content: "replay"; }
    ${RETAKE} .q-btn__content::after { content: "Retake"; }
    #print-picker {
      position: fixed; inset: 0; z-index: 7000; display: flex; align-items: center; justify-content: center;
      font-family: inherit; color: var(--gg-bronze, #222); background: rgb(0 0 0 / 55%);
    }
    #print-picker .card {
      display: flex; flex-direction: column; align-items: center; gap: 3vmin; max-width: 94vw; padding: 4vmin;
      border-radius: 2.4vmin; background: var(--gg-cream, #fff);
    }
    #print-picker h1 { margin: 0; letter-spacing: 0; font: 400 5vmin/1.3 "Playfair Display", serif; }
    #print-picker p { margin: 0; font-size: 3.4vmin; line-height: 1.4; }
    #print-picker .choices { display: flex; flex-wrap: wrap; justify-content: center; gap: 2.4vmin; }
    #print-picker button { font-family: inherit; cursor: pointer; border: 0; border-radius: 1.8vmin; touch-action: manipulation; }
    #print-picker .choice {
      width: 19vmin; height: 19vmin; display: flex; flex-direction: column; align-items: center; justify-content: center;
      color: var(--gg-cream, #fff); background: var(--gg-bronze, var(--q-primary, #333));
    }
    #print-picker .choice b { font-size: 8vmin; font-weight: 500; line-height: 1.1; }
    #print-picker .choice span { font-size: 2.8vmin; line-height: 1.2; }
    #print-picker .back { padding: 1.7vmin 5vmin; font-size: 2.8vmin; font-weight: 500; line-height: 1.2; color: inherit; background: var(--gg-cream-dark, #ddd); }
    #print-picker button:active { outline: .7vmin solid var(--gg-gold, var(--q-secondary, #888)); outline-offset: -.7vmin; }`;
  document.head.append(style);

  const element = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };

  const isStrip = (id) => new Promise((resolve) => {
    const image = new Image();
    image.onload = () => {
      const { naturalWidth: width, naturalHeight: height } = image;
      resolve(Math.max(width, height) / Math.min(width, height) >= STRIP_MIN_RATIO);
    };
    image.onerror = () => resolve(false);
    image.src = `/media/thumbnail/${id}`;
  });

  // The numbers of copies this print button offers, or none if it does not use them.
  // With paid sessions, not more than the prints that are left for this photo, and whether printing gives up retakes.
  const getChoices = async (actionId, mediaitemId) => {
    const response = await originalFetch('/api/config');
    if (!response.ok) return { choices: [] };
    const action = (await response.json()).share.actions.find(({ id }) => id === actionId);
    const copies = action?.processing.parameters.find(({ key, ui_type }) => key === 'copies' && ui_type === 'int');
    if (!copies) return { choices: [] };
    const first = parseInt(copies.valid_min) || 1;
    const payment = await (await originalFetch('/api/payment/status')).json();
    const limits = payment.enabled && !payment.override ? payment[payment.photos?.[mediaitemId]] ?? { prints: 0, tries: 0 } : null;
    const paid = limits ? limits.prints : Infinity;
    const last = Math.min(parseInt(copies.valid_max) || 1, first + MAX_CHOICES - 1, Math.max(paid, first));
    const choices = Array.from({ length: Math.max(last - first + 1, 0) }, (_, index) => first + index);
    return { choices, endsRetakes: Boolean(limits?.prints && limits.tries) };
  };

  // Resolves to the number of copies or to null if the guest went back.
  const choose = (choices, strip, endsRetakes) => new Promise((resolve) => {
    let timer;
    const done = (choice) => {
      clearTimeout(timer);
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('keyup', blockKeys, true);
      window.removeEventListener('hashchange', cancel);
      picker.remove();
      resolve(choice);
    };
    const cancel = () => done(null);
    const blockKeys = (event) => event.stopImmediatePropagation(); // no shortcuts of the app behind the picker
    const onKey = (event) => {
      event.stopImmediatePropagation();
      if (event.key === 'Escape') cancel();
    };
    const button = (className, choice, ...children) => {
      const node = element('button', { type: 'button', className }, ...children);
      node.addEventListener('click', () => done(choice));
      return node;
    };

    const describe = (copies) => (strip ? `${copies * 2} strips` : copies === 1 ? 'print' : 'prints');
    const buttons = choices.map((copies) =>
      button('choice', copies, element('b', { textContent: copies }), element('span', { textContent: describe(copies) })));
    const picker = element('div', { id: 'print-picker' }, element('div', { className: 'card' },
      element('h1', { textContent: choices.length > 1 ? 'How many prints?' : 'Ready to print?' }),
      ...(endsRetakes ? [element('p', { textContent: 'No retakes after printing.' })] : []), element('div', { className: 'choices' }, ...buttons), button('back', null, 'Back')));
    picker.setAttribute('role', 'dialog');
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('keyup', blockKeys, true);
    window.addEventListener('hashchange', cancel); // the app went to another page
    document.body.append(picker);
    timer = setTimeout(cancel, CLOSE_AFTER);
  });

  // Asks for the copies if the app is about to print with its default number.
  const print = async (input, init, mediaitemId, actionId) => {
    if (open) return new Response('"OK"');
    open = true;
    let copies;
    try {
      const [{ choices, endsRetakes }, strip] = await Promise.all([getChoices(actionId, mediaitemId), isStrip(mediaitemId)]);
      if (choices.length > 1 || (choices.length && endsRetakes)) copies = await choose(choices, strip, endsRetakes);
    } catch (error) {
      console.warn('could not offer the number of prints, using the default', error);
    } finally {
      open = false;
    }

    if (copies === null) return new Response('"OK"'); // the guest went back, so nothing to print
    if (copies === undefined) return originalFetch(input, init);
    const headers = { 'Content-Type': 'application/json' };
    return originalFetch(input, { ...init, headers, body: JSON.stringify({ copies: String(copies) }) });
  };

  // Remember which photo to replace. The request follows later, after the guest chose a scene.
  document.addEventListener('click', (event) => {
    if (!event.target.closest?.(RETAKE)) return;
    replaces = location.hash.match(/^#\/itempresenter\/([^/?]+)/)?.[1] ?? null;
  }, true);
  window.addEventListener('hashchange', () => { replaces = null; });

  window.fetch = async (input, init) => {
    if (typeof input !== 'string') return originalFetch(input, init);

    const share = input.match(/^\/api\/share\/actions\/([^/?]+)\/([^/?]+)$/);
    if (share && share[1] !== 'latest' && !init?.body) return print(input, init, share[1], decodeURIComponent(share[2]));

    if (replaces && /^\/api\/actions\/[^/?]+(\?|$)/.test(input)) {
      const url = `${input}${input.includes('?') ? '&' : '?'}replaces=${replaces}`;
      replaces = null;
      return originalFetch(url, init);
    }
    return originalFetch(input, init);
  };
})();
