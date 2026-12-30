// Runs beside a page in a world of its own: the page can't see or change it. It only looks, and presses or fills in what it is told to.
(() => {
  if (globalThis.ultron) return;
  const all = (root, out = []) => { for (const e of root.querySelectorAll('*')) { out.push(e); if (e.shadowRoot) all(e.shadowRoot, out); } return out; };
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim();
  const shown = (e) => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1 && e.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }); };
  const SECRET = /passw|passcode|\bpin\b|cvv|cvc|\botp\b|one.?time|card.?(?:number|no)|cc-(?:number|csc|exp)|(?:current|new)-password/i;
  const secret = (e) => e.type === 'password' || SECRET.test([e.autocomplete, e.name, e.id, e.placeholder, e.ariaLabel].join(' '));
  const ROLES = { button: 'button', link: 'link', checkbox: 'checkbox', radio: 'checkbox', switch: 'checkbox', tab: 'tab', menuitem: 'menu item', option: 'option', textbox: 'textbox', searchbox: 'textbox' };
  function kind(e) {
    const tag = e.localName, type = tag === 'input' ? e.type : '';
    if (tag === 'select') return 'dropdown';
    if (tag === 'textarea' || e.isContentEditable && !e.parentElement?.isContentEditable) return 'textbox';
    if (tag === 'input') return type === 'hidden' || type === 'file' ? '' : /^(checkbox|radio)$/.test(type) ? 'checkbox' : /^(button|submit|reset|image)$/.test(type) ? 'button' : 'textbox';
    if (tag === 'button' || tag === 'summary') return ROLES[e.getAttribute('role')] || 'button';
    if (tag === 'a' && e.href) return ROLES[e.getAttribute('role')] || 'link';
    return ROLES[e.getAttribute('role')] || (e.hasAttribute('onclick') ? 'button' : '');
  }
  // Only a picture: its class or file often says what it shows. Such a guess always asks before it is pressed.
  const DRAWN = { delete: /trash|delete|\bbin\b/, close: /\bclose|xmark|times|dismiss/, search: /search|magnif/, menu: /menu|hamburger|\bbars\b/, settings: /setting|gear|\bcog/, send: /\bsend|paper-?plane/, download: /download/, upload: /upload/,
    share: /share/, edit: /pencil|\bedit/, cart: /cart|basket/, like: /heart|\blike/, play: /\bplay/, next: /next|chevron-right|arrow-right/, back: /\bback|\bprev|chevron-left|arrow-left/, add: /\bplus\b|\badd\b/, more: /ellipsis|\bmore|dots/, user: /\buser|person|profile/ };
  function drawn(e) {
    const said = [e, ...e.querySelectorAll('svg, use, i, img, span')].slice(0, 8).map((x) => [x.getAttribute('class'), x.getAttribute('href'), x.getAttribute('src')?.slice(0, 200), x.dataset?.icon].join(' ')).join(' ').toLowerCase();
    const hit = Object.entries(DRAWN).find(([, words]) => words.test(said));
    return hit ? `unlabelled, looks like ${hit[0]}` : '';
  }
  // Every name it goes by: a button that shows "Pay" but calls itself "Next" must not pass for "Next".
  function name(e, k) {
    const by = (e.getAttribute('aria-labelledby') || '').split(/\s+/).map((id) => id && e.getRootNode().getElementById?.(id)?.innerText).join(' ');
    const said = [e.innerText && k !== 'textbox' && k !== 'dropdown' ? e.innerText : '', /^(button|submit|reset)$/.test(e.type) && e.localName === 'input' ? e.value || e.type : '', e.ariaLabel, by, ...[...(e.labels || [])].map((l) => l.innerText.replace(e.innerText || '\0', '')), e.alt, e.title, e.placeholder, e.querySelector?.('img[alt]')?.alt, e.querySelector?.('svg title')?.textContent]
      .map(clean).filter(Boolean);
    const out = [], words = said.some((s) => /[\p{L}\p{N}]/u.test(s));
    for (const s of said) if (words && !/[\p{L}\p{N}]/u.test(s)) continue; // "▶" says less than "Play video"
    else if (!out.some((o) => o.toLowerCase().includes(s.toLowerCase()))) out.push(s);
    return out.map((s) => s.slice(0, 90)).slice(0, 3).join(' / ') || drawn(e);
  }
  const U = globalThis.ultron = {
    els: [],
    look(most) {
      const near = [], far = [];
      let active = document.activeElement;
      while (active?.shadowRoot?.activeElement) active = active.shadowRoot.activeElement;
      for (const e of all(document)) {
        const k = kind(e);
        if (!k || !shown(e)) continue;
        const r = e.getBoundingClientRect(), hidden = secret(e), form = e.form;
        const sends = k === 'button' && !!form && form.method === 'post' && (e.type === 'submit' || e.type === 'image');
        const value = hidden ? '' : k === 'checkbox' ? (e.checked || e.ariaChecked === 'true' ? 'ticked' : '') : k === 'dropdown' ? clean(e.selectedOptions?.[0]?.text) : k === 'textbox' ? clean(e.value ?? e.innerText).slice(0, 80) : '';
        (r.bottom > 0 && r.top < innerHeight ? near : far).push([e, { kind: k, name: name(e, k), rect: [r.left, r.top, r.right, r.bottom].map(Math.round), password: hidden, focused: e === active, enabled: !e.disabled && e.ariaDisabled !== 'true', sends, posts: !!form && form.method === 'post', value, href: e.localName === 'a' ? e.href : '' }]);
      }
      const chosen = [...near, ...far].slice(0, most);
      U.els = chosen.map(([e]) => e);
      return { items: chosen.map(([, i]) => i), more: near.length + far.length - chosen.length };
    },
    text: () => document.body ? document.body.innerText.replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').slice(0, 60000) : '',
    status: () => performance.getEntriesByType('navigation')[0]?.responseStatus || 0,
    click(n) {
      const e = U.els[n];
      if (!e?.isConnected) return 'gone';
      e.scrollIntoView({ block: 'center' });
      const r = e.getBoundingClientRect(), o = { bubbles: true, cancelable: true, composed: true, view: window, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, button: 0 };
      for (const [T, t] of [[PointerEvent, 'pointerdown'], [MouseEvent, 'mousedown'], [PointerEvent, 'pointerup'], [MouseEvent, 'mouseup']]) e.dispatchEvent(new T(t, o)); // menus often listen to these
      e.focus?.();
      e.click();
      return 'ok';
    },
    fill(n, text) {
      const e = U.els[n];
      if (!e?.isConnected) return 'gone';
      if (secret(e)) return 'secret';
      e.scrollIntoView({ block: 'center' });
      if (e.localName === 'select') {
        const want = clean(text).toLowerCase(), o = [...e.options].find((x) => clean(x.text).toLowerCase() === want) || [...e.options].find((x) => clean(x.text).toLowerCase().includes(want));
        if (!o) return 'no such choice';
        e.value = o.value;
        for (const t of ['input', 'change']) e.dispatchEvent(new Event(t, { bubbles: true }));
        return 'ok';
      }
      e.focus();
      if (e.select) e.select(); else getSelection().selectAllChildren(e);
      if (!document.execCommand('insertText', false, text) || (e.value !== undefined && !e.value && text)) { // date boxes and the like
        Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value')?.set.call(e, text);
        for (const t of ['input', 'change']) e.dispatchEvent(new Event(t, { bubbles: true }));
      }
      return 'ok';
    },
    // Real keys only surely reach the page you are in yourself. Everywhere else, Enter does here what it would do there.
    enter() {
      if (document.visibilityState === 'visible' && document.hasFocus()) return 'key';
      let e = document.activeElement;
      while (e?.shadowRoot?.activeElement) e = e.shadowRoot.activeElement;
      const key = (t) => (e || document.body).dispatchEvent(new KeyboardEvent(t, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true }));
      const go = key('keydown') && key('keypress');
      if (go && e?.form && e.localName === 'input') e.form.requestSubmit();
      else if (go && /^(a|button|summary)$/.test(e?.localName)) e.click();
      else if (go && (e?.localName === 'textarea' || e?.isContentEditable)) document.execCommand('insertLineBreak');
      key('keyup');
      return 'done';
    },
    scroll(down) { scrollBy(0, (down ? .8 : -.8) * innerHeight); },
    video() {
      let best = null, size = -1;
      for (const v of all(document)) {
        if (v.localName !== 'video' || !(v.currentSrc || v.srcObject) || (v.loop && v.muted)) continue; // a moving background is no lesson
        const r = v.getBoundingClientRect();
        if (r.width * r.height > size) [best, size] = [v, r.width * r.height];
      }
      U.v = best;
      return best && { size, src: best.currentSrc, paused: best.paused, over: best.ended || (best.paused && best.duration > 0 && best.currentTime >= best.duration - .5), at: best.currentTime, length: Number.isFinite(best.duration) ? best.duration : 0 };
    },
    async play(quiet) {
      if (!U.v?.isConnected && !U.video()) return 'gone';
      if (quiet) U.v.muted = true; // eight lessons at once would be noise
      return Promise.race([U.v.play().then(() => 'ok', (e) => e.name), new Promise((r) => setTimeout(r, 3000, 'slow'))]);
    },
    questions: () => all(document).filter((e) => (e.type === 'radio' || e.type === 'checkbox' || e.getAttribute('role') === 'radio') && shown(e)).length,
  };
})();
