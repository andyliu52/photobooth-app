// "Print sizes" card on top of the admin dashboard, and a message if a guest asks for a size that is switched off.
// Kept apart from the bundled frontend, which its build replaces. The backend adds this script to index.html.
// It has to load last, so that it stops a size that is switched off before the other scripts ask for a scene.
(() => {
  const API = '/api/admin/printsizes';
  const PAPER = {
    Photo4x6: 'Prints on 4x6 or 6x8 paper',
    Strip2x6: 'Prints on 4x6 or 6x8 paper',
    Photo6x8: 'Needs 6x8 paper in the printer',
  };
  const originalFetch = window.fetch.bind(window);

  const style = document.createElement('style');
  style.textContent = `
    #print-sizes { margin: 0 16px 16px 0; padding: 24px; max-width: 640px; border-radius: 4px; font-size: 16px; color: #333; background: #fff; }
    .body--dark #print-sizes { color: #fff; background: #1d1d1d; }
    #print-sizes h2 { margin: 0; font-size: 20px; font-weight: 500; line-height: 1.3; letter-spacing: 0; }
    #print-sizes p { margin: 4px 0 12px; opacity: .75; }
    #print-sizes label { display: flex; align-items: center; justify-content: space-between; gap: 24px; min-height: 60px; cursor: pointer; border-top: 1px solid rgb(128 128 128 / 30%); }
    #print-sizes small { display: block; font-size: 14px; opacity: .75; }
    #print-sizes input { appearance: none; flex: none; position: relative; width: 60px; height: 34px; margin: 0; border-radius: 17px; cursor: pointer; background: #9e9e9e; transition: background .15s; }
    #print-sizes input::after { content: ""; position: absolute; top: 4px; left: 4px; width: 26px; height: 26px; border-radius: 50%; background: #fff; transition: left .15s; }
    #print-sizes input:checked { background: #2e7d32; }
    #print-sizes input:checked::after { left: 30px; }
    #print-sizes input:focus-visible { outline: 3px solid #1976d2; outline-offset: 2px; }
    #print-sizes .status { min-height: 24px; margin: 12px 0 0; opacity: 1; }
    #print-sizes .status.error { color: #c62828; }
    .body--dark #print-sizes .status.error { color: #ff8a80; }`;
  document.head.append(style);

  const element = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const app = () => document.querySelector('#q-app')?.__vue_app__?.config.globalProperties;
  const refreshConfig = async () => app().$pinia._s.get('configuration-store').refreshPublicConfig();

  const request = async (init = {}) => {
    const token = JSON.parse(sessionStorage.getItem('credentials')?.replace(/^__q_objt\|/, '') ?? '{}').access_token;
    const response = await originalFetch(API, { ...init, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' } });
    if (response.status === 401) location.hash = '#/auth/login';
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `Request failed (${response.status}).`);
    return body;
  };

  const createCard = (sizes) => {
    const status = element('p', { className: 'status' });
    status.setAttribute('role', 'status');
    const show = (text, isError = false) => {
      status.textContent = text;
      status.classList.toggle('error', isError);
    };
    const inputs = new Map();
    const update = (current) => {
      for (const { id, enabled } of current) inputs.get(id).checked = enabled;
      if (!current.some(({ enabled }) => enabled)) show('All sizes are off, so guests have nothing to tap.', true);
    };

    const rows = sizes.map(({ id, title }) => {
      const input = element('input', { type: 'checkbox' });
      input.setAttribute('role', 'switch');
      input.addEventListener('change', async () => {
        const wanted = input.checked;
        for (const other of inputs.values()) other.disabled = true;
        try {
          const current = await request({ method: 'PATCH', body: JSON.stringify({ [id]: wanted }) });
          show(`Saved. ${title} is now ${wanted ? 'on' : 'off'}.`);
          update(current);
          await refreshConfig().catch(() => location.reload()); // or the start screen keeps the old buttons
        } catch (error) {
          input.checked = !wanted;
          show(error.message, true);
        } finally {
          for (const other of inputs.values()) other.disabled = false;
        }
      });
      inputs.set(id, input);
      return element('label', {}, element('span', {}, title, element('small', { textContent: PAPER[id] })), input);
    });

    const card = element('section', { id: 'print-sizes' },
      element('h2', { textContent: 'Print sizes' }),
      element('p', { textContent: 'Switch on the sizes guests can choose. Changes apply right away.' }), ...rows, status);
    update(sizes);
    return card;
  };

  let loading = false;
  const addCard = async () => {
    const page = () => (/^#\/admin\/?(\?|$)/.test(location.hash) ? document.querySelector('#admin-page') : null);
    if (loading || !page() || document.querySelector('#print-sizes')) return;
    loading = true;
    try {
      const sizes = await request();
      if (sizes.length && page() && !document.querySelector('#print-sizes')) page().prepend(createCard(sizes));
    } catch (error) {
      console.warn('could not show the print sizes', error);
    } finally {
      // without sizes or after an error, try again only when the page is opened again
      setTimeout(() => { loading = false; }, 1000);
    }
  };
  new MutationObserver(addCard).observe(document.body, { childList: true, subtree: true });

  const notify = (message) => app()?.$q.notify({ message, color: 'negative', icon: 'sym_o_info', timeout: 5000 });

  const getSizeOff = async (actionId) => {
    if (!(actionId in PAPER)) return null;
    const response = await originalFetch('/api/config');
    if (!response.ok) return null;
    const buttons = (await response.json()).triggers.buttons.filter(({ action_id }) => action_id === actionId);
    return buttons.length && !buttons.some(({ enabled }) => enabled) ? buttons[0].title : null;
  };

  window.fetch = async (input, init) => {
    const path = typeof input === 'string' ? input : '';
    const action = path.match(/^\/api\/actions\/([^/?]+)$/);
    if (action) {
      const title = await getSizeOff(decodeURIComponent(action[1])).catch(() => null);
      if (title) {
        notify(`${title} is switched off right now.`);
        return new Response('"OK"'); // handled, the app would show another error
      }
    }

    const response = await originalFetch(input, init);
    if (response.status === 409 && /^\/api\/(share\/)?actions\//.test(path)) {
      notify((await response.json().catch(() => ({}))).detail ?? 'This is not possible right now.');
      return new Response('"OK"');
    }
    return response;
  };
})();
