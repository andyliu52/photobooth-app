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
      position: fixed; inset: 0; z-index: 7000; display: flex; flex-direction: column; gap: 3vmin; padding: 4vmin 5vmin;
      font-family: inherit; color: var(--gg-bronze, #222); background: var(--gg-cream, #fff);
    }
    #background-picker h1 {
      margin: 0; text-align: center; letter-spacing: 0; font: 400 5.4vmin/1.2 "Playfair Display", serif;
    }
    #background-picker .scenes {
      flex: 1; min-height: 0; overflow-y: auto; display: flex; flex-wrap: wrap; gap: 2.4vmin; align-content: safe center; justify-content: center;
      max-width: calc((var(--columns) * (var(--tile) + 2.4) - 2) * 1vmin); align-self: center;
    }
    #background-picker button { font: inherit; color: inherit; cursor: pointer; border: 0; touch-action: manipulation; }
    #background-picker .scene {
      width: calc(var(--tile) * 1vmin); display: flex; flex-direction: column; padding: 0; overflow: hidden; border-radius: 1.8vmin;
      color: var(--gg-cream, #fff); background: var(--gg-bronze, var(--q-primary, #333));
    }
    #background-picker .scene img, #background-picker .scene .none { width: 100%; aspect-ratio: 3/2; object-fit: cover; display: block; }
    #background-picker .scene .none { display: flex; align-items: center; justify-content: center; background: var(--gg-cream-dark, #ddd); }
    #background-picker .none svg { width: 26%; fill: none; stroke: var(--gg-bronze, #333); stroke-width: 1.5; }
    #background-picker .scene span { padding: 1.5vmin 1vmin; font-size: 2.8vmin; font-weight: 500; line-height: 1.2; }
    #background-picker .scene:active { outline: .7vmin solid var(--gg-gold, var(--q-secondary, #888)); }
    #background-picker .back {
      align-self: center; min-width: 32vmin; padding: 1.8vmin 4vmin; font-size: 2.8vmin; border-radius: 1.8vmin;
      background: transparent; border: 2px solid currentColor;
    }`;
  document.head.append(style);

  const element = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };

  // Resolves to a file name, to '' for the real background or to null if the guest went back.
  const choose = (backgrounds) => new Promise((resolve) => {
    let timer;
    const done = (choice) => {
      clearTimeout(timer);
      window.removeEventListener('keydown', onKey, true);
      window.removeEventListener('keyup', blockKeys, true);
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

    const scene = (title, picture, choice) => {
      const button = element('button', { type: 'button', className: 'scene' }, picture, element('span', { textContent: title }));
      button.addEventListener('click', () => done(choice));
      return button;
    };

    const none = element('div', { className: 'none' });
    none.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7"/></svg>';

    const tiles = [scene('Right here', none, '')];
    for (const { file, title, version } of backgrounds) {
      const src = `/api/backgrounds/${encodeURIComponent(file)}/thumbnail?v=${version}`;
      tiles.push(scene(title, element('img', { src, alt: '', draggable: false }), file));
    }

    // Largest tiles that still show every scene at once. With very many scenes the list scrolls.
    const landscape = innerWidth > innerHeight;
    const vmin = Math.min(innerWidth, innerHeight) / 100;
    let columns = 1;
    let tile = 0;
    for (let count = 1; count <= Math.min(tiles.length, landscape ? 6 : 3); count++) {
      const rows = Math.ceil(tiles.length / count);
      const byWidth = (innerWidth / vmin - 10 - 2.4 * (count - 1)) / count;
      const byHeight = ((innerHeight / vmin - 34 - 2.4 * (rows - 1)) / rows - 6.5) * 1.5;
      const size = Math.min(byWidth, byHeight, 62);
      if (size > tile) [columns, tile] = [count, size];
    }
    if (tile < 26) [columns, tile] = landscape ? [5, 30] : [3, 28];

    const scenes = element('div', { className: 'scenes' }, ...tiles);
    scenes.style.setProperty('--columns', columns);
    scenes.style.setProperty('--tile', tile);
    const back = element('button', { type: 'button', className: 'back', textContent: 'Back' });
    back.addEventListener('click', () => done(null));

    const picker = element('div', { id: 'background-picker' }, element('h1', { textContent: 'Where do you want to be?' }), scenes, back);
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
      const { actions, backgrounds } = response.ok ? await response.json() : { actions: [], backgrounds: [] };
      if (backgrounds.length && actions.includes(decodeURIComponent(match[1]))) choice = await choose(backgrounds);
    } catch (error) {
      console.warn('could not offer backgrounds, taking the photo without', error);
    } finally {
      open = false;
    }

    if (choice === null) return new Response('"OK"'); // the guest went back, so nothing to start
    return originalFetch(choice ? `${input}?background=${encodeURIComponent(choice)}` : input, init);
  };
})();
