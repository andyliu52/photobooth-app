// Lets guests choose a scene before their photo, which then replaces the real background.
// Kept apart from the bundled frontend, which its build replaces. The backend adds this script to index.html.
// It holds back the request that starts a photo until a scene is chosen, so every button and key that takes a photo is covered.
(() => {
  const CLOSE_AFTER = 45000; // ms without a touch, then back to the start screen
  const originalFetch = window.fetch.bind(window);
  let open = false;

  const style = document.createElement('style');
  style.textContent = `
    #background-picker {
      position: fixed; inset: 0; z-index: 7000; display: flex; flex-direction: column; gap: 2.4vmin; padding: 3vmin 4vmin;
      font-family: inherit; color: var(--gg-bronze, #222); background: var(--gg-cream-dark, #ddd);
    }
    #background-picker .preview { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
    #background-picker .preview.mirror { transform: scaleX(-1); }
    #background-picker header { position: relative; display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: 2vmin; }
    #background-picker h1, #background-picker header button { border-radius: 1.8vmin; background: var(--gg-cream, #fff); }
    #background-picker h1 { margin: 0; padding: 1vmin 4vmin; text-align: center; letter-spacing: 0; font: 400 4.6vmin/1.3 "Playfair Display", serif; }
    #background-picker header button { justify-self: start; padding: 1.7vmin 3.4vmin; font-size: 2.8vmin; font-weight: 500; line-height: 1.2; }
    #background-picker .scenes {
      position: relative; flex: 1; min-height: 0; overflow-y: auto; scrollbar-width: none; align-self: center;
      display: flex; flex-wrap: wrap; gap: 3vmin; align-content: safe center; justify-content: center;
      width: calc((var(--columns) * (var(--tile) + 3) - 2.8) * 1vmin);
    }
    #background-picker button { font-family: inherit; color: inherit; cursor: pointer; border: 0; touch-action: manipulation; }
    #background-picker .scene {
      position: relative; width: calc(var(--tile) * 1vmin); aspect-ratio: 3/2; padding: 0; overflow: hidden; border-radius: 1.8vmin;
      color: #fff; background: var(--gg-bronze, #333); box-shadow: 0 .4vmin 1.6vmin rgb(0 0 0 / 35%);
    }
    #background-picker .scene img { width: 100%; height: 100%; object-fit: cover; display: block; }
    #background-picker .scene span {
      position: absolute; inset: auto 0 0; padding: 3.4vmin 1vmin 1vmin; font-size: 2.8vmin; font-weight: 500; line-height: 1.2;
      background: linear-gradient(transparent, rgb(0 0 0 / 70%));
    }
    #background-picker .none { color: var(--gg-bronze, #222); background: var(--gg-cream, #fff); }
    #background-picker .none svg { display: block; width: 42%; margin: -3vmin auto 0; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linecap: round; }
    #background-picker .none span { background: none; font-size: 3.2vmin; font-weight: 600; }
    #background-picker button:active { outline: .7vmin solid var(--gg-gold, var(--q-secondary, #888)); outline-offset: -.7vmin; }
    @media (orientation: portrait) {
      #background-picker header { grid-template-columns: auto 1fr; }
    }`;
  document.head.append(style);

  const element = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };

  // Resolves to a file name, to '' for the real background or to null if the guest went back.
  const choose = (backgrounds, mirror) => new Promise((resolve) => {
    let timer;
    const done = (choice) => {
      clearTimeout(timer);
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('keyup', blockKeys, true);
      preview.src = ''; // otherwise the browser keeps the stream open
      picker.remove();
      resolve(choice);
    };
    const restartTimer = () => {
      clearTimeout(timer);
      timer = setTimeout(() => done(null), CLOSE_AFTER);
    };
    const blockKeys = (event) => event.stopImmediatePropagation(); // no shortcuts of the app behind the picker
    const onKey = (event) => {
      event.stopImmediatePropagation();
      if (event.key === 'Escape') done(null);
    };

    const button = (className, choice, ...children) => {
      const node = element('button', { type: 'button', className }, ...children);
      node.addEventListener('click', () => done(choice));
      return node;
    };

    const tiles = backgrounds.map(({ file, title, version }) => {
      const src = `/api/backgrounds/${encodeURIComponent(file)}/thumbnail?v=${version}`;
      return button('scene', file, element('img', { src, alt: '', draggable: false }), element('span', { textContent: title }));
    });

    const none = button('scene none', '', element('span', { textContent: 'No background' }));
    none.insertAdjacentHTML('afterbegin', '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8.5" r="3.8"/><path d="M4.5 20.5c0-4.2 3.4-6.7 7.5-6.7s7.5 2.5 7.5 6.7"/></svg>');
    tiles.unshift(none);

    // Largest tiles that still show every choice at once, 12 of them as 4x3 or 3x4. With more the list scrolls.
    const landscape = innerWidth > innerHeight;
    const vmin = Math.min(innerWidth, innerHeight) / 100;
    const maxColumns = landscape ? 4 : 3;
    const headerHeight = 18;
    let columns = 1;
    let tile = 0;
    for (let count = tiles.length < 12 ? 1 : maxColumns; count <= Math.min(tiles.length, maxColumns); count++) {
      const rows = Math.min(Math.ceil(tiles.length / count), 12 / maxColumns);
      const byWidth = (innerWidth / vmin - 8 - 3 * (count - 1)) / count;
      const byHeight = ((innerHeight / vmin - headerHeight - 3 * (rows - 1)) / rows) * 1.5;
      const size = Math.min(byWidth, byHeight, 50);
      if (size > tile) [columns, tile] = [count, size];
    }

    const scenes = element('div', { className: 'scenes' }, ...tiles);
    scenes.style.setProperty('--columns', columns);
    scenes.style.setProperty('--tile', tile);
    const header = element('header', {},
      button('back', null, 'Back'), element('h1', { textContent: 'Where do you want to be?' }));

    const preview = element('img', { className: mirror ? 'preview mirror' : 'preview', src: '/api/aquisition/stream.mjpg', alt: '' });
    preview.addEventListener('error', () => preview.remove()); // no live preview, the scenes work without it

    const picker = element('div', { id: 'background-picker' }, preview, header, scenes);
    picker.setAttribute('role', 'dialog');
    picker.addEventListener('pointerdown', restartTimer);
    scenes.addEventListener('scroll', restartTimer);
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('keyup', blockKeys, true);
    document.body.append(picker);
    restartTimer();
  });

  window.fetch = async (input, init) => {
    const match = typeof input === 'string' && input.match(/^\/api\/actions\/([^/?]+)$/);
    if (!match) return originalFetch(input, init);
    if (open) return new Response('"OK"');

    open = true;
    let choice = '';
    try {
      const response = await originalFetch('/api/backgrounds');
      const { actions, backgrounds, mirror } = response.ok ? await response.json() : { actions: [], backgrounds: [] };
      if (backgrounds.length && actions.includes(decodeURIComponent(match[1]))) choice = await choose(backgrounds, mirror);
    } catch (error) {
      console.warn('could not offer backgrounds, taking the photo without', error);
    } finally {
      open = false;
    }

    if (choice === null) return new Response('"OK"'); // the guest went back, so nothing to start
    return originalFetch(choice ? `${input}?background=${encodeURIComponent(choice)}` : input, init);
  };
})();
