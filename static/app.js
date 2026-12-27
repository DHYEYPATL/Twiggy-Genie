(() => {
  const $ = (selector) => document.querySelector(selector);
  const state = {
    token: localStorage.getItem('twiggy_token') || '',
    user: null,
    chatSessionId: null,
    restaurants: [],
    cart: null,
    contextData: null,
    usualData: null,
    usualPrompted: false,
    activeOrder: null,
    menuData: null,
    menuFilterText: '',
    menuSafeOnly: false,
    groupCode: new URLSearchParams(window.location.search).get('group') || '',
    groupData: null,
    groupStreamAbort: null,
    groupFriend: {
      name: localStorage.getItem('twiggy_friend_name') || '',
      diet: localStorage.getItem('twiggy_friend_diet') || 'veg',
      allergens: localStorage.getItem('twiggy_friend_allergens') || '',
    },
    filters: { cuisine: '', min_rating: '', max_eta: '', veg_only: false },
    authMode: 'login',
    checkoutConfirmation: null,
    checkoutNeedsHighValue: false,
    checkoutNeedsBudget: false,
    speakReplies: false,
    busy: false,
  };

  const modalReturnFocus = new WeakMap();
  const currency = (n) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(Number(n || 0));
  const escapeHTML = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const formatText = (value) => escapeHTML(value).replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>').replace(/\n/g, '<br>');
  const headers = () => ({ ...(state.token ? { Authorization: `Bearer ${state.token}` } : {}), 'Content-Type': 'application/json' });

  async function api(path, options = {}) {
    const response = await fetch(path, { ...options, headers: { ...headers(), ...(options.headers || {}) } });
    const type = response.headers.get('content-type') || '';
    const data = type.includes('application/json') ? await response.json() : await response.text();
    if (!response.ok) {
      const detail = data && data.detail;
      let message = typeof detail === 'string' ? detail : detail?.message || (typeof detail === 'object' ? JSON.stringify(detail) : data.message || 'Something went wrong.');
      if (response.status === 401 && !options.skipAuthModal) { logout(false); openModal('authModal'); }
      throw new Error(message);
    }
    return data;
  }

  function toast(message, error = false) {
    const item = document.createElement('div'); item.className = `toast${error ? ' error' : ''}`; item.textContent = message;
    $('#toastRegion').appendChild(item); window.setTimeout(() => item.remove(), 3800);
  }

  function openModal(id) {
    const node = document.getElementById(id);
    if (!node) return;
    modalReturnFocus.set(node, document.activeElement);
    node.hidden = false;
    document.body.style.overflow = 'hidden';
    const first = node.querySelector('button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled])');
    if (first) window.setTimeout(() => first.focus(), 40);
  }

  function closeModal(node) {
    if (!node) return;
    if (node.id === 'groupModal' && state.groupStreamAbort) {
      state.groupStreamAbort.abort();
      state.groupStreamAbort = null;
    }
    node.hidden = true;
    if (![...document.querySelectorAll('.modal-backdrop')].some(x => !x.hidden)) document.body.style.overflow = '';
    const previous = modalReturnFocus.get(node);
    if (previous && typeof previous.focus === 'function') window.setTimeout(() => previous.focus(), 0);
  }

  document.addEventListener('keydown', event => {
    const open = [...document.querySelectorAll('.modal-backdrop:not([hidden])')].at(-1);
    if (!open) return;
    if (event.key === 'Escape') { event.preventDefault(); closeModal(open); return; }
    if (event.key !== 'Tab') return;
    const focusable = [...open.querySelectorAll('button:not([disabled]),a[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])')]
      .filter(element => !element.hidden && element.getAttribute('aria-hidden') !== 'true');
    if (!focusable.length) { event.preventDefault(); return; }
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  });
  document.addEventListener('click', event => {
    const close = event.target.closest('[data-close-modal]');
    if (close) closeModal(close.closest('.modal-backdrop'));
    if (event.target.classList.contains('modal-backdrop')) closeModal(event.target);
  });

  function showAuth(mode = 'login') {
    state.authMode = mode;
    $('#authTitle').textContent = mode === 'login' ? 'Welcome to Twiggy.' : 'Make yourself at home.';
    $('#nameField').hidden = mode !== 'signup';
    $('#signupFields').hidden = mode !== 'signup';
    $('#authPassword').autocomplete = mode === 'login' ? 'current-password' : 'new-password';
    $('#loginTab').classList.toggle('active', mode === 'login');
    $('#signupTab').classList.toggle('active', mode === 'signup');
    $('#authSubmit').innerHTML = mode === 'login' ? 'Sign in <span aria-hidden="true">→</span>' : 'Create account <span aria-hidden="true">→</span>';
    $('#authError').textContent = '';
    openModal('authModal');
  }

  function logout(show = true) {
    state.token = ''; state.user = null; state.cart = null; state.chatSessionId = null;
    state.contextData = null; state.activeOrder = null;
    localStorage.removeItem('twiggy_token');
    updateHeader(); renderCart(); renderContextualSuggestions(); renderLiveOrderBanner(null);
    $('#restaurantGrid').innerHTML = '<div class="empty-results"><strong>Your food journey starts here.</strong><p>Sign in to see restaurants and menus in your city.</p></div>';
    if (show) { toast('You have been signed out.'); showAuth('login'); }
  }

  function updateHeader() {
    const user = state.user;
    $('#locationLabel').textContent = user?.city || 'Choose city';
    $('#profileButton').textContent = user?.name?.trim()?.charAt(0)?.toUpperCase() || 'D';
    $('#profileButton').hidden = !user;
    $('#ordersButton').hidden = !user;
    $('#signinButton').hidden = !!user;
    if (user) {
      const allergies = user.allergens?.length ? ` · Avoids ${user.allergens.join(', ')}` : ' · No saved allergens';
      $('#preferenceSummary').textContent = `${user.diet.charAt(0).toUpperCase() + user.diet.slice(1)} · Budget ${currency(user.budget)}${allergies}`;
    } else {
      $('#preferenceSummary').textContent = 'Sign in to apply your dietary preferences & allergen protections.';
    }
  }

  function updateCountFilters() {
    const count = [state.filters.cuisine, state.filters.min_rating, state.filters.max_eta, state.filters.veg_only].filter(Boolean).length;
    $('#filterCount').textContent = count;
  }

  async function bootstrap() {
    if (state.token) {
      try {
        state.user = await api('/api/me', { skipAuthModal: !!state.groupCode });
        updateHeader();
        await Promise.all([loadRestaurants(), loadCart(), loadContextualSuggestions(), refreshActiveOrderBanner(), loadUsualPreference()]);
      } catch (error) {
        if (!state.groupCode) toast(error.message, true);
      }
    } else {
      updateHeader();
      if (!state.groupCode) showAuth('login');
    }
    if (state.groupCode) {
      openGroupByCode(state.groupCode);
    }
  }

  async function startDemoSession() {
    const button = $('#demoAuthButton');
    button.disabled = true;
    try {
      const result = await api('/api/auth/demo', {
        method: 'POST',
        body: JSON.stringify({ name: 'Guest Foodie', city: 'Bengaluru', diet: 'veg', allergens: [], budget: 600 }),
      });
      state.token = result.token;
      state.user = result.user;
      localStorage.setItem('twiggy_token', state.token);
      closeModal($('#authModal'));
      updateHeader();
      await Promise.all([loadRestaurants(), loadCart(), loadContextualSuggestions(), refreshActiveOrderBanner(), loadUsualPreference()]);
      toast('Signed in with a fresh demo profile!');
    } catch (error) {
      $('#authError').textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }

  async function loadUsualPreference() {
    if (!state.user) { state.usualData = null; return; }
    try {
      const data = await api('/api/me/usual');
      state.usualData = data?.has_usual ? data : null;
      renderContextualSuggestions();
      if (state.usualData && !state.usualPrompted && document.querySelectorAll('#chatMessages .message').length <= 1) {
        state.usualPrompted = true;
        const summary = state.usualData.items.map(i => `${i.quantity} × ${i.name}`).join(', ');
        appendMessage(
          'assistant',
          `Welcome back! Want **your usual from ${state.usualData.restaurant_name}** (${summary}, ${currency(state.usualData.total)})?`,
          [{ name: 'preference_memory', detail: `Recalled recent order from ${state.usualData.restaurant_name}` }],
          [],
          state.usualData.prompt
        );
      }
    } catch { /* ignore */ }
  }

  async function loadContextualSuggestions() {
    if (!state.user) { renderContextualSuggestions(); return; }
    try {
      state.contextData = await api('/api/suggestions/context');
      renderContextualSuggestions();
    } catch {
      renderContextualSuggestions();
    }
  }

  function renderContextualSuggestions() {
    const banner = $('#contextBanner');
    const data = state.contextData;
    if (!state.user || !data || !data.picks?.length) {
      banner.hidden = true;
      return;
    }
    banner.hidden = false;
    $('#contextWeatherPill').textContent = `${data.time_icon} ${data.headline}`;
    $('#contextReason').textContent = data.reason;
    $('#contextPicks').innerHTML = data.picks.map(p => `
      <div class="context-pick-card">
        <div>
          <strong title="${escapeHTML(p.dish_name)}">${escapeHTML(p.dish_name)}</strong>
          <small>${escapeHTML(p.restaurant_name)} · ${p.eta_minutes} min</small>
        </div>
        <div class="context-pick-foot">
          <span>${currency(p.price)}</span>
          <button type="button" data-add-dish="${escapeHTML(p.dish_id)}">+ Add</button>
        </div>
      </div>
    `).join('');

    const suggestionRow = $('.suggestion-pills');
    if (suggestionRow && Array.isArray(data.prompts)) {
      const usualChip = state.usualData
        ? { label: `✨ Usual from ${state.usualData.restaurant_name}?`, prompt: state.usualData.prompt }
        : { label: '✨ My usual', prompt: 'Order my usual' };
      const staticPrompts = [
        { label: '🌶 Spicy under ₹300', prompt: 'Something spicy under ₹300, please' },
        { label: `${data.weather.icon} ${data.time_label} picks`, prompt: data.prompts[0] },
        usualChip,
      ];
      suggestionRow.innerHTML = staticPrompts.map(item =>
        `<button type="button" class="suggestion-pill" data-prompt="${escapeHTML(item.prompt)}">${escapeHTML(item.label)}</button>`
      ).join('');
    }
  }

  async function refreshActiveOrderBanner() {
    if (!state.user) { renderLiveOrderBanner(null); return; }
    try {
      const result = await api('/api/orders');
      const active = (result.orders || []).find(o => !['DELIVERED', 'CANCELLED'].includes(o.status));
      renderLiveOrderBanner(active || null);
      if (active) pollOrder(active.id, true);
    } catch { /* ignore */ }
  }

  function renderLiveOrderBanner(order) {
    const banner = $('#liveOrderBanner');
    if (!order || ['DELIVERED', 'CANCELLED'].includes(order.status)) {
      banner.hidden = true;
      state.activeOrder = null;
      return;
    }
    state.activeOrder = order;
    banner.hidden = false;
    $('#liveOrderTitle').textContent = `Order #${order.id.slice(0, 8).toUpperCase()} · ${order.restaurant}`;
    $('#liveOrderStatus').textContent = order.status.replaceAll('_', ' ');
    const steps = order.status_steps || ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED'];
    const currentIdx = steps.indexOf(order.status);
    $('#liveOrderTrack').innerHTML = steps.map((s, i) => `<span class="${currentIdx >= i ? 'done' : ''}" title="${s}"></span>`).join('');
    $('#liveOrderMeta').textContent = `${currency(order.total)} · Est. ${order.eta_minutes} min`;
  }

  async function loadRestaurants() {
    if (!state.user) return;
    const params = new URLSearchParams();
    const q = $('#searchInput').value.trim(); if (q) params.set('q', q);
    for (const [key, value] of Object.entries(state.filters)) if (value) params.set(key, value);
    $('#restaurantGrid').setAttribute('aria-busy', 'true');
    try {
      const result = await api(`/api/restaurants?${params}`);
      state.restaurants = result.restaurants;
      renderRestaurants();
    } catch (error) {
      $('#restaurantGrid').innerHTML = `<div class="empty-results"><strong>Couldn’t load restaurants</strong><p>${escapeHTML(error.message)}</p></div>`;
    } finally {
      $('#restaurantGrid').setAttribute('aria-busy', 'false');
    }
  }

  function artFor(cuisine) {
    const options = {
      'North Indian': ['🍛','#f4e8d8','NORTH INDIAN'], 'South Indian': ['🥥','#e5efe2','SOUTH INDIAN'],
      'Chinese': ['🥢','#f4e6dd','ASIAN FAVOURITES'], 'Biryani': ['🍚','#f2ead8','DUM & DELICIOUS'],
      'Street Food': ['🌮','#f3e7d9','STREET BITES'], 'Desserts': ['🍰','#f3e5e9','SWEET TREATS'],
      'Healthy': ['🥗','#e4eee8','FRESH & LIGHT'], 'Seafood': ['🍤','#e4edf0','FROM THE COAST']
    };
    return options[cuisine] || ['🍽️','#e8eee6','MADE WITH CARE'];
  }

  function renderRestaurants() {
    const grid = $('#restaurantGrid');
    $('#resultCount').textContent = `${state.restaurants.length} places`;
    if (!state.restaurants.length) {
      grid.innerHTML = '<div class="empty-results"><strong>No matches just yet.</strong><p>Try clearing a filter or searching another cuisine.</p></div>';
      return;
    }
    grid.innerHTML = state.restaurants.map(r => {
      const [emoji, bg, label] = artFor(r.cuisine);
      return `<article class="restaurant-card">
        <div class="restaurant-art" style="--art-bg:${bg}"><span class="food-illustration" aria-hidden="true">${emoji}</span><span class="art-label">${label}</span><span class="open-tag ${r.is_open ? '' : 'closed-tag'}">${r.is_open ? '● Open' : 'Closed'}</span></div>
        <div class="restaurant-info"><div class="restaurant-topline"><div style="min-width:0"><h3 class="restaurant-name" title="${escapeHTML(r.name)}">${escapeHTML(r.name)}</h3><p class="restaurant-cuisine">${escapeHTML(r.cuisine)}</p></div><span class="rating"><span>★</span> ${Number(r.rating).toFixed(1)}</span></div>
          <div class="restaurant-meta"><span>◷ <strong>${r.best_eta_minutes || r.eta_minutes || '—'} min</strong></span><span>From <strong>${currency(r.from_price || 0)}</strong></span></div>
          <div class="restaurant-foot"><span class="price-hint">${r.eligible_dishes ?? 'Menu'} eligible dishes</span><button type="button" class="menu-link" data-menu="${escapeHTML(r.id)}">Explore menu ↗</button></div></div>
      </article>`;
    }).join('');
  }

  async function openMenu(restaurantId) {
    $('#menuContent').innerHTML = '<div class="menu-head"><div class="eyebrow">LOADING MENU</div><h2 id="menuTitle">One delicious moment…</h2></div>';
    state.menuFilterText = '';
    state.menuSafeOnly = false;
    openModal('menuModal');
    try {
      const data = await api(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu`);
      state.menuData = data;
      renderMenuModal();
    } catch (error) {
      $('#menuContent').innerHTML = `<div class="empty-results"><strong>Couldn’t open this menu</strong><p>${escapeHTML(error.message)}</p></div>`;
    }
  }

  function renderMenuModal() {
    const data = state.menuData;
    if (!data) return;
    const r = data.restaurant;
    const query = state.menuFilterText.trim().toLowerCase();
    const filtered = data.dishes.filter(d => {
      if (state.menuSafeOnly && !d.safe_for_user) return false;
      if (query && !d.name.toLowerCase().includes(query)) return false;
      return true;
    });
    $('#menuContent').innerHTML = `
      <div class="menu-head">
        <div class="menu-head-top">
          <div class="eyebrow">${escapeHTML(r.cuisine)} · ${r.is_open ? 'OPEN NOW' : 'CLOSED'}</div>
          ${r.is_open ? `<button type="button" class="text-button" data-start-group-restaurant="${escapeHTML(r.id)}">👥 Start group order ↗</button>` : ''}
        </div>
        <h2 id="menuTitle">${escapeHTML(r.name)}</h2>
        <p>${escapeHTML(r.description)}</p>
        <div class="menu-stats"><span>★ ${Number(r.rating).toFixed(1)} rating</span><span>◷ ${r.open_hours}</span><span>${data.safe_dish_count} eligible dishes</span></div>
        <div class="menu-toolbar">
          <input type="search" id="menuDishSearch" class="menu-search" placeholder="Search dishes on this menu…" value="${escapeHTML(state.menuFilterText)}" aria-label="Search dishes">
          <label class="menu-safe-toggle"><input type="checkbox" id="menuSafeOnlyToggle" ${state.menuSafeOnly ? 'checked' : ''}> Safe for my profile only</label>
        </div>
      </div>
      <div class="menu-section-title">THE MENU · SHOWING ${filtered.length} OF ${data.dishes.length} DISHES</div>
      <div class="dish-list">${filtered.map(d => `
        <article class="dish-card ${d.safe_for_user ? '' : 'blocked'}">
          <div class="dish-card-top">
            <div><h3>${escapeHTML(d.name)}</h3><p>${d.veg_type === 'veg' ? '● Vegetarian' : d.veg_type === 'egg' ? '◐ Contains egg' : '● Non-vegetarian'} · ${d.jain_friendly ? 'Jain-friendly' : 'Standard prep'}</p></div>
            <span class="dish-price">${currency(d.price)}</span>
          </div>
          <div class="dish-card-foot">
            <div class="dish-badges">
              <span class="mini-badge">🌶 ${d.spice_level}/5</span>
              <span class="mini-badge">◷ ${d.eta_minutes || d.prep_minutes} min</span>
              ${d.allergens.length ? `<span class="mini-badge warning">${escapeHTML(d.allergens.join(', '))}</span>` : ''}
              ${!d.safe_for_user && d.blocked_reasons?.[0] ? `<span class="mini-badge blocked-reason">${escapeHTML(d.blocked_reasons[0])}</span>` : ''}
            </div>
            <button type="button" class="add-dish-button" data-add-dish="${escapeHTML(d.id)}" ${d.safe_for_user && r.is_open ? '' : 'disabled'}>${d.safe_for_user && r.is_open ? '＋ Add' : d.blocked_reasons?.[0] ? 'Blocked' : 'Closed'}</button>
          </div>
        </article>`).join('') || '<div class="empty-results"><strong>No dishes match that filter</strong><p>Try clearing the search or toggling off the safe-only filter.</p></div>'}
      </div>`;

    $('#menuDishSearch')?.addEventListener('input', e => {
      const pos = e.target.selectionStart;
      state.menuFilterText = e.target.value;
      renderMenuModal();
      const input = $('#menuDishSearch');
      if (input) { input.focus(); input.setSelectionRange(pos, pos); }
    });
    $('#menuSafeOnlyToggle')?.addEventListener('change', e => {
      state.menuSafeOnly = e.target.checked;
      renderMenuModal();
    });
  }

  async function loadCart() {
    if (!state.user) return;
    state.cart = await api('/api/cart');
    renderCart();
  }

  function renderCart() {
    const cart = state.cart;
    $('#cartCount').textContent = cart?.item_count || 0;
    $('#cartTotal').textContent = currency(cart?.total || 0);
    $('#checkoutButton').disabled = !cart?.items?.length;
    $('#clearCartButton').hidden = !cart?.items?.length;
    const metaBar = $('#cartMetaBar');
    if (cart?.items?.length && cart.restaurant) {
      metaBar.hidden = false;
      metaBar.innerHTML = `<span>${escapeHTML(cart.restaurant.name)} · ◷ ${cart.eta_minutes} min</span><span class="cart-safe-pill">✓ Profile safe</span>`;
    } else {
      metaBar.hidden = true;
    }
    if (!cart?.items?.length) {
      $('#cartContents').innerHTML = '<div class="cart-empty"><span aria-hidden="true">♧</span><p>Your cart is waiting for something delicious.</p><small>Ask Genie or explore the menu to add an item.</small></div>';
      return;
    }
    $('#cartContents').innerHTML = cart.items.map(item => `
      <div class="cart-line">
        <div class="cart-line-info"><strong>${escapeHTML(item.name)}</strong><small>${currency(item.unit_price)} each · ${currency(item.line_total)}</small></div>
        <div class="quantity-control">
          <button type="button" data-cart-change="${escapeHTML(item.cart_item_id)}" data-quantity="${item.quantity - 1}" aria-label="Decrease ${escapeHTML(item.name)} quantity">−</button>
          <span>${item.quantity}</span>
          <button type="button" data-cart-change="${escapeHTML(item.cart_item_id)}" data-quantity="${item.quantity + 1}" aria-label="Increase ${escapeHTML(item.name)} quantity">+</button>
        </div>
      </div>`).join('');
  }

  async function addDish(dishId) {
    try {
      state.cart = await api('/api/cart/items', { method: 'POST', body: JSON.stringify({ dish_id: dishId, quantity: 1 }) });
      renderCart();
      toast('Added to your cart.');
    } catch (error) {
      toast(error.message, true);
    }
  }

  async function changeCart(itemId, quantity) {
    try {
      state.cart = await api(`/api/cart/items/${encodeURIComponent(itemId)}`, { method: 'PATCH', body: JSON.stringify({ quantity: Math.max(0, quantity) }) });
      renderCart();
    } catch (error) {
      toast(error.message, true);
    }
  }

  async function clearCartAction() {
    try {
      state.cart = await api('/api/cart', { method: 'DELETE' });
      renderCart();
      toast('Cart cleared.');
    } catch (error) {
      toast(error.message, true);
    }
  }

  function renderToolTraceHTML(trace) {
    if (!trace || !trace.length) return '';
    return `<div class="tool-trace">${trace.map(t =>
      `<span class="tool-chip" title="${escapeHTML(t.detail || t.name)}"><strong>✓ ${escapeHTML(t.name)}</strong>${t.detail ? ` <span class="tool-detail">· ${escapeHTML(t.detail)}</span>` : ''}</span>`
    ).join('')}</div>`;
  }

  function appendMessage(role, text, trace = [], recommendations = [], usualPrompt = '') {
    const wrap = document.createElement('article');
    wrap.className = `message ${role === 'user' ? 'user-message' : 'assistant-message'}`;
    const avatar = role === 'user' ? (state.user?.name?.charAt(0)?.toUpperCase() || 'Y') : '✳';
    const time = new Intl.DateTimeFormat('en-IN', { hour: 'numeric', minute: '2-digit' }).format(new Date());
    const traceHTML = renderToolTraceHTML(trace);
    const recommendationsHTML = recommendations.length ? `<div class="recommendation-list">${recommendations.slice(0, 3).map(r => `<div class="recommendation"><div><strong>${escapeHTML(r.dish.name)}</strong><small>${escapeHTML(r.restaurant.name)} · ${currency(r.dish.price)} · ${r.eta_minutes} min</small></div><button type="button" data-add-dish="${escapeHTML(r.dish.id)}">Add</button></div>`).join('')}</div>` : '';
    const asksConfirm = role === 'assistant' && /reply \*\*yes\*\*/i.test(String(text));
    const asksSwitch = role === 'assistant' && /should i clear it and switch to/i.test(String(text));
    const quickConfirmHTML = asksConfirm
      ? `<div class="quick-confirm-row"><button type="button" class="quick-confirm-btn" data-quick-reply="yes">✓ Yes, confirm</button><button type="button" class="quick-cancel-btn" data-quick-reply="no">✕ Not now</button></div>`
      : (asksSwitch ? `<div class="quick-confirm-row"><button type="button" class="quick-confirm-btn" data-quick-reply="yes">✓ Yes, clear & switch</button><button type="button" class="quick-cancel-btn" data-quick-reply="no">✕ Keep current cart</button></div>` : (usualPrompt ? `<div class="quick-confirm-row"><button type="button" class="quick-confirm-btn" data-prompt="${escapeHTML(usualPrompt)}">✨ Yes, restore my usual</button></div>` : ''));
    wrap.innerHTML = `${role === 'user' ? '' : '<div class="message-avatar" aria-hidden="true">✳</div>'}<div class="message-content"><div class="message-meta">${role === 'user' ? 'You' : 'Genie'} <time>${time}</time></div><div class="message-bubble">${formatText(text)}</div>${quickConfirmHTML}${traceHTML}${recommendationsHTML}</div>${role === 'user' ? `<div class="message-avatar" aria-hidden="true">${escapeHTML(avatar)}</div>` : ''}`;
    $('#chatMessages').appendChild(wrap);
    $('#chatMessages').scrollTop = $('#chatMessages').scrollHeight;
    if (role === 'assistant' && state.speakReplies && 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window) {
      const spoken = String(text).replace(/\*\*/g, '').replace(/₹/g, 'rupees ').replace(/[•*_#]/g, ' ').replace(/\s+/g, ' ').trim();
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(spoken.slice(0, 1200)); utterance.lang = 'en-IN'; window.speechSynthesis.speak(utterance);
    }
    return wrap;
  }

  function upsertChatOrderTracker(order) {
    if (!order || !order.id) return;
    const steps = order.status_steps || ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED'];
    const currentIdx = steps.indexOf(order.status);
    const time = new Intl.DateTimeFormat('en-IN', { hour: 'numeric', minute: '2-digit' }).format(new Date());
    const readable = order.status.replaceAll('_', ' ');
    let card = document.querySelector(`[data-chat-order-id="${CSS.escape(order.id)}"]`);
    if (!card) {
      card = document.createElement('article');
      card.className = 'message assistant-message';
      card.dataset.chatOrderId = order.id;
      card.dataset.history = JSON.stringify([]);
      $('#chatMessages').appendChild(card);
    }
    let history = [];
    try { history = JSON.parse(card.dataset.history || '[]'); } catch { history = []; }
    if (!history.length || history[history.length - 1].status !== order.status) {
      history.push({ status: order.status, label: readable, time });
      card.dataset.history = JSON.stringify(history);
    }
    const timelineHTML = history.map(h => `<div class="chat-track-event"><span>● ${escapeHTML(h.label)}</span><time>${escapeHTML(h.time)}</time></div>`).join('');
    card.innerHTML = `
      <div class="message-avatar" aria-hidden="true">✳</div>
      <div class="message-content" style="width:100%">
        <div class="message-meta">Live SSE tracker <time>${time}</time></div>
        <div class="chat-order-card">
          <div class="live-order-top">
            <strong>Order #${escapeHTML(order.id.slice(0, 8).toUpperCase())} · ${escapeHTML(order.restaurant)}</strong>
            <span class="status-pill">${escapeHTML(readable)}</span>
          </div>
          <div class="order-track">${steps.map((s, i) => `<span class="${currentIdx >= i ? 'done' : ''}" title="${escapeHTML(s)}"></span>`).join('')}</div>
          <div class="chat-track-timeline">${timelineHTML}</div>
        </div>
      </div>`;
    $('#chatMessages').scrollTop = $('#chatMessages').scrollHeight;
  }

  async function sendMessage(text) {
    if (!state.user) { showAuth('login'); return; }
    if (state.busy || !text.trim()) return;
    state.busy = true; $('#sendButton').disabled = true; appendMessage('user', text);
    const streamWrap = appendMessage('assistant', 'Checking your preferences…');
    const bubble = streamWrap.querySelector('.message-bubble');
    const content = streamWrap.querySelector('.message-content');
    let traceContainer = document.createElement('div');
    traceContainer.className = 'tool-trace';
    content.appendChild(traceContainer);

    const trace = [];
    let streamedReply = '';
    let finalData = null;
    try {
      const response = await fetch('/api/chat/stream', { method: 'POST', headers: headers(), body: JSON.stringify({ message: text, session_id: state.chatSessionId }) });
      if (!response.ok) { const error = await response.json(); throw new Error(error.detail || 'Genie could not respond.'); }
      const reader = response.body.getReader(); const decoder = new TextDecoder(); let buffer = '';
      while (true) {
        const { value, done } = await reader.read(); if (done) break; buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split('\n\n'); buffer = chunks.pop() || '';
        for (const chunk of chunks) {
          const eventName = chunk.match(/^event:\s*(.+)$/m)?.[1]?.trim(); const dataLine = chunk.split('\n').find(x => x.startsWith('data:'));
          if (!dataLine) continue;
          let payload; try { payload = JSON.parse(dataLine.slice(5).trim()); } catch { continue; }
          if (eventName === 'start') state.chatSessionId = payload.session_id;
          if (eventName === 'tool') {
            trace.push(payload);
            traceContainer.innerHTML = trace.map(t =>
              `<span class="tool-chip" title="${escapeHTML(t.detail || t.name)}"><strong>✓ ${escapeHTML(t.name)}</strong>${t.detail ? ` <span class="tool-detail">· ${escapeHTML(t.detail)}</span>` : ''}</span>`
            ).join('');
            $('#chatMessages').scrollTop = $('#chatMessages').scrollHeight;
          }
          if (eventName === 'delta') {
            streamedReply += payload.chunk || '';
            bubble.innerHTML = formatText(streamedReply);
            $('#chatMessages').scrollTop = $('#chatMessages').scrollHeight;
          }
          if (eventName === 'final') finalData = payload;
        }
      }
      if (finalData) {
        state.chatSessionId = finalData.session_id || state.chatSessionId;
        streamWrap.remove();
        appendMessage('assistant', finalData.reply, finalData.tool_trace || trace, finalData.recommendations || []);
        state.cart = finalData.cart || state.cart; renderCart();
        if (finalData.group_order) {
          state.groupData = finalData.group_order;
          state.groupCode = finalData.group_order.code;
        }
        if (finalData.order) {
          renderLiveOrderBanner(finalData.order);
          upsertChatOrderTracker(finalData.order);
          if (finalData.order.status === 'CANCELLED') {
            toast(`Order ${finalData.order.id.slice(0, 8).toUpperCase()} cancelled.`);
          } else if (finalData.order.status === 'PLACED' && !/currently/i.test(finalData.reply)) {
            toast(`Order ${finalData.order.id.slice(0, 8).toUpperCase()} placed successfully.`);
            pollOrder(finalData.order.id);
            loadUsualPreference();
          }
        }
      } else {
        bubble.textContent = 'I didn’t receive a complete response. Please try again.';
      }
    } catch (error) {
      bubble.textContent = `I hit a snag: ${error.message}`;
    } finally {
      state.busy = false; $('#sendButton').disabled = false; $('#chatInput').focus();
    }
  }

  async function openCheckout() {
    if (!state.user) { showAuth('login'); return; }
    try {
      const preview = await api('/api/orders/preview', { method: 'POST', body: JSON.stringify({ confirm_over_2000: false }) });
      state.checkoutConfirmation = preview.confirmation_id; state.checkoutNeedsHighValue = !!preview.requires_high_value_confirmation; state.checkoutNeedsBudget = !!preview.requires_budget_confirmation;
      renderCheckout(preview); openModal('checkoutModal');
    } catch (error) { toast(error.message, true); }
  }

  function renderCheckout(preview) {
    const cart = preview.cart;
    const lines = cart.items.map(x => `<div class="checkout-line"><span>${x.quantity} × ${escapeHTML(x.name)}</span><strong>${currency(x.line_total)}</strong></div>`).join('');
    const warning = preview.requires_high_value_confirmation ? `<div class="high-value-warning"><strong>Extra confirmation required</strong><br>This cart is ${currency(cart.total)}, above the ₹2,000 safety threshold. Acknowledge this amount to continue; no order is placed yet.</div>` : (preview.requires_budget_confirmation ? `<div class="high-value-warning"><strong>Budget confirmation required</strong><br>This cart is ${currency(cart.total)}, above your saved budget of ${currency(state.user.budget)}. Approve this amount to continue; no order is placed yet.</div>` : '');
    $('#checkoutContent').innerHTML = `<div class="checkout-summary">${lines}<div class="checkout-line total"><span>Total</span><strong>${currency(cart.total)}</strong></div></div><p class="checkout-address">Delivering to ${escapeHTML(state.user.address || state.user.city)} · Estimated ${cart.eta_minutes} min</p>${warning}`;
    $('#placeOrderButton').textContent = preview.requires_high_value_confirmation ? 'Acknowledge amount & continue →' : (preview.requires_budget_confirmation ? 'Approve budget & continue →' : 'Confirm & place order →');
    $('#checkoutError').textContent = '';
  }

  async function confirmCheckout() {
    const button = $('#placeOrderButton'); button.disabled = true;
    try {
      if (state.checkoutNeedsHighValue) {
        const preview = await api('/api/orders/preview', { method: 'POST', body: JSON.stringify({ confirm_over_2000: true }) });
        state.checkoutConfirmation = preview.confirmation_id; state.checkoutNeedsHighValue = false; renderCheckout(preview); toast('High-value amount acknowledged. Review and confirm to place.');
      } else if (state.checkoutNeedsBudget) {
        const preview = await api('/api/orders/preview', { method: 'POST', body: JSON.stringify({ confirm_budget_overage: true }) });
        state.checkoutConfirmation = preview.confirmation_id; state.checkoutNeedsBudget = false; renderCheckout(preview); toast('Budget overage acknowledged. Review and confirm to place.');
      } else {
        if (!state.checkoutConfirmation) throw new Error('The order preview expired. Please review again.');
        const order = await api('/api/orders', { method: 'POST', body: JSON.stringify({ confirmation_id: state.checkoutConfirmation }) });
        closeModal($('#checkoutModal')); state.checkoutConfirmation = null; await loadCart(); toast('Your order is placed.');
        appendMessage('assistant', `Your order **#${order.id.slice(0, 8).toUpperCase()}** is placed! Total: **${currency(order.total)}**. Live updates will stream right here.`);
        renderLiveOrderBanner(order);
        upsertChatOrderTracker(order);
        pollOrder(order.id);
        loadUsualPreference();
      }
    } catch (error) { $('#checkoutError').textContent = error.message; }
    finally { button.disabled = false; }
  }

  async function pollOrder(orderId, silentInitial = false) {
    let last = silentInitial && state.activeOrder?.id === orderId ? state.activeOrder.status : '';
    const announce = order => {
      renderLiveOrderBanner(order);
      upsertChatOrderTracker(order);
      if (order.status === last) return;
      last = order.status;
      const readable = order.status.replaceAll('_', ' ').toLowerCase();
      toast(`Order status: ${readable}.`);
    };
    try {
      const response = await fetch(`/api/orders/${encodeURIComponent(orderId)}/events`, {
        headers: { Authorization: `Bearer ${state.token}`, Accept: 'text/event-stream' }
      });
      if (!response.ok || !response.body) throw new Error('Live updates unavailable');
      const reader = response.body.getReader(); const decoder = new TextDecoder(); let buffer = '';
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const blocks = buffer.split('\n\n'); buffer = blocks.pop() || '';
        for (const block of blocks) {
          const dataLine = block.split('\n').find(line => line.startsWith('data:'));
          if (!dataLine) continue;
          try { const order = JSON.parse(dataLine.slice(5).trim()); announce(order); if (['DELIVERED', 'CANCELLED'].includes(order.status)) { await reader.cancel(); return; } } catch { /* ignore */ }
        }
      }
      if (['DELIVERED', 'CANCELLED'].includes(last)) return;
    } catch { /* fallback to polling */ }
    for (let i = 0; i < 30; i++) {
      await new Promise(resolve => window.setTimeout(resolve, 5000));
      try { const order = await api(`/api/orders/${encodeURIComponent(orderId)}`); announce(order); if (['DELIVERED', 'CANCELLED'].includes(order.status)) break; }
      catch { break; }
    }
  }

  async function showOrders() {
    try {
      const result = await api('/api/orders');
      if (!result.orders.length) $('#ordersContent').innerHTML = '<div class="cart-empty"><span aria-hidden="true">♧</span><p>No orders yet.</p><small>Your next delicious order will show up here.</small></div>';
      else $('#ordersContent').innerHTML = result.orders.map(o => `<article class="order-card"><div class="order-card-top"><strong>Order #${o.id.slice(0, 8).toUpperCase()}</strong><span class="status-pill">${o.status.replaceAll('_', ' ')}</span></div><p>${escapeHTML(o.restaurant)} · ${o.items.map(x => `${x.quantity} × ${escapeHTML(x.name)}`).join(', ')} · ${currency(o.total)}</p><div class="order-track">${o.status_steps.slice(0, 5).map((s, i) => `<span class="${o.status_steps.indexOf(o.status) >= i ? 'done' : ''}" title="${s}"></span>`).join('')}</div>${!['DELIVERED','CANCELLED','OUT_FOR_DELIVERY'].includes(o.status) ? `<button type="button" class="text-button" style="margin:8px 0 0" data-cancel-order="${o.id}">Cancel order</button>` : ''}</article>`).join('');
      openModal('ordersModal');
    } catch (error) { toast(error.message, true); }
  }

  // ----------------------- Group orders via shared link -----------------------

  function openGroupModal() {
    if (state.groupData) {
      renderGroupModal();
      openModal('groupModal');
      subscribeGroupEvents(state.groupData.code);
      return;
    }
    if (!state.user) {
      showAuth('login');
      toast('Sign in (or use Demo) to host a group order, or open a friend’s shared link.');
      return;
    }
    renderGroupCreateView();
    openModal('groupModal');
  }

  function renderGroupCreateView(presetRestaurantId = '') {
    $('#groupTitle').textContent = 'Start a group order.';
    $('#groupSubtitle').textContent = 'Create a shared link so friends can add their own dishes with per-person diet & allergen checks.';
    const hasCart = !!(state.cart?.items?.length);
    $('#groupContent').innerHTML = `
      <form id="groupCreateForm" class="stack-form">
        <div><label for="groupOrderName">Group order name</label><input id="groupOrderName" type="text" placeholder="e.g. Friday Lunch Squad" value="${escapeHTML(state.user.name.split(' ')[0])}’s Group Order"></div>
        ${hasCart && !presetRestaurantId ? `<label class="check-filter" style="display:flex;align-items:center;gap:8px;font-size:11px;color:#4f6055"><input type="checkbox" id="groupImportCart" checked> Import my current cart items (${state.cart.item_count})</label>` : ''}
        <input type="hidden" id="groupPresetRestaurant" value="${escapeHTML(presetRestaurantId)}">
        <div class="modal-actions"><button type="button" class="secondary-button" data-close-modal>Cancel</button><button type="submit" class="primary-button">Create shareable link →</button></div>
      </form>
      <div class="demo-divider"><span>OR JOIN WITH A CODE</span></div>
      <div class="group-share-row">
        <input id="joinGroupCodeInput" type="text" placeholder="Paste group code (e.g. AB12CD34)">
        <button type="button" class="primary-button" id="joinGroupCodeButton" style="height:36px">Join</button>
      </div>
    `;
    $('#groupCreateForm')?.addEventListener('submit', async e => {
      e.preventDefault();
      const title = $('#groupOrderName').value.trim();
      const restaurantId = $('#groupPresetRestaurant').value || null;
      const importCart = !!$('#groupImportCart')?.checked;
      try {
        const snap = await api('/api/group-orders', { method: 'POST', body: JSON.stringify({ title, restaurant_id: restaurantId, import_cart: importCart }) });
        state.groupData = snap;
        state.groupCode = snap.code;
        renderGroupModal();
        subscribeGroupEvents(snap.code);
        toast('Group order created! Share the link with friends.');
      } catch (err) { toast(err.message, true); }
    });
    $('#joinGroupCodeButton')?.addEventListener('click', () => {
      const code = $('#joinGroupCodeInput').value.trim().toUpperCase();
      if (code) openGroupByCode(code);
    });
  }

  async function openGroupByCode(code) {
    try {
      state.groupData = await api(`/api/group-orders/${encodeURIComponent(code)}`, { skipAuthModal: true });
      state.groupCode = state.groupData.code;
      renderGroupModal();
      openModal('groupModal');
      subscribeGroupEvents(state.groupData.code);
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function subscribeGroupEvents(code) {
    if (state.groupStreamAbort) state.groupStreamAbort.abort();
    const controller = new AbortController();
    state.groupStreamAbort = controller;

    // Helper: fetch the latest snapshot and re-render the modal if open.
    async function refreshSnap() {
      try {
        const snap = await fetch(`/api/group-orders/${encodeURIComponent(code)}`, { signal: controller.signal });
        if (!snap.ok) return;
        const data = await snap.json();
        if (JSON.stringify(data) !== JSON.stringify(state.groupData)) {
          state.groupData = data;
          if (!$('#groupModal').hidden) renderGroupModal(false);
        }
      } catch { /* aborted */ }
    }

    // Poll every 4 seconds so the view is always fresh even if SSE fails.
    const pollId = setInterval(refreshSnap, 4000);
    controller.signal.addEventListener('abort', () => clearInterval(pollId));

    // Also subscribe to SSE for instant updates.
    async function connect() {
      try {
        const response = await fetch(`/api/group-orders/${encodeURIComponent(code)}/events`, {
          headers: { Accept: 'text/event-stream' },
          signal: controller.signal,
        });
        if (!response.ok || !response.body) return;
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const blocks = buffer.split('\n\n');
          buffer = blocks.pop() || '';
          for (const block of blocks) {
            const line = block.split('\n').find(x => x.startsWith('data:'));
            if (!line) continue;
            try {
              const snap = JSON.parse(line.slice(5).trim());
              state.groupData = snap;
              if (!$('#groupModal').hidden) renderGroupModal(false);
            } catch { /* ignore */ }
          }
        }
        // Stream ended naturally (60 iterations) — reconnect after 1 s.
        if (!controller.signal.aborted) setTimeout(connect, 1000);
      } catch { /* aborted or offline — polling covers it */ }
    }
    connect();
  }

  async function loadGroupMenuOrRestaurants(group) {
    const friend = state.groupFriend;
    const container = $('#groupBrowserArea');
    if (!container) return;
    const params = new URLSearchParams({ diet: friend.diet, allergens: friend.allergens });
    try {
      if (group.restaurant_id) {
        const menu = await api(`/api/group-orders/${encodeURIComponent(group.code)}/menu/${encodeURIComponent(group.restaurant_id)}?${params}`, { skipAuthModal: true });
        const safeDishes = menu.dishes.filter(d => d.safe_for_user);
        container.innerHTML = `<div class="menu-section-title" style="margin-top:8px">${escapeHTML(menu.restaurant.name)} · ${safeDishes.length} SAFE DISHES FOR ${escapeHTML(friend.diet.toUpperCase())}</div>
          <div class="dish-list" style="max-height:210px;overflow:auto">${safeDishes.map(d => `
            <article class="dish-card">
              <div class="dish-card-top"><div><h3>${escapeHTML(d.name)}</h3><p>${d.veg_type === 'veg' ? '● Veg' : d.veg_type === 'egg' ? '◐ Egg' : '● Non-veg'} · 🌶 ${d.spice_level}/5</p></div><span class="dish-price">${currency(d.price)}</span></div>
              <div class="dish-card-foot"><div class="dish-badges">${d.allergens.length ? `<span class="mini-badge warning">${escapeHTML(d.allergens.join(', '))}</span>` : '<span class="mini-badge">Allergen clear</span>'}</div><button type="button" class="add-dish-button" data-group-add-dish="${escapeHTML(d.id)}" ${group.status === 'OPEN' ? '' : 'disabled'}>＋ Add</button></div>
            </article>`).join('') || '<p style="font-size:11px;color:#7d8b81">No dishes match this diet/allergen combo at this restaurant.</p>'}</div>`;
      } else {
        const list = await api(`/api/group-orders/${encodeURIComponent(group.code)}/restaurants?${params}`, { skipAuthModal: true });
        container.innerHTML = `<div class="menu-section-title" style="margin-top:8px">PICK A RESTAURANT IN ${escapeHTML(group.city.toUpperCase())} TO START</div>
          <div class="dish-list" style="max-height:200px;overflow:auto">${list.restaurants.slice(0, 8).map(r => `
            <article class="dish-card">
              <div class="dish-card-top"><div><h3>${escapeHTML(r.name)}</h3><p>${escapeHTML(r.cuisine)} · ★ ${Number(r.rating).toFixed(1)}</p></div><span class="dish-price">${r.best_eta_minutes || r.eta_minutes}m</span></div>
              <div class="dish-card-foot"><span class="mini-badge">${r.eligible_dishes} safe</span><button type="button" class="add-dish-button" data-group-pick-restaurant="${escapeHTML(r.id)}">Open menu →</button></div>
            </article>`).join('')}</div>`;
      }
    } catch (err) {
      container.innerHTML = `<p class="form-error">${escapeHTML(err.message)}</p>`;
    }
  }

  function renderGroupModal(refreshMenu = true) {
    const g = state.groupData;
    if (!g) return;
    const shareUrl = `${window.location.origin}/?group=${g.code}`;
    const defaultName = state.groupFriend.name || state.user?.name || 'Friend';
    $('#groupTitle').textContent = g.title || 'Group Order';
    $('#groupSubtitle').textContent = `Hosted by ${g.host_name} in ${g.city}${g.restaurant ? ` · ${g.restaurant.name}` : ''} · Status: ${g.status}`;
    const splitHTML = g.participant_totals?.length
      ? `<div class="menu-section-title">SPLIT BY PERSON</div><div class="group-split-grid">${g.participant_totals.map(p => `<div class="group-split-card"><strong>${escapeHTML(p.participant_name)}</strong><small>${p.item_count} item(s) · ${currency(p.total)}</small></div>`).join('')}</div>`
      : '';
    const itemsHTML = g.items?.length
      ? `<div class="group-items-list">${g.items.map(it => `<div class="group-item-row"><div class="cart-line-info"><strong>${escapeHTML(it.name)}</strong><small>${escapeHTML(it.participant_name)} (${escapeHTML(it.participant_diet)}) · ${currency(it.line_total)}</small></div>${g.status === 'OPEN' ? `<div class="quantity-control"><button type="button" data-group-qty="${escapeHTML(it.id)}" data-qty="${it.quantity - 1}">−</button><span>${it.quantity}</span><button type="button" data-group-qty="${escapeHTML(it.id)}" data-qty="${it.quantity + 1}">+</button></div>` : `<strong>×${it.quantity}</strong>`}</div>`).join('')}</div>`
      : '<div class="cart-empty" style="margin:10px 0"><p>No dishes added yet.</p><small>Pick a dish below or share the link so friends can add theirs.</small></div>';

    $('#groupContent').innerHTML = `
      <div class="group-share-box">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><strong style="font-size:11px">Share this link with friends</strong><span class="status-pill">Code: ${escapeHTML(g.code)}</span></div>
        <div class="group-share-row">
          <input type="text" readonly value="${escapeHTML(shareUrl)}" id="groupShareUrlInput" aria-label="Group share link">
          <button type="button" class="primary-button" id="copyGroupLinkBtn" style="height:36px">Copy link</button>
        </div>
      </div>
      <div class="group-friend-bar">
        <label>Your name<input type="text" id="friendNameInput" value="${escapeHTML(defaultName)}" placeholder="Your name"></label>
        <label>Your diet<select id="friendDietSelect"><option value="veg" ${state.groupFriend.diet === 'veg' ? 'selected' : ''}>Veg</option><option value="jain" ${state.groupFriend.diet === 'jain' ? 'selected' : ''}>Jain</option><option value="eggetarian" ${state.groupFriend.diet === 'eggetarian' ? 'selected' : ''}>Eggetarian</option><option value="nonveg" ${state.groupFriend.diet === 'nonveg' ? 'selected' : ''}>Non-veg</option></select></label>
        <label>Avoid allergens<input type="text" id="friendAllergensInput" value="${escapeHTML(state.groupFriend.allergens)}" placeholder="e.g. peanut, dairy"></label>
      </div>
      ${splitHTML}
      <div class="menu-section-title">GROUP CART · ${g.item_count} ITEMS · TOTAL ${currency(g.total)}</div>
      ${itemsHTML}
      <div id="groupBrowserArea"></div>
      <div class="modal-actions" style="margin-top:14px">
        <button type="button" class="secondary-button" id="newGroupOrderBtn">Start another group</button>
        ${state.user && g.items.length && g.status === 'OPEN' ? `<button type="button" class="primary-button" id="checkoutGroupBtn">Move to my cart & checkout →</button>` : ''}
      </div>
    `;

    $('#copyGroupLinkBtn')?.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(shareUrl); toast('Group order link copied!'); }
      catch { $('#groupShareUrlInput').select(); toast('Link selected — press Ctrl+C to copy.'); }
    });
    const syncFriend = (reload) => {
      state.groupFriend.name = $('#friendNameInput').value.trim();
      state.groupFriend.diet = $('#friendDietSelect').value;
      state.groupFriend.allergens = $('#friendAllergensInput').value.trim();
      localStorage.setItem('twiggy_friend_name', state.groupFriend.name);
      localStorage.setItem('twiggy_friend_diet', state.groupFriend.diet);
      localStorage.setItem('twiggy_friend_allergens', state.groupFriend.allergens);
      if (reload) loadGroupMenuOrRestaurants(state.groupData);
    };
    $('#friendNameInput')?.addEventListener('input', () => syncFriend(false));
    $('#friendDietSelect')?.addEventListener('change', () => syncFriend(true));
    $('#friendAllergensInput')?.addEventListener('change', () => syncFriend(true));
    $('#newGroupOrderBtn')?.addEventListener('click', () => {
      state.groupData = null; state.groupCode = '';
      if (state.user) renderGroupCreateView(); else { closeModal($('#groupModal')); showAuth('login'); }
    });
    $('#checkoutGroupBtn')?.addEventListener('click', async () => {
      try {
        const res = await api(`/api/group-orders/${encodeURIComponent(g.code)}/checkout`, { method: 'POST' });
        state.cart = res.cart;
        state.groupData = res.group;
        renderCart();
        closeModal($('#groupModal'));
        if (res.skipped?.length) toast(`Moved eligible items; skipped ${res.skipped.length} item(s) due to your profile.`, true);
        else toast(res.message);
        openCheckout();
      } catch (err) { toast(err.message, true); }
    });

    if (refreshMenu) loadGroupMenuOrRestaurants(g);
  }

  async function saveProfile(event) {
    event.preventDefault(); const form = new FormData(event.currentTarget);
    const payload = { city: form.get('city'), diet: form.get('diet'), allergens: String(form.get('allergens') || '').split(',').map(x => x.trim()).filter(Boolean), budget: Number(form.get('budget')), address: String(form.get('address') || '') };
    try {
      state.user = await api('/api/me/profile', { method: 'PUT', body: JSON.stringify(payload) });
      updateHeader();
      await Promise.all([loadRestaurants(), loadCart(), loadContextualSuggestions()]);
      closeModal($('#profileModal'));
      toast('Your preferences are saved.');
    } catch (error) { $('#profileError').textContent = error.message; }
  }

  function openProfile() {
    if (!state.user) { showAuth('login'); return; }
    $('#profileCity').value = state.user.city; $('#profileDiet').value = state.user.diet; $('#profileAllergens').value = (state.user.allergens || []).join(', '); $('#profileBudget').value = state.user.budget; $('#profileAddress').value = state.user.address || ''; $('#profileError').textContent = ''; openModal('profileModal');
  }

  $('#authForm').addEventListener('submit', async event => {
    event.preventDefault(); const form = new FormData(event.currentTarget); const mode = state.authMode;
    const payload = { email: form.get('email'), password: form.get('password') };
    if (mode === 'signup') Object.assign(payload, { name: form.get('name'), city: form.get('city'), diet: form.get('diet'), budget: Number(form.get('budget')), allergens: String(form.get('allergens') || '').split(',').map(x => x.trim()).filter(Boolean), address: form.get('address') || '' });
    $('#authSubmit').disabled = true; $('#authError').textContent = '';
    try {
      const result = await api(`/api/auth/${mode === 'signup' ? 'signup' : 'login'}`, { method: 'POST', body: JSON.stringify(payload) });
      state.token = result.token; state.user = result.user; localStorage.setItem('twiggy_token', state.token); closeModal($('#authModal')); updateHeader();
      await Promise.all([loadRestaurants(), loadCart(), loadContextualSuggestions(), refreshActiveOrderBanner(), loadUsualPreference()]);
      toast(`Welcome${state.user.name ? `, ${state.user.name.split(' ')[0]}` : ''}!`);
    } catch (error) { $('#authError').textContent = error.message; }
    finally { $('#authSubmit').disabled = false; }
  });

  $('#demoAuthButton').addEventListener('click', startDemoSession);
  $('#loginTab').addEventListener('click', () => showAuth('login'));
  $('#signupTab').addEventListener('click', () => showAuth('signup'));
  $('#signinButton').addEventListener('click', () => showAuth('login'));
  $('#profileButton').addEventListener('click', openProfile);
  $('#locationButton').addEventListener('click', openProfile);
  $('#editPreferencesButton').addEventListener('click', openProfile);
  $('#ordersButton').addEventListener('click', showOrders);
  $('#groupOrderButton').addEventListener('click', openGroupModal);
  $('#startGroupFromCartButton').addEventListener('click', () => {
    if (!state.user) { showAuth('login'); return; }
    state.groupData = null;
    renderGroupCreateView(state.cart?.restaurant_id || '');
    openModal('groupModal');
  });
  $('#clearCartButton').addEventListener('click', clearCartAction);
  $('#liveOrderOpenButton').addEventListener('click', showOrders);
  $('#askContextGenieButton').addEventListener('click', () => {
    const prompt = state.contextData?.prompts?.[0] || "What's good right now?";
    sendMessage(prompt);
  });
  $('#logoutButton').addEventListener('click', () => { closeModal($('#profileModal')); logout(true); });
  $('#profileForm').addEventListener('submit', saveProfile);
  $('#filterButton').addEventListener('click', () => { const panel = $('#filterPanel'); panel.hidden = !panel.hidden; $('#filterButton').setAttribute('aria-expanded', String(!panel.hidden)); });
  for (const [id, key] of [['cuisineFilter','cuisine'],['ratingFilter','min_rating'],['etaFilter','max_eta'],['vegFilter','veg_only']]) {
    $('#' + id).addEventListener('change', event => { state.filters[key] = event.target.type === 'checkbox' ? event.target.checked : event.target.value; updateCountFilters(); loadRestaurants(); });
  }
  $('#clearFilters').addEventListener('click', () => { state.filters = { cuisine: '', min_rating: '', max_eta: '', veg_only: false }; $('#cuisineFilter').value = ''; $('#ratingFilter').value = ''; $('#etaFilter').value = ''; $('#vegFilter').checked = false; updateCountFilters(); loadRestaurants(); });
  let searchTimer;
  $('#searchInput').addEventListener('input', () => { window.clearTimeout(searchTimer); searchTimer = window.setTimeout(loadRestaurants, 250); });
  document.querySelectorAll('.category-chip').forEach(button => button.addEventListener('click', () => {
    document.querySelectorAll('.category-chip').forEach(x => x.classList.remove('active')); button.classList.add('active'); state.filters.cuisine = button.dataset.category; $('#cuisineFilter').value = state.filters.cuisine; updateCountFilters(); loadRestaurants();
  }));
  $('#restaurantGrid').addEventListener('click', event => { const button = event.target.closest('[data-menu]'); if (button) openMenu(button.dataset.menu); });

  document.addEventListener('click', async event => {
    const add = event.target.closest('[data-add-dish]'); if (add) addDish(add.dataset.addDish);
    const cartChange = event.target.closest('[data-cart-change]'); if (cartChange) changeCart(cartChange.dataset.cartChange, Number(cartChange.dataset.quantity));
    const cancel = event.target.closest('[data-cancel-order]'); if (cancel) api(`/api/orders/${cancel.dataset.cancelOrder}/cancel`, { method: 'POST' }).then(() => { toast('Order cancelled.'); showOrders(); refreshActiveOrderBanner(); }).catch(e => toast(e.message, true));
    const promptBtn = event.target.closest('[data-prompt]'); if (promptBtn) sendMessage(promptBtn.dataset.prompt);
    const quickReply = event.target.closest('[data-quick-reply]'); if (quickReply) sendMessage(quickReply.dataset.quickReply);
    const startGroupRest = event.target.closest('[data-start-group-restaurant]');
    if (startGroupRest) {
      closeModal($('#menuModal'));
      if (!state.user) { showAuth('login'); return; }
      state.groupData = null;
      renderGroupCreateView(startGroupRest.dataset.startGroupRestaurant);
      openModal('groupModal');
    }
    const groupPick = event.target.closest('[data-group-pick-restaurant]');
    if (groupPick && state.groupData) {
      state.groupData = { ...state.groupData, restaurant_id: groupPick.dataset.groupPickRestaurant };
      loadGroupMenuOrRestaurants(state.groupData);
    }
    const groupAdd = event.target.closest('[data-group-add-dish]');
    if (groupAdd && state.groupData) {
      try {
        const friendName = ($('#friendNameInput')?.value || state.groupFriend.name || state.user?.name || 'Friend').trim();
        const friendDiet = $('#friendDietSelect')?.value || state.groupFriend.diet || 'nonveg';
        const friendAllergens = ($('#friendAllergensInput')?.value || state.groupFriend.allergens || '').split(',').map(x => x.trim()).filter(Boolean);
        state.groupData = await api(`/api/group-orders/${encodeURIComponent(state.groupData.code)}/items`, {
          method: 'POST', skipAuthModal: true,
          body: JSON.stringify({ dish_id: groupAdd.dataset.groupAddDish, quantity: 1, participant_name: friendName, participant_diet: friendDiet, participant_allergens: friendAllergens }),
        });
        renderGroupModal(true);
        toast('Added to group order!');
      } catch (err) { toast(err.message, true); }
    }
    const groupQty = event.target.closest('[data-group-qty]');
    if (groupQty && state.groupData) {
      try {
        state.groupData = await api(`/api/group-orders/${encodeURIComponent(state.groupData.code)}/items/${encodeURIComponent(groupQty.dataset.groupQty)}`, {
          method: 'PATCH', skipAuthModal: true,
          body: JSON.stringify({ quantity: Math.max(0, Number(groupQty.dataset.qty)) }),
        });
        renderGroupModal(true);
      } catch (err) { toast(err.message, true); }
    }
  });

  $('#chatForm').addEventListener('submit', event => { event.preventDefault(); const text = $('#chatInput').value.trim(); if (!text) return; $('#chatInput').value = ''; $('#chatInput').style.height = 'auto'; sendMessage(text); });
  const VoiceRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (VoiceRecognition) {
    const recognizer = new VoiceRecognition(); recognizer.lang = 'en-IN'; recognizer.interimResults = false; recognizer.maxAlternatives = 1;
    recognizer.onstart = () => { $('#voiceInputButton').classList.add('listening'); $('#voiceInputButton').setAttribute('aria-pressed', 'true'); $('#voiceInputButton').setAttribute('aria-label', 'Stop voice input'); toast('Listening… speak your food order.'); };
    recognizer.onresult = event => { const transcript = event.results?.[0]?.[0]?.transcript || ''; if (transcript) { $('#chatInput').value = transcript; $('#chatInput').dispatchEvent(new Event('input', { bubbles: true })); sendMessage(transcript); } };
    recognizer.onerror = event => toast(`Voice input error: ${event.error || 'please try again'}.`, true);
    recognizer.onend = () => { $('#voiceInputButton').classList.remove('listening'); $('#voiceInputButton').setAttribute('aria-pressed', 'false'); $('#voiceInputButton').setAttribute('aria-label', 'Start voice input'); };
    $('#voiceInputButton').addEventListener('click', () => { try { if ($('#voiceInputButton').getAttribute('aria-pressed') === 'true') recognizer.stop(); else recognizer.start(); } catch { toast('Voice input is already active.'); } });
  } else {
    $('#voiceInputButton').disabled = true; $('#voiceInputButton').title = 'Voice input is not supported in this browser';
  }
  $('#voiceOutputButton').addEventListener('click', () => {
    state.speakReplies = !state.speakReplies;
    $('#voiceOutputButton').setAttribute('aria-pressed', String(state.speakReplies));
    $('#voiceOutputButton').setAttribute('aria-label', state.speakReplies ? 'Turn off spoken replies' : 'Turn on spoken replies');
    if (!('speechSynthesis' in window)) { state.speakReplies = false; $('#voiceOutputButton').setAttribute('aria-pressed', 'false'); toast('Spoken replies are not supported in this browser.', true); return; }
    if (!state.speakReplies) window.speechSynthesis.cancel();
    toast(state.speakReplies ? 'Spoken replies are on.' : 'Spoken replies are off.');
  });
  $('#chatInput').addEventListener('keydown', event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); $('#chatForm').requestSubmit(); } });
  $('#chatInput').addEventListener('input', event => { event.target.style.height = 'auto'; event.target.style.height = `${Math.min(event.target.scrollHeight, 95)}px`; });
  $('#checkoutButton').addEventListener('click', openCheckout);
  $('#placeOrderButton').addEventListener('click', confirmCheckout);
  $('#viewCartButton').addEventListener('click', () => $('#cart-heading').scrollIntoView({ behavior: 'smooth', block: 'center' }));
  $('#clearChatButton').addEventListener('click', () => { state.chatSessionId = null; $('#chatMessages').innerHTML = '<div class="date-divider"><span>NEW GENIE SESSION</span></div><article class="message assistant-message"><div class="message-avatar" aria-hidden="true">✳</div><div class="message-content"><div class="message-meta">Genie <time>just now</time></div><div class="message-bubble">A fresh start! What are we craving?</div></div></article>'; });
  $('#chatInfoButton').addEventListener('click', () => toast('Genie checks diet, allergens, restaurant status and order confirmation in the commerce backend.'));
  document.addEventListener('keydown', event => { if (event.key === 'Escape') document.querySelectorAll('.modal-backdrop:not([hidden])').forEach(closeModal); if (event.key === '/' && !['INPUT','TEXTAREA'].includes(document.activeElement.tagName)) { event.preventDefault(); $('#searchInput').focus(); } });

  bootstrap();
})();
