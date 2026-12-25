const state = {
  token: localStorage.getItem("hb_token") || null,
  user: null,
  store: null,
  categories: [],
  products: [],
  cart: JSON.parse(localStorage.getItem("hb_cart") || "{}"), // { [productId]: qty }
  activeView: "menu",
  activeCategory: null,
  vegOnly: false,
  bestsellerOnly: false,
  searchQuery: "",
  activeAdminTab: "orders",
  adminStatusFilter: "all",
  adminSearch: "",
  riders: [],
  pendingPaymentSession: null,
  paymentFromCheckout: false,
  lastNewOrderCount: null,
  otpTargetCode: null,
  rejectTargetCode: null,
  pollTimer: null,
};

const rupees = (paise) => `₹${Math.round((paise || 0) / 100)}`;
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function fmtTime(iso) {
  if (!iso) return "";
  // Ensure timestamps without explicit timezone offset are parsed as UTC before converting to IST
  let normalized = String(iso).trim();
  if (!/[zZ]|[+-]\d{2}:\d{2}$/.test(normalized)) {
    normalized += "Z";
  }
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  }) + " IST";
}

function getPaymentBadge(o, forRider = false) {
  const isCod = o.payment_mode === "cod";
  const st = o.payment_status || "pending";
  if (isCod) {
    if (st === "paid" || o.cod_collected) {
      return { cls: "paid", text: "COD • PAID (CASH)" };
    }
    if (o.status === "cancelled" || o.status === "rejected") {
      return { cls: "cancelled", text: "COD • CANCELLED" };
    }
    if (forRider) {
      return { cls: "rejected", text: `COLLECT ${rupees(o.total_paise)} (COD)` };
    }
    return { cls: "cod", text: "COD • PAY ON DELIVERY" };
  }
  // Online / UPI payment
  if (st === "paid") return { cls: "paid", text: forRider ? "UPI • PAID ✓" : "UPI • PAID" };
  if (st === "verification_pending") return { cls: "verification_pending", text: "UPI • VERIFY UTR" };
  if (st === "refunded") return { cls: "refunded", text: "UPI • REFUNDED" };
  if (st === "failed") return { cls: "failed", text: "UPI • FAILED" };
  return { cls: "pending", text: "UPI • PENDING" };
}

function showToast(msg, type = "info") {
  const wrap = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

function launchConfetti() {
  const colors = ["#ff5200", "#ff9900", "#16a36b", "#ec4899", "#3b82f6", "#facc15"];
  for (let i = 0; i < 36; i++) {
    const piece = document.createElement("div");
    piece.className = "confetti-piece";
    piece.style.left = `${Math.random() * 100}vw`;
    piece.style.background = colors[i % colors.length];
    piece.style.animationDelay = `${Math.random() * 0.35}s`;
    piece.style.transform = `rotate(${Math.random() * 360}deg)`;
    document.body.appendChild(piece);
    setTimeout(() => piece.remove(), 2200);
  }
}

function applyTheme(dark) {
  document.body.classList.toggle("dark", dark);
  const btn = document.getElementById("themeToggleBtn");
  if (btn) btn.textContent = dark ? "☀️" : "🌙";
  localStorage.setItem("hb_dark", dark ? "1" : "0");
}

function playNewOrderChime() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [660, 880].forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.frequency.value = freq;
      osc.type = "sine";
      gain.gain.setValueAtTime(0.14, ctx.currentTime + idx * 0.14);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + idx * 0.14 + 0.28);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(ctx.currentTime + idx * 0.14);
      osc.stop(ctx.currentTime + idx * 0.14 + 0.3);
    });
  } catch {}
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (opts.body && typeof opts.body === "object") {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  const res = await fetch(path, { ...opts, headers });
  let data = null;
  try { data = await res.json(); } catch {}
  if (!res.ok) {
    if (res.status === 401 && path !== "/api/auth/login" && state.token) {
      state.token = null;
      state.user = null;
      localStorage.removeItem("hb_token");
      renderAuthUI();
      openModal("authModal");
    }
    throw new Error((data && data.detail) || `Request failed (${res.status})`);
  }
  return data;
}

function saveCart() {
  localStorage.setItem("hb_cart", JSON.stringify(state.cart));
  updateCartUI();
}

function getCartItemsDetailed() {
  const byId = new Map(state.products.map((p) => [p.id, p]));
  const items = [];
  for (const [idStr, qty] of Object.entries(state.cart)) {
    const p = byId.get(Number(idStr));
    if (p && qty > 0) items.push({ product: p, qty, lineTotal: p.price_paise * qty });
  }
  return items;
}

// ---------------------------------------------------------------------------
// Init & Auth
// ---------------------------------------------------------------------------

async function init() {
  applyTheme(localStorage.getItem("hb_dark") === "1");
  bindEvents();
  try {
    await Promise.all([loadStoreStatus(), loadCategories(), loadProducts()]);
    if (state.token) {
      try {
        const data = await api("/api/auth/me");
        state.user = data.user;
      } catch {
        state.token = null;
        localStorage.removeItem("hb_token");
      }
    }
    renderAuthUI();
    updateCartUI();
    startPolling();
  } finally {
    const splash = document.getElementById("appSplash");
    if (splash) {
      setTimeout(() => splash.classList.add("hide"), 320);
      setTimeout(() => splash.remove(), 780);
    }
  }
}

function startPolling() {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    await loadStoreStatus();
    if (state.user?.role === "admin") {
      await checkAdminNewOrdersBadge();
      if (state.activeView === "admin" && state.activeAdminTab === "orders") {
        await loadAdminOrders(true);
      }
    }
    if (state.activeView === "orders" && state.user) {
      await loadMyOrders(true);
    }
    if (state.activeView === "delivery" && (state.user?.role === "delivery" || state.user?.role === "admin")) {
      await loadDeliveryOrders(true);
    }
  }, 6000);
}

function renderAuthUI() {
  const authBtn = document.getElementById("authBtn");
  const pill = document.getElementById("userPill");
  const navAdmin = document.getElementById("navAdminBtn");
  const navDelivery = document.getElementById("navDeliveryBtn");

  if (state.user) {
    authBtn.classList.add("hidden");
    pill.classList.remove("hidden");
    document.getElementById("userAvatar").textContent = (state.user.name || "U")[0].toUpperCase();
    document.getElementById("userNameLabel").textContent = state.user.name;
    document.getElementById("userRoleLabel").textContent = state.user.role;
    navAdmin.classList.toggle("hidden", state.user.role !== "admin");
    navDelivery.classList.toggle("hidden", !["delivery", "admin"].includes(state.user.role));

    document.getElementById("checkoutBlock").value = state.user.hostel_block || "";
    document.getElementById("checkoutRoom").value = state.user.room_number || "";
    document.getElementById("checkoutPhone").value = state.user.phone || "";
    if (state.user.role === "admin") checkAdminNewOrdersBadge();
  } else {
    authBtn.classList.remove("hidden");
    pill.classList.add("hidden");
    navAdmin.classList.add("hidden");
    navDelivery.classList.add("hidden");
    if (["admin", "delivery"].includes(state.activeView)) switchView("menu");
  }
}

function switchView(view) {
  state.activeView = view;
  document.querySelectorAll(".nav-tab").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  document.querySelectorAll(".view").forEach((s) => s.classList.toggle("active", s.id === `view-${view}`));

  if (view === "menu") {
    loadProducts();
  } else if (view === "orders") {
    if (!state.user) { openModal("authModal"); return; }
    loadMyOrders();
  } else if (view === "admin") {
    loadAdminTab(state.activeAdminTab);
  } else if (view === "delivery") {
    loadDeliveryOrders();
  }
}

function openModal(id) { document.getElementById(id).classList.remove("hidden"); }
function closeModal(id) { document.getElementById(id).classList.add("hidden"); }

// ---------------------------------------------------------------------------
// Storefront Data & Rendering
// ---------------------------------------------------------------------------

async function loadStoreStatus() {
  const st = await api("/api/store/status");
  state.store = st;
  document.getElementById("topStoreSubtitle").textContent = `${st.is_open ? "Open" : "Paused"} • ${st.avg_delivery_minutes} mins`;
  document.getElementById("heroEtaPill").textContent = `⚡ ${st.avg_delivery_minutes} min hostel delivery`;
  document.getElementById("heroTagline").textContent = st.tagline;
  document.getElementById("perkFreeDelivery").textContent = `🎁 Free delivery above ${rupees(st.free_delivery_above_paise)}`;
  document.getElementById("perkHours").textContent = `🕒 ${st.open_hours}`;

  const pill = document.getElementById("heroOpenPill");
  const banner = document.getElementById("pausedBanner");
  if (st.is_open) {
    pill.className = "status-pill open";
    pill.textContent = "● Open Now";
    banner.classList.add("hidden");
  } else {
    pill.className = "status-pill closed";
    pill.textContent = "● Paused";
    banner.classList.remove("hidden");
    document.getElementById("pausedBannerText").textContent =
      `Store is temporarily paused: ${st.paused_reason || "Back shortly!"}`;
  }

  const toggle = document.getElementById("storeOpenToggle");
  if (toggle) {
    toggle.checked = st.is_open;
    document.getElementById("storeOpenToggleLabel").textContent = st.is_open ? "Store Open" : "Paused";
  }

  // Enable/disable online UPI option based on whether owner configured real UPI ID
  const onlineCard = document.getElementById("onlinePayCard");
  const onlineRadio = document.getElementById("payModeOnline");
  const codCard = document.getElementById("codPayCard");
  const codRadio = document.getElementById("payModeCod");
  const hint = document.getElementById("onlinePayHint");
  const tag = document.getElementById("onlinePayTag");
  if (onlineCard && onlineRadio && codRadio) {
    if (st.online_payment_enabled) {
      onlineCard.classList.remove("disabled-card");
      onlineRadio.disabled = false;
      if (hint) hint.textContent = "Scan exact-amount QR & enter 12-digit UTR";
      if (tag) { tag.textContent = "0% FEE"; tag.style.background = ""; }
    } else {
      onlineCard.classList.add("disabled-card");
      onlineCard.classList.remove("selected");
      onlineRadio.disabled = true;
      codRadio.checked = true;
      codCard.classList.add("selected");
      if (hint) hint.textContent = "Not set up yet — owner can add UPI ID in Settings";
      if (tag) { tag.textContent = "SOON"; tag.style.background = "#64748b"; }
    }
  }
}

async function loadCategories() {
  state.categories = await api("/api/categories");
  renderCategories();
}

function renderCategories() {
  const strip = document.getElementById("categoryStrip");
  const allBtn = `<button class="cat-pill ${state.activeCategory === null ? "active" : ""}" data-cat="all">✨ All Snacks</button>`;
  strip.innerHTML =
    allBtn +
    state.categories
      .map(
        (c) =>
          `<button class="cat-pill ${state.activeCategory === c.id ? "active" : ""}" data-cat="${c.id}">${esc(c.icon)} ${esc(c.name)}</button>`
      )
      .join("");
  strip.querySelectorAll(".cat-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activeCategory = btn.dataset.cat === "all" ? null : Number(btn.dataset.cat);
      const selected = state.categories.find((c) => c.id === state.activeCategory);
      document.getElementById("menuSectionTitle").textContent = selected ? `${selected.icon} ${selected.name}` : "All Snacks";
      renderCategories();
      loadProducts();
    });
  });

  const sel = document.getElementById("productCategorySelect");
  if (sel) {
    sel.innerHTML = state.categories.map((c) => `<option value="${c.id}">${esc(c.icon)} ${esc(c.name)}</option>`).join("");
  }
}

async function loadProducts() {
  const params = new URLSearchParams();
  if (state.activeCategory) params.set("category_id", state.activeCategory);
  if (state.searchQuery) params.set("search", state.searchQuery);
  if (state.vegOnly) params.set("veg_only", "true");
  if (state.bestsellerOnly) params.set("bestseller_only", "true");
  const products = await api(`/api/products?${params.toString()}`);
  // Keep unfiltered cache for cart lookups when no filter applied
  if (!state.activeCategory && !state.searchQuery && !state.vegOnly && !state.bestsellerOnly) {
    state.products = products;
  } else {
    const map = new Map(state.products.map((p) => [p.id, p]));
    products.forEach((p) => map.set(p.id, p));
    state.products = Array.from(map.values());
  }
  renderProducts(products);
  updateCartUI();
}

function renderProducts(products) {
  const grid = document.getElementById("productGrid");
  document.getElementById("menuCountLabel").textContent = `${products.length} items`;
  if (!products.length) {
    grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;"><div class="big-emoji">🔍</div><h3>No snacks found</h3><p class="muted">Try clearing your search or filters.</p></div>`;
    return;
  }

  grid.innerHTML = products
    .map((p, idx) => {
      const qty = state.cart[p.id] || 0;
      const bg = `linear-gradient(135deg, ${p.accent_color}24, ${p.accent_color}52)`;
      const lowStock = p.stock_qty > 0 && p.stock_qty <= 5;
      return `
        <article class="product-card ${p.in_stock ? "" : "out"}" style="animation-delay:${Math.min(idx, 10) * 35}ms">
          <div class="product-visual" style="background:${bg}">
            <span class="emoji-hero">${esc(p.emoji)}</span>
            ${p.is_bestseller ? `<span class="product-tag bestseller">★ Bestseller</span>` : ""}
            ${p.discount_pct > 0 ? `<span class="product-offer">${p.discount_pct}% OFF</span>` : ""}
          </div>
          <div class="product-body">
            <div class="product-title-row">
              <h3>${esc(p.name)}</h3>
              <span class="veg-dot ${p.is_veg ? "" : "nonveg"}" title="${p.is_veg ? "Veg" : "Non-Veg"}"></span>
            </div>
            <p class="product-desc">${esc(p.description)}</p>
            <div class="product-meta">
              <span>⏱ ${p.prep_minutes} min</span>
              ${!p.in_stock ? `<span class="stock-low">Out of stock</span>` : lowStock ? `<span class="stock-low">Only ${p.stock_qty} left!</span>` : `<span>In stock</span>`}
            </div>
            <div class="product-foot">
              <div class="price-box">
                <strong>${rupees(p.price_paise)}</strong>
                ${p.mrp_paise > p.price_paise ? `<s>${rupees(p.mrp_paise)}</s>` : ""}
              </div>
              ${
                !p.in_stock
                  ? `<button class="btn-add" disabled>SOLD OUT</button>`
                  : qty > 0
                  ? `<div class="qty-stepper" data-pid="${p.id}">
                      <button class="qty-dec" data-pid="${p.id}" type="button">−</button>
                      <span>${qty}</span>
                      <button class="qty-inc" data-pid="${p.id}" type="button">+</button>
                    </div>`
                  : `<button class="btn-add" data-add="${p.id}" type="button">ADD +</button>`
              }
            </div>
          </div>
        </article>`;
    })
    .join("");

  grid.querySelectorAll("[data-add]").forEach((b) => b.addEventListener("click", () => changeCart(Number(b.dataset.add), 1)));
  grid.querySelectorAll(".qty-inc").forEach((b) => b.addEventListener("click", () => changeCart(Number(b.dataset.pid), 1)));
  grid.querySelectorAll(".qty-dec").forEach((b) => b.addEventListener("click", () => changeCart(Number(b.dataset.pid), -1)));
}

function changeCart(pid, delta) {
  const prod = state.products.find((p) => p.id === pid);
  if (!prod) return;
  const next = (state.cart[pid] || 0) + delta;
  if (next > prod.stock_qty) {
    showToast(`Only ${prod.stock_qty} left in stock for ${prod.name}`, "error");
    return;
  }
  if (next <= 0) delete state.cart[pid];
  else state.cart[pid] = next;
  saveCart();
  // Re-render current product buttons cleanly
  loadProducts();
}

function updateCartUI() {
  const items = getCartItemsDetailed();
  const count = items.reduce((s, x) => s + x.qty, 0);
  const subtotal = items.reduce((s, x) => s + x.lineTotal, 0);
  const st = state.store || { delivery_fee_paise: 1500, free_delivery_above_paise: 14900, min_order_paise: 4000 };
  const fee = subtotal === 0 ? 0 : subtotal >= st.free_delivery_above_paise ? 0 : st.delivery_fee_paise;
  const total = subtotal + fee;

  document.getElementById("headerCartCount").textContent = count;
  document.getElementById("headerCartTotal").textContent = rupees(total);

  const bar = document.getElementById("floatingCartBar");
  if (count > 0 && state.activeView === "menu") {
    bar.classList.remove("hidden");
    document.getElementById("floatingCartItems").textContent = `${count} item${count > 1 ? "s" : ""} added`;
    document.getElementById("floatingCartTotal").textContent = `${rupees(total)} ${fee === 0 ? "(Free delivery!)" : ""}`;
  } else {
    bar.classList.add("hidden");
  }

  const prog = document.getElementById("freeDeliveryProgress");
  if (subtotal >= st.free_delivery_above_paise) {
    prog.textContent = "🎉 Yay! You unlocked FREE Hostel Delivery!";
  } else {
    prog.textContent = `Add ${rupees(st.free_delivery_above_paise - subtotal)} more for FREE delivery`;
  }

  const list = document.getElementById("cartItemsList");
  const checkoutArea = document.getElementById("cartCheckoutArea");
  if (!items.length) {
    list.innerHTML = `<div class="empty-state"><div class="big-emoji">🛒</div><h3>Your cart is empty</h3><p class="muted">Add popcorn, samosas, Maggi or pizza to get started!</p></div>`;
    checkoutArea.classList.add("hidden");
    return;
  }
  checkoutArea.classList.remove("hidden");
  list.innerHTML = items
    .map(
      ({ product, qty, lineTotal }) => `
      <div class="cart-row">
        <div>
          <div class="cart-row-title">${esc(product.emoji)} ${esc(product.name)}</div>
          <div class="cart-row-price">${rupees(product.price_paise)} each • Line: ${rupees(lineTotal)}</div>
        </div>
        <div class="cart-row-actions">
          <div class="qty-stepper">
            <button class="c-dec" data-pid="${product.id}" type="button">−</button>
            <span>${qty}</span>
            <button class="c-inc" data-pid="${product.id}" type="button">+</button>
          </div>
          <button class="btn-icon-danger c-rem" data-pid="${product.id}" type="button" title="Remove item">🗑️</button>
        </div>
      </div>`
    )
    .join("");
  list.querySelectorAll(".c-inc").forEach((b) => b.addEventListener("click", () => changeCart(Number(b.dataset.pid), 1)));
  list.querySelectorAll(".c-dec").forEach((b) => b.addEventListener("click", () => changeCart(Number(b.dataset.pid), -1)));
  list.querySelectorAll(".c-rem").forEach((b) =>
    b.addEventListener("click", () => {
      delete state.cart[Number(b.dataset.pid)];
      saveCart();
      loadProducts();
      showToast("Item removed from cart");
    })
  );

  document.getElementById("cartBillSummary").innerHTML = `
    <div class="bill-line"><span>Item Subtotal</span><span>${rupees(subtotal)}</span></div>
    <div class="bill-line"><span>Hostel Delivery Fee</span><span>${fee === 0 ? '<strong style="color:var(--green)">FREE</strong>' : rupees(fee)}</span></div>
    <div class="bill-line total"><span>To Pay</span><span>${rupees(total)}</span></div>`;

  const mode = document.querySelector('input[name="payMode"]:checked')?.value || "cod";
  document.getElementById("placeOrderBtn").textContent =
    mode === "online" ? `Show UPI QR (${rupees(total)}) →` : `Place COD Order (${rupees(total)}) →`;
}

function toggleCart(open) {
  document.getElementById("cartBackdrop").classList.toggle("hidden", !open);
  document.getElementById("cartDrawer").classList.toggle("hidden", !open);
}

// ---------------------------------------------------------------------------
// Place Order & Payment Verification
// ---------------------------------------------------------------------------

async function handlePlaceOrder() {
  if (!state.user) {
    toggleCart(false);
    openModal("authModal");
    showToast("Please login to place your order", "info");
    return;
  }
  const items = getCartItemsDetailed().map((x) => ({ product_id: x.product.id, quantity: x.qty }));
  if (!items.length) return;
  const hostel_block = document.getElementById("checkoutBlock").value.trim();
  const room_number = document.getElementById("checkoutRoom").value.trim();
  const customer_phone = document.getElementById("checkoutPhone").value.trim();
  const customer_note = document.getElementById("checkoutNote").value.trim();
  const payment_mode = document.querySelector('input[name="payMode"]:checked').value;

  if (!hostel_block || !room_number) {
    showToast("Please enter Hostel Block and Room Number", "error");
    return;
  }

  const btn = document.getElementById("placeOrderBtn");
  btn.disabled = true;
  try {
    const idempotency_key = `ord_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const res = await api("/api/orders", {
      method: "POST",
      body: { items, hostel_block, room_number, customer_phone, customer_note, payment_mode, idempotency_key },
    });

    if (payment_mode === "online" && res.payment_session) {
      openUpiPaymentModal(res.payment_session, true);
      toggleCart(false);
    } else {
      state.cart = {};
      saveCart();
      toggleCart(false);
      launchConfetti();
      showToast(`Order ${res.order.order_code} placed! OTP: ${res.order.delivery_otp}`, "success");
      switchView("orders");
    }
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

function openUpiPaymentModal(session, fromCheckout = false) {
  state.pendingPaymentSession = session;
  state.paymentFromCheckout = fromCheckout;
  document.getElementById("payOrderCodeLabel").textContent = `Order ${session.order_code}`;
  document.getElementById("payAmountLabel").textContent = rupees(session.amount_paise);
  document.getElementById("upiQrImage").src = `${session.qr_url}?t=${Date.now()}`;
  document.getElementById("upiIdLabel").textContent = `${session.upi_payee_name} • ${session.upi_id}`;
  document.getElementById("openUpiAppBtn").href = session.upi_link || "#";
  document.getElementById("utrInput").value = "";
  openModal("paymentModal");
}

async function handleSubmitUtr(e) {
  e.preventDefault();
  const s = state.pendingPaymentSession;
  if (!s) return;
  const utr_number = document.getElementById("utrInput").value.trim();
  if (utr_number.length < 8) {
    showToast("Please enter a valid 12-digit UPI UTR / Reference number.", "error");
    return;
  }
  const btn = document.getElementById("confirmPayBtn");
  btn.disabled = true;
  try {
    await api(`/api/orders/${s.order_code}/pay/submit-utr`, {
      method: "POST",
      body: { utr_number },
    });
    state.pendingPaymentSession = null;
    if (state.paymentFromCheckout) {
      state.cart = {};
      saveCart();
    }
    state.paymentFromCheckout = false;
    closeModal("paymentModal");
    launchConfetti();
    showToast(`UTR submitted for ${s.order_code}! Owner will verify shortly.`, "success");
    switchView("orders");
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

async function handleFailPayment() {
  const s = state.pendingPaymentSession;
  if (!s) return;
  try {
    await api(`/api/orders/${s.order_code}/pay/fail`, {
      method: "POST",
      body: { reason: "Payment cancelled by customer" },
    });
    state.pendingPaymentSession = null;
    closeModal("paymentModal");
    showToast("Payment cancelled & stock restored safely.", "info");
    loadProducts();
  } catch (err) {
    showToast(err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Customer My Orders
// ---------------------------------------------------------------------------

function buildStepper(status) {
  if (["rejected", "cancelled"].includes(status)) return "";
  const steps = [
    ["new", "Placed"],
    ["accepted", "Accepted"],
    ["preparing", "Preparing"],
    ["out_for_delivery", "On Way"],
    ["delivered", "Delivered"],
  ];
  const idx = steps.findIndex(([k]) => k === status);
  return `<div class="progress-steps">
    ${steps
      .map(([_, label], i) => {
        const cls = i < idx ? "done" : i === idx ? "current" : "";
        return `<div class="p-step ${cls}"><div class="p-dot">${i <= idx ? "✓" : i + 1}</div><span>${label}</span></div>`;
      })
      .join("")}
  </div>`;
}

async function loadMyOrders(silent = false) {
  try {
    const orders = await api("/api/orders/mine");
    const container = document.getElementById("ordersList");
    if (!orders.length) {
      container.innerHTML = `<div class="empty-state"><div class="big-emoji">📦</div><h3>No orders yet</h3><p class="muted">Order your favorite hostel snacks from the Menu!</p><button class="btn-primary" onclick="switchView('menu')">Browse Snacks</button></div>`;
      return;
    }
    container.innerHTML = orders
      .map(
        (o) => `
      <div class="order-card">
        <div class="order-top">
          <div>
            <div class="order-code">${esc(o.order_code)} • ${rupees(o.total_paise)}</div>
            <div class="muted">${fmtTime(o.created_at)} • ${esc(o.hostel_block)}, Room ${esc(o.room_number)}</div>
          </div>
          <div class="order-badges">
            <span class="badge ${o.status}">${esc(o.status.replace(/_/g, " "))}</span>
            <span class="badge ${getPaymentBadge(o).cls}">${esc(getPaymentBadge(o).text)}</span>
          </div>
        </div>
        ${buildStepper(o.status)}
        <div class="order-items-mini">
          ${o.items.map((it) => `<div class="order-item-line"><span>${esc(it.emoji)} ${esc(it.name)} × ${it.quantity}</span><strong>${rupees(it.line_total_paise)}</strong></div>`).join("")}
        </div>
        <div class="order-meta-grid">
          ${o.payment?.gateway_payment_id ? `<span>🧾 UTR: <strong>${esc(o.payment.gateway_payment_id)}</strong></span>` : ""}
          ${o.delivery_partner ? `<span>🛵 Rider: <strong>${esc(o.delivery_partner.name)}</strong> (${esc(o.delivery_partner.phone)})</span>` : ""}
          ${o.customer_note ? `<span>📝 Note: <strong>${esc(o.customer_note)}</strong></span>` : ""}
          ${o.reject_reason ? `<span style="color:var(--red)">Reason: <strong>${esc(o.reject_reason)}</strong></span>` : ""}
        </div>
        ${o.payment_status === "verification_pending" ? `<div class="utr-alert-strip"><span>⏳ Waiting for owner to verify your UPI payment (UTR: ${esc(o.payment?.gateway_payment_id || "")})</span></div>` : ""}
        <div class="order-actions">
          ${o.status === "awaiting_payment" && o.payment_mode === "online" && state.store?.upi_id ? `<button class="btn-primary" data-paynow="${o.order_code}" data-amt="${o.total_paise}">📱 Scan QR & Enter UTR</button>` : ""}
          ${!["delivered", "rejected", "cancelled"].includes(o.status) ? `<div class="otp-box"><span>Share OTP at Door:</span><strong>${esc(o.delivery_otp)}</strong></div>` : ""}
          ${["new", "awaiting_payment"].includes(o.status) ? `<button class="btn-outline" data-cancel="${o.order_code}">Cancel Order</button>` : ""}
          <button class="btn-outline" data-reorder='${esc(JSON.stringify(o.items.map((i) => ({ id: i.product_id, qty: i.quantity }))))}'>↻ Reorder</button>
        </div>
      </div>`
      )
      .join("");

    container.querySelectorAll("[data-paynow]").forEach((b) =>
      b.addEventListener("click", () => {
        const code = b.dataset.paynow;
        const amt = Number(b.dataset.amt);
        const upiId = state.store.upi_id;
        const payee = state.store.upi_payee_name || state.store.store_name || "HostelBite";
        const upiLink = `upi://pay?pa=${encodeURIComponent(upiId)}&pn=${encodeURIComponent(payee)}&am=${(amt / 100).toFixed(2)}&cu=INR&tn=${encodeURIComponent("HostelBite " + code)}`;
        openUpiPaymentModal({ order_code: code, amount_paise: amt, upi_id: upiId, upi_payee_name: payee, upi_link: upiLink, qr_url: `/api/orders/${code}/upi-qr` }, false);
      })
    );

    container.querySelectorAll("[data-cancel]").forEach((b) =>
      b.addEventListener("click", async () => {
        try {
          await api(`/api/orders/${b.dataset.cancel}/cancel`, { method: "POST" });
          showToast("Order cancelled & stock restored.", "success");
          loadMyOrders();
        } catch (err) { showToast(err.message, "error"); }
      })
    );
    container.querySelectorAll("[data-reorder]").forEach((b) =>
      b.addEventListener("click", () => {
        const items = JSON.parse(b.dataset.reorder);
        let added = 0;
        let skipped = 0;
        items.forEach((it) => {
          const prod = state.products.find((p) => p.id === it.id && p.in_stock);
          if (prod) {
            state.cart[it.id] = Math.min(prod.stock_qty, (state.cart[it.id] || 0) + it.qty);
            added += 1;
          } else {
            skipped += 1;
          }
        });
        saveCart();
        if (skipped > 0) showToast(`${skipped} unavailable item(s) skipped from reorder.`, "info");
        if (added > 0) toggleCart(true);
        else showToast("Those snacks are currently out of stock.", "error");
      })
    );
  } catch (err) {
    if (!silent) showToast(err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Admin Panel
// ---------------------------------------------------------------------------

async function checkAdminNewOrdersBadge() {
  try {
    const dash = await api("/api/admin/dashboard");
    const newCount = dash.counts.new;
    const badge = document.getElementById("adminNewBadge");
    badge.textContent = newCount;
    badge.classList.toggle("hidden", newCount === 0);
    document.getElementById("chipNewCount").textContent = newCount;
    if (state.lastNewOrderCount !== null && newCount > state.lastNewOrderCount) {
      playNewOrderChime();
      showToast(`🔔 New order arrived! (${newCount} pending acceptance)`, "success");
    }
    state.lastNewOrderCount = newCount;
  } catch {}
}

function loadAdminTab(tab) {
  state.activeAdminTab = tab;
  document.querySelectorAll(".subtab").forEach((b) => b.classList.toggle("active", b.dataset.admintab === tab));
  document.querySelectorAll(".admintab").forEach((s) => s.classList.toggle("active", s.id === `admintab-${tab}`));

  if (tab === "orders") { loadAdminRiders(true); loadAdminOrders(); loadAdminDashboard(true); }
  else if (tab === "overview") loadAdminDashboard(false);
  else if (tab === "menu") loadAdminProducts();
  else if (tab === "customers") loadAdminCustomers();
  else if (tab === "riders") loadAdminRiders(false);
  else if (tab === "settings") { fillStoreSettingsForm(); fillAdminAccountForm(); }
}

async function loadAdminDashboard(kpisOnly = false) {
  const dash = await api("/api/admin/dashboard");
  const c = dash.counts;
  const kpiHtml = `
    <div class="kpi-card green"><small>Verified Revenue</small><strong>${rupees(dash.revenue_paise)}</strong></div>
    <div class="kpi-card orange"><small>New (Needs Accept)</small><strong>${c.new}</strong></div>
    <div class="kpi-card" style="border-color:rgba(217,119,6,0.4)"><small>UPI Verify Pending</small><strong style="color:var(--amber)">${c.verify_pending || 0}</strong></div>
    <div class="kpi-card blue"><small>Preparing / On Way</small><strong>${c.accepted + c.preparing + c.out_for_delivery}</strong></div>
    <div class="kpi-card"><small>Delivered Orders</small><strong>${c.delivered}</strong></div>
    <div class="kpi-card"><small>COD Pending</small><strong>${rupees(dash.cod_pending_paise)}</strong></div>`;
  document.getElementById("adminQuickKpis").innerHTML = kpiHtml;
  document.getElementById("chipNewCount").textContent = c.new;

  if (kpisOnly) return;
  document.getElementById("analyticsKpiRow").innerHTML = kpiHtml;
  const maxQty = Math.max(1, ...dash.top_items.map((x) => x.qty));
  document.getElementById("topItemsChart").innerHTML = dash.top_items.length
    ? dash.top_items
        .map(
          (item) => `
      <div class="bar-row">
        <div class="bar-label"><span>${esc(item.emoji)} ${esc(item.name)}</span><span>${item.qty} sold • ${rupees(item.revenue_paise)}</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:${Math.round((item.qty / maxQty) * 100)}%"></div></div>
      </div>`
        )
        .join("")
    : `<p class="muted">No sales yet.</p>`;

  document.getElementById("lowStockList").innerHTML = dash.low_stock.length
    ? dash.low_stock
        .map((p) => `<div class="list-row"><span>${esc(p.emoji)} ${esc(p.name)}</span><strong class="stock-low">${p.stock_qty} left</strong></div>`)
        .join("")
    : `<p class="muted">✅ All snacks are well stocked!</p>`;
}

async function loadAdminOrders(silent = false) {
  try {
    // Don't interrupt the owner while selecting a delivery partner in a dropdown
    if (silent) {
      const listEl = document.getElementById("adminOrdersList");
      const activeEl = document.activeElement;
      const hasOpenSelection = Array.from(listEl?.querySelectorAll("select.inline-select") || []).some(
        (sel) => sel === activeEl || sel.value !== ""
      );
      if (hasOpenSelection) return;
    }
    const params = new URLSearchParams();
    if (state.adminStatusFilter !== "all") params.set("status", state.adminStatusFilter);
    if (state.adminSearch) params.set("search", state.adminSearch);
    const orders = await api(`/api/admin/orders?${params.toString()}`);
    const list = document.getElementById("adminOrdersList");
    if (!orders.length) {
      list.innerHTML = `<div class="empty-state"><div class="big-emoji">📭</div><h3>No orders in this filter</h3></div>`;
      return;
    }

    const riderOptions = state.riders
      .filter((r) => r.is_active !== false)
      .map((r) => `<option value="${r.id}">${esc(r.name)} (${esc(r.phone)})</option>`)
      .join("");

    list.innerHTML = orders
      .map(
        (o) => `
      <div class="order-card ${o.status === "new" ? "new-alert" : ""}">
        <div class="order-top">
          <div>
            <div class="order-code">${esc(o.order_code)} • ${rupees(o.total_paise)}</div>
            <div class="muted"><strong>${esc(o.customer_name)}</strong> (${esc(o.customer_phone)}) • ${esc(o.hostel_block)}, Room ${esc(o.room_number)} • ${fmtTime(o.created_at)}</div>
          </div>
          <div class="order-badges">
            <span class="badge ${o.status}">${esc(o.status.replace(/_/g, " "))}</span>
            <span class="badge ${getPaymentBadge(o).cls}">${esc(getPaymentBadge(o).text)}</span>
            <span class="badge cod">OTP: ${esc(o.delivery_otp)}</span>
          </div>
        </div>
        <div class="order-items-mini">
          ${o.items.map((it) => `<div class="order-item-line"><span>${esc(it.emoji)} ${esc(it.name)} × ${it.quantity}</span><strong>${rupees(it.line_total_paise)}</strong></div>`).join("")}
        </div>
        ${o.payment_status === "verification_pending" ? `
          <div class="utr-alert-strip">
            <span>⚠️ Verify UPI in PhonePe/GPay • UTR: <strong style="letter-spacing:0.06em">${esc(o.payment?.gateway_payment_id || "—")}</strong> • Amt: <strong>${rupees(o.total_paise)}</strong></span>
            <div style="display:flex;gap:6px;">
              <button class="btn-success" data-act="verify_payment" data-code="${o.order_code}" style="padding:6px 12px;font-size:0.78rem;">✓ Payment Received</button>
              <button class="btn-danger" data-act="reject_payment" data-code="${o.order_code}" style="padding:6px 12px;font-size:0.78rem;">✕ Not Received</button>
            </div>
          </div>` : ""}
        <div class="order-meta-grid">
          ${o.delivery_partner ? `<span>🛵 Assigned: <strong>${esc(o.delivery_partner.name)}</strong></span>` : `<span>🛵 Assigned: <strong>Unassigned</strong></span>`}
          ${o.customer_note ? `<span>📝 Note: <strong>${esc(o.customer_note)}</strong></span>` : ""}
          ${o.reject_reason ? `<span style="color:var(--red)">Reason: <strong>${esc(o.reject_reason)}</strong></span>` : ""}
        </div>
        <div class="order-actions">
          ${o.status === "new" ? `<button class="btn-success" data-act="accept" data-code="${o.order_code}">✓ Accept Order</button>` : ""}
          ${["new", "accepted"].includes(o.status) ? `<button class="btn-primary" data-act="preparing" data-code="${o.order_code}">🍳 Start Preparing</button>` : ""}
          ${["accepted", "preparing", "out_for_delivery"].includes(o.status)
            ? `<select class="inline-select" id="riderSel-${o.order_code}">
                <option value="">Assign Rider...</option>
                ${riderOptions}
              </select>
              <button class="btn-outline" data-assign="${o.order_code}">Assign</button>`
            : ""}
          ${["accepted", "preparing"].includes(o.status) ? `<button class="btn-outline" data-act="out_for_delivery" data-code="${o.order_code}">🛵 Out for Delivery</button>` : ""}
          ${["accepted", "preparing", "out_for_delivery"].includes(o.status) ? `<button class="btn-success" data-act="deliver" data-code="${o.order_code}">✓ Mark Delivered</button>` : ""}
          ${["new", "accepted", "preparing"].includes(o.status) ? `<button class="btn-danger" data-reject="${o.order_code}">✕ Reject</button>` : ""}
          <button class="btn-icon-danger" data-del-order="${o.order_code}" title="Delete this order permanently">🗑️</button>
        </div>
      </div>`
      )
      .join("");

    list.querySelectorAll("[data-act]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          await api(`/api/admin/orders/${btn.dataset.code}/action`, {
            method: "POST",
            body: { action: btn.dataset.act },
          });
          showToast(`Order ${btn.dataset.code} updated to ${btn.dataset.act.replace(/_/g, " ")}`, "success");
          loadAdminOrders();
          loadAdminDashboard(true);
          checkAdminNewOrdersBadge();
        } catch (err) { showToast(err.message, "error"); }
      })
    );
    list.querySelectorAll("[data-assign]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const code = btn.dataset.assign;
        const pid = document.getElementById(`riderSel-${code}`)?.value;
        if (!pid) { showToast("Select a delivery partner first", "error"); return; }
        try {
          await api(`/api/admin/orders/${code}/action`, {
            method: "POST",
            body: { action: "assign", delivery_partner_id: Number(pid) },
          });
          showToast(`Delivery partner assigned to ${code}`, "success");
          loadAdminOrders();
        } catch (err) { showToast(err.message, "error"); }
      })
    );
    list.querySelectorAll("[data-reject]").forEach((btn) =>
      btn.addEventListener("click", () => {
        state.rejectTargetCode = btn.dataset.reject;
        openModal("rejectModal");
      })
    );
    list.querySelectorAll("[data-del-order]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        const code = btn.dataset.delOrder;
        if (!confirm(`Permanently delete order ${code}? Active order stock will be restored automatically.`)) return;
        try {
          await api(`/api/admin/orders/${code}`, { method: "DELETE" });
          showToast(`Order ${code} deleted.`, "success");
          loadAdminOrders();
          loadAdminDashboard(true);
          checkAdminNewOrdersBadge();
        } catch (err) { showToast(err.message, "error"); }
      })
    );
  } catch (err) {
    if (!silent) showToast(err.message, "error");
  }
}

async function loadAdminProducts() {
  const prods = await api("/api/admin/products");
  const tbody = document.getElementById("adminProductsTbody");
  tbody.innerHTML = prods
    .map(
      (p) => `
    <tr>
      <td><strong>${esc(p.emoji)} ${esc(p.name)}</strong><br><small class="muted">${p.is_veg ? "Veg" : "Non-Veg"} • ${p.prep_minutes} min</small></td>
      <td>${esc(p.category_name)}</td>
      <td><strong>${rupees(p.price_paise)}</strong> <s class="muted">${rupees(p.mrp_paise)}</s></td>
      <td>
        <strong class="${p.stock_qty <= 5 ? "stock-low" : ""}">${p.stock_qty}</strong>
        <button class="btn-outline" data-restock="${p.id}" data-qty="${p.stock_qty}" style="padding:3px 7px;font-size:0.72rem;margin-left:4px;">+10</button>
      </td>
      <td><span class="badge ${p.is_available && p.stock_qty > 0 ? "paid" : "rejected"}">${p.is_available && p.stock_qty > 0 ? "Available" : "Hidden/Out"}</span></td>
      <td>
        <div class="table-actions">
          <button class="btn-outline" data-edit='${esc(JSON.stringify(p))}' style="padding:6px 10px;font-size:0.78rem;">Edit</button>
          <button class="btn-outline" data-toggle-avail="${p.id}" data-curr="${p.is_available}" style="padding:6px 10px;font-size:0.78rem;">${p.is_available ? "Pause" : "Show"}</button>
          <button class="btn-icon-danger" data-del-prod="${p.id}" data-name="${esc(p.name)}" title="Delete snack">🗑️</button>
        </div>
      </td>
    </tr>`
    )
    .join("");

  tbody.querySelectorAll("[data-restock]").forEach((b) =>
    b.addEventListener("click", async () => {
      const next = Number(b.dataset.qty) + 10;
      await api(`/api/admin/products/${b.dataset.restock}`, { method: "PUT", body: { stock_qty: next, is_available: true } });
      showToast(`Stock updated to ${next}!`, "success");
      loadAdminProducts();
      loadProducts();
    })
  );
  tbody.querySelectorAll("[data-edit]").forEach((b) =>
    b.addEventListener("click", () => {
      const p = JSON.parse(b.dataset.edit);
      const f = document.getElementById("productForm");
      document.getElementById("productModalTitle").textContent = "Edit Snack";
      f.id.value = p.id;
      f.name.value = p.name;
      f.category_id.value = p.category_id;
      f.description.value = p.description;
      f.emoji.value = p.emoji;
      f.stock_qty.value = p.stock_qty;
      f.price_rupees.value = Math.round(p.price_paise / 100);
      f.mrp_rupees.value = Math.round(p.mrp_paise / 100);
      f.is_veg.checked = p.is_veg;
      f.is_bestseller.checked = p.is_bestseller;
      f.is_available.checked = p.is_available;
      openModal("productModal");
    })
  );
  tbody.querySelectorAll("[data-toggle-avail]").forEach((b) =>
    b.addEventListener("click", async () => {
      const curr = b.dataset.curr === "true";
      await api(`/api/admin/products/${b.dataset.toggleAvail}`, { method: "PUT", body: { is_available: !curr } });
      showToast("Product availability updated", "success");
      loadAdminProducts();
      loadProducts();
    })
  );
  tbody.querySelectorAll("[data-del-prod]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirm(`Delete "${b.dataset.name}" from menu? Past orders remain safe.`)) return;
      try {
        await api(`/api/admin/products/${b.dataset.delProd}`, { method: "DELETE" });
        delete state.cart[Number(b.dataset.delProd)];
        saveCart();
        showToast("Snack deleted from menu.", "success");
        loadAdminProducts();
        loadProducts();
      } catch (err) { showToast(err.message, "error"); }
    })
  );
}

async function loadAdminCustomers() {
  const rows = await api("/api/admin/customers");
  const tbody = document.getElementById("adminCustomersTbody");
  tbody.innerHTML = rows
    .map(
      (c) => `
    <tr>
      <td><strong>${esc(c.name)}</strong></td>
      <td>${esc(c.phone)}</td>
      <td>${esc(c.hostel_block)} • Room ${esc(c.room_number)}</td>
      <td>${c.total_orders}</td>
      <td>${c.delivered_orders}</td>
      <td><strong>${rupees(c.lifetime_spend_paise)}</strong></td>
      <td>
        <span class="badge ${c.is_active ? "paid" : "rejected"}" style="margin-right:6px;">${c.is_active ? "Active" : "Blocked"}</span>
        <button class="btn-outline" data-cust-toggle="${c.id}" data-active="${c.is_active}" style="padding:5px 9px;font-size:0.76rem;">
          ${c.is_active ? "🚫 Block" : "✓ Unblock"}
        </button>
      </td>
    </tr>`
    )
    .join("");

  tbody.querySelectorAll("[data-cust-toggle]").forEach((b) =>
    b.addEventListener("click", async () => {
      const curr = b.dataset.active === "true";
      const label = curr ? "Block this customer from logging in or ordering?" : "Unblock this customer?";
      if (!confirm(label)) return;
      try {
        await api(`/api/admin/customers/${b.dataset.custToggle}/status`, {
          method: "PUT",
          body: { is_active: !curr },
        });
        showToast(curr ? "Customer blocked." : "Customer unblocked.", "success");
        loadAdminCustomers();
      } catch (err) { showToast(err.message, "error"); }
    })
  );
}

async function loadAdminRiders(cacheOnly = false) {
  state.riders = await api("/api/admin/delivery-partners");
  if (cacheOnly) return;
  const wrap = document.getElementById("adminRidersList");
  if (!state.riders.length) {
    wrap.innerHTML = `<div class="empty-state" style="grid-column:1/-1;"><div class="big-emoji">🛵</div><h3>No delivery partners yet</h3><p class="muted">Click "+ Add Partner" to add your team members with their own phone numbers.</p></div>`;
    return;
  }
  wrap.innerHTML = state.riders
    .map(
      (r) => `
    <div class="rider-card ${r.is_active ? "" : "inactive"}">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
        <strong>🛵 ${esc(r.name)}</strong>
        <span class="badge ${r.is_active ? "paid" : "rejected"}">${r.is_active ? "Active" : "Disabled"}</span>
      </div>
      <div class="muted" style="margin:4px 0 10px;">📞 ${esc(r.phone)}</div>
      <div style="display:flex;gap:14px;font-size:0.86rem;">
        <span>Active: <strong>${r.active_deliveries}</strong></span>
        <span>Delivered: <strong>${r.completed_deliveries}</strong></span>
      </div>
      <div class="rider-actions">
        <button class="btn-outline" data-edit-rider='${esc(JSON.stringify(r))}' style="padding:6px 10px;font-size:0.78rem;">Edit / Password</button>
        <button class="btn-outline" data-toggle-rider="${r.id}" data-active="${r.is_active}" style="padding:6px 10px;font-size:0.78rem;">${r.is_active ? "Disable" : "Enable"}</button>
        <button class="btn-icon-danger" data-del-rider="${r.id}" data-name="${esc(r.name)}" title="Delete partner">🗑️</button>
      </div>
    </div>`
    )
    .join("");

  wrap.querySelectorAll("[data-edit-rider]").forEach((b) =>
    b.addEventListener("click", () => {
      const r = JSON.parse(b.dataset.editRider);
      const f = document.getElementById("riderForm");
      document.getElementById("riderModalTitle").textContent = "Edit Delivery Partner";
      document.getElementById("riderPasswordLabel").childNodes[0].textContent = "New Password (optional)";
      f.id.value = r.id;
      f.name.value = r.name;
      f.phone.value = r.phone;
      f.password.value = "";
      f.password.required = false;
      f.is_active.checked = r.is_active !== false;
      openModal("riderModal");
    })
  );
  wrap.querySelectorAll("[data-toggle-rider]").forEach((b) =>
    b.addEventListener("click", async () => {
      const active = b.dataset.active === "true";
      try {
        await api(`/api/admin/delivery-partners/${b.dataset.toggleRider}`, { method: "PUT", body: { is_active: !active } });
        showToast(active ? "Partner disabled" : "Partner enabled", "success");
        loadAdminRiders(false);
      } catch (err) { showToast(err.message, "error"); }
    })
  );
  wrap.querySelectorAll("[data-del-rider]").forEach((b) =>
    b.addEventListener("click", async () => {
      if (!confirm(`Delete delivery partner "${b.dataset.name}"? Their past orders remain safe.`)) return;
      try {
        await api(`/api/admin/delivery-partners/${b.dataset.delRider}`, { method: "DELETE" });
        showToast("Delivery partner deleted.", "success");
        loadAdminRiders(false);
      } catch (err) { showToast(err.message, "error"); }
    })
  );
}

function fillAdminAccountForm() {
  const f = document.getElementById("adminAccountForm");
  if (!f || !state.user) return;
  f.name.value = state.user.name || "";
  f.phone.value = state.user.phone || "";
  f.email.value = state.user.email || "";
  f.new_password.value = "";
  f.current_password.value = "";
}

function fillStoreSettingsForm() {
  const st = state.store;
  if (!st) return;
  const f = document.getElementById("storeSettingsForm");
  f.store_name.value = st.store_name;
  f.open_hours.value = st.open_hours;
  f.support_phone.value = st.support_phone;
  f.avg_delivery_minutes.value = st.avg_delivery_minutes;
  f.delivery_fee_rupees.value = Math.round(st.delivery_fee_paise / 100);
  f.free_delivery_rupees.value = Math.round(st.free_delivery_above_paise / 100);
  f.min_order_rupees.value = Math.round(st.min_order_paise / 100);
  f.paused_reason.value = st.paused_reason || "";
  f.upi_id.value = st.upi_id || "";
  f.upi_payee_name.value = st.upi_payee_name || "";
  f.tagline.value = st.tagline;
}

// ---------------------------------------------------------------------------
// Delivery Partner View
// ---------------------------------------------------------------------------

async function loadDeliveryOrders(silent = false) {
  try {
    const orders = await api("/api/delivery/orders");
    const list = document.getElementById("deliveryOrdersList");
    if (!orders.length) {
      list.innerHTML = `<div class="empty-state"><div class="big-emoji">🛵</div><h3>No assigned deliveries right now</h3><p class="muted">When the owner assigns orders to you, they will appear here.</p></div>`;
      return;
    }
    list.innerHTML = orders
      .map(
        (o) => `
      <div class="order-card">
        <div class="order-top">
          <div>
            <div class="order-code">${esc(o.order_code)} • ${esc(o.hostel_block)}, Room ${esc(o.room_number)}</div>
            <div class="muted">${esc(o.customer_name)} • <a href="tel:${esc(o.customer_phone)}">📞 ${esc(o.customer_phone)}</a></div>
          </div>
          <div class="order-badges">
            <span class="badge ${o.status}">${esc(o.status.replace(/_/g, " "))}</span>
            <span class="badge ${getPaymentBadge(o, true).cls}">${esc(getPaymentBadge(o, true).text)}</span>
          </div>
        </div>
        <div class="order-items-mini">
          ${o.items.map((it) => `<div class="order-item-line"><span>${esc(it.emoji)} ${esc(it.name)} × ${it.quantity}</span></div>`).join("")}
        </div>
        ${o.customer_note ? `<div class="muted">📝 ${esc(o.customer_note)}</div>` : ""}
        <div class="order-actions">
          <a class="btn-outline" href="tel:${esc(o.customer_phone)}" style="text-decoration:none;">📞 Call Student</a>
          ${["accepted", "preparing"].includes(o.status) ? `<button class="btn-primary" data-pickup="${o.order_code}">Pick Up & Start</button>` : ""}
          ${["accepted", "preparing", "out_for_delivery"].includes(o.status) ? `<button class="btn-success" data-complete="${o.order_code}" data-cod="${o.payment_mode === "cod" && o.payment_status !== "paid" ? o.total_paise : 0}">Enter OTP & Deliver</button>` : ""}
        </div>
      </div>`
      )
      .join("");

    list.querySelectorAll("[data-pickup]").forEach((b) =>
      b.addEventListener("click", async () => {
        await api(`/api/delivery/orders/${b.dataset.pickup}/out-for-delivery`, { method: "POST" });
        showToast("Order picked up — out for delivery!", "success");
        loadDeliveryOrders();
      })
    );
    list.querySelectorAll("[data-complete]").forEach((b) =>
      b.addEventListener("click", () => {
        state.otpTargetCode = b.dataset.complete;
        const codPaise = Number(b.dataset.cod || 0);
        document.getElementById("otpModalSub").textContent = `Ask student for the 4-digit OTP for order ${state.otpTargetCode}.`;
        document.getElementById("otpCodWrap").classList.toggle("hidden", codPaise === 0);
        document.getElementById("otpCodAmount").textContent = rupees(codPaise);
        document.getElementById("otpCodCheckbox").checked = false;
        document.getElementById("otpForm").otp.value = "";
        openModal("otpModal");
      })
    );
  } catch (err) {
    if (!silent) showToast(err.message, "error");
  }
}

// ---------------------------------------------------------------------------
// Events
// ---------------------------------------------------------------------------

function bindEvents() {
  document.getElementById("themeToggleBtn").addEventListener("click", () => {
    applyTheme(!document.body.classList.contains("dark"));
  });
  document.getElementById("brandHomeBtn").addEventListener("click", () => switchView("menu"));
  document.querySelectorAll(".nav-tab").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));

  document.getElementById("cartOpenBtn").addEventListener("click", () => toggleCart(true));
  document.getElementById("floatingCartOpenBtn").addEventListener("click", () => toggleCart(true));
  document.getElementById("cartCloseBtn").addEventListener("click", () => toggleCart(false));
  document.getElementById("cartBackdrop").addEventListener("click", () => toggleCart(false));
  document.getElementById("clearCartBtn").addEventListener("click", () => {
    state.cart = {};
    saveCart();
    loadProducts();
    showToast("Cart cleared");
  });

  const copyAppBtn = document.getElementById("copyAppLinkBtn");
  if (copyAppBtn) {
    copyAppBtn.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(window.location.origin); showToast("App link copied!", "success"); }
      catch { showToast(window.location.origin, "info"); }
    });
  }

  document.getElementById("authBtn").addEventListener("click", () => openModal("authModal"));
  document.getElementById("logoutBtn").addEventListener("click", () => {
    state.token = null;
    state.user = null;
    localStorage.removeItem("hb_token");
    renderAuthUI();
    switchView("menu");
    showToast("Logged out successfully");
  });

  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => closeModal(b.dataset.close)));

  // Search & filters
  const searchInput = document.getElementById("searchInput");
  const clearBtn = document.getElementById("searchClearBtn");
  let searchTimer;
  searchInput.addEventListener("input", () => {
    state.searchQuery = searchInput.value.trim();
    clearBtn.classList.toggle("hidden", !state.searchQuery);
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadProducts, 220);
  });
  clearBtn.addEventListener("click", () => {
    searchInput.value = "";
    state.searchQuery = "";
    clearBtn.classList.add("hidden");
    loadProducts();
  });

  document.getElementById("vegToggle").addEventListener("click", (e) => {
    state.vegOnly = !state.vegOnly;
    e.currentTarget.classList.toggle("active", state.vegOnly);
    loadProducts();
  });
  document.getElementById("bestsellerToggle").addEventListener("click", (e) => {
    state.bestsellerOnly = !state.bestsellerOnly;
    e.currentTarget.classList.toggle("active", state.bestsellerOnly);
    loadProducts();
  });

  // Payment mode selection
  document.querySelectorAll(".radio-card").forEach((card) =>
    card.addEventListener("click", (e) => {
      if (card.classList.contains("disabled-card")) {
        e.preventDefault();
        showToast("Owner hasn't added a UPI ID yet — please use Cash on Delivery.", "info");
        return;
      }
      document.querySelectorAll(".radio-card").forEach((c) => c.classList.remove("selected"));
      card.classList.add("selected");
      card.querySelector("input").checked = true;
      updateCartUI();
    })
  );
  document.getElementById("placeOrderBtn").addEventListener("click", handlePlaceOrder);

  // UPI QR Payment modal buttons
  document.getElementById("utrSubmitForm").addEventListener("submit", handleSubmitUtr);
  document.getElementById("copyUpiBtn").addEventListener("click", async () => {
    const upi = state.pendingPaymentSession?.upi_id;
    if (!upi) return;
    try { await navigator.clipboard.writeText(upi); showToast(`Copied UPI ID: ${upi}`, "success"); }
    catch { showToast(upi, "info"); }
  });
  document.getElementById("failPayBtn").addEventListener("click", handleFailPayment);

  // Auth tabs & forms
  document.querySelectorAll(".auth-tab").forEach((tab) =>
    tab.addEventListener("click", () => {
      document.querySelectorAll(".auth-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      const isLogin = tab.dataset.authtab === "login";
      document.getElementById("loginForm").classList.toggle("hidden", !isLogin);
      document.getElementById("registerForm").classList.toggle("hidden", isLogin);
    })
  );

  document.getElementById("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      const data = await api("/api/auth/login", { method: "POST", body: { phone: f.phone.value, password: f.password.value } });
      state.token = data.access_token;
      state.user = data.user;
      localStorage.setItem("hb_token", state.token);
      renderAuthUI();
      closeModal("authModal");
      showToast(`Welcome back, ${data.user.name}!`, "success");
      if (data.user.role === "admin") switchView("admin");
      else if (data.user.role === "delivery") switchView("delivery");
    } catch (err) { showToast(err.message, "error"); }
  });

  document.getElementById("registerForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      const data = await api("/api/auth/register", {
        method: "POST",
        body: {
          name: f.name.value,
          phone: f.phone.value,
          hostel_block: f.hostel_block.value,
          room_number: f.room_number.value,
          password: f.password.value,
        },
      });
      state.token = data.access_token;
      state.user = data.user;
      localStorage.setItem("hb_token", state.token);
      renderAuthUI();
      closeModal("authModal");
      showToast(`Account created! Welcome, ${data.user.name}`, "success");
    } catch (err) { showToast(err.message, "error"); }
  });

  // Refresh buttons
  document.getElementById("refreshOrdersBtn").addEventListener("click", () => loadMyOrders());
  document.getElementById("refreshDeliveryBtn").addEventListener("click", () => loadDeliveryOrders());
  document.getElementById("adminRefreshBtn").addEventListener("click", () => loadAdminTab(state.activeAdminTab));
  document.getElementById("testChimeBtn").addEventListener("click", () => { playNewOrderChime(); showToast("🔔 New order alert sound active!"); });
  document.getElementById("clearDemoBtn").addEventListener("click", async () => {
    if (!confirm("Delete all existing orders and sample demo accounts (Sai, Ananya, Ravi, Arjun)? Your Owner Admin account, Categories & Menu will stay safe!")) return;
    try {
      const res = await api("/api/admin/orders/clear-demo", { method: "POST" });
      showToast(`Fresh start ready! Removed ${res.deleted_orders} orders & ${res.deleted_demo_users} demo accounts.`, "success");
      loadAdminTab("orders");
      checkAdminNewOrdersBadge();
    } catch (err) { showToast(err.message, "error"); }
  });

  // Store Open Toggle
  document.getElementById("storeOpenToggle").addEventListener("change", async (e) => {
    const is_open = e.target.checked;
    try {
      await api("/api/admin/store/settings", {
        method: "PUT",
        body: { is_open, paused_reason: is_open ? "" : "Temporarily paused by owner" },
      });
      await loadStoreStatus();
      showToast(is_open ? "Store is now OPEN for orders!" : "Store PAUSED", "success");
    } catch (err) { showToast(err.message, "error"); }
  });

  // Admin subtabs & filters
  document.querySelectorAll(".subtab").forEach((b) => b.addEventListener("click", () => loadAdminTab(b.dataset.admintab)));
  document.querySelectorAll(".filter-pill").forEach((p) =>
    p.addEventListener("click", () => {
      document.querySelectorAll(".filter-pill").forEach((x) => x.classList.remove("active"));
      p.classList.add("active");
      state.adminStatusFilter = p.dataset.status;
      loadAdminOrders();
    })
  );
  let adminSearchTimer;
  document.getElementById("adminOrderSearch").addEventListener("input", (e) => {
    state.adminSearch = e.target.value.trim();
    clearTimeout(adminSearchTimer);
    adminSearchTimer = setTimeout(loadAdminOrders, 220);
  });

  // Product modal
  document.getElementById("openAddProductBtn").addEventListener("click", () => {
    const f = document.getElementById("productForm");
    f.reset();
    f.id.value = "";
    document.getElementById("productModalTitle").textContent = "Add New Snack";
    openModal("productModal");
  });
  document.getElementById("productForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    const body = {
      name: f.name.value,
      category_id: Number(f.category_id.value),
      description: f.description.value,
      emoji: f.emoji.value || "🍿",
      stock_qty: Number(f.stock_qty.value),
      price_paise: Math.round(Number(f.price_rupees.value) * 100),
      mrp_paise: Math.round(Number(f.mrp_rupees.value) * 100),
      is_veg: f.is_veg.checked,
      is_bestseller: f.is_bestseller.checked,
      is_available: f.is_available.checked,
    };
    try {
      if (f.id.value) {
        await api(`/api/admin/products/${f.id.value}`, { method: "PUT", body });
        showToast("Snack updated!", "success");
      } else {
        await api("/api/admin/products", { method: "POST", body });
        showToast("New snack added!", "success");
      }
      closeModal("productModal");
      loadAdminProducts();
      loadProducts();
    } catch (err) { showToast(err.message, "error"); }
  });

  // Category modal
  document.getElementById("openAddCategoryBtn").addEventListener("click", () => {
    document.getElementById("categoryForm").reset();
    openModal("categoryModal");
  });
  document.getElementById("categoryForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await api("/api/admin/categories", {
        method: "POST",
        body: { name: f.name.value, icon: f.icon.value || "🍿", sort_order: Number(f.sort_order.value || 0) },
      });
      closeModal("categoryModal");
      showToast("Category added!", "success");
      await loadCategories();
      loadAdminProducts();
    } catch (err) { showToast(err.message, "error"); }
  });

  // Add / Edit rider
  document.getElementById("openAddRiderBtn").addEventListener("click", () => {
    const f = document.getElementById("riderForm");
    f.reset();
    f.id.value = "";
    f.password.required = true;
    f.is_active.checked = true;
    document.getElementById("riderModalTitle").textContent = "Add Delivery Partner";
    document.getElementById("riderPasswordLabel").childNodes[0].textContent = "Password";
    openModal("riderModal");
  });
  document.getElementById("riderForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      if (f.id.value) {
        const body = { name: f.name.value, phone: f.phone.value, is_active: f.is_active.checked };
        if (f.password.value.trim()) body.password = f.password.value.trim();
        await api(`/api/admin/delivery-partners/${f.id.value}`, { method: "PUT", body });
        showToast("Delivery partner updated!", "success");
      } else {
        await api("/api/admin/delivery-partners", {
          method: "POST",
          body: { name: f.name.value, phone: f.phone.value, password: f.password.value },
        });
        showToast("Delivery partner added!", "success");
      }
      closeModal("riderModal");
      f.reset();
      loadAdminRiders(false);
    } catch (err) { showToast(err.message, "error"); }
  });

  // Owner admin credentials form
  document.getElementById("adminAccountForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    const body = {
      current_password: f.current_password.value,
      name: f.name.value,
      phone: f.phone.value,
      email: f.email.value,
    };
    if (f.new_password.value.trim()) body.new_password = f.new_password.value.trim();
    try {
      const res = await api("/api/admin/account", { method: "PUT", body });
      state.token = res.access_token;
      state.user = res.user;
      localStorage.setItem("hb_token", state.token);
      renderAuthUI();
      fillAdminAccountForm();
      showToast("Owner account saved! Use your new phone/password on any device.", "success");
    } catch (err) { showToast(err.message, "error"); }
  });

  // Store settings form
  document.getElementById("storeSettingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    try {
      await api("/api/admin/store/settings", {
        method: "PUT",
        body: {
          store_name: f.store_name.value,
          open_hours: f.open_hours.value,
          support_phone: f.support_phone.value,
          avg_delivery_minutes: Number(f.avg_delivery_minutes.value),
          delivery_fee_paise: Math.round(Number(f.delivery_fee_rupees.value) * 100),
          free_delivery_above_paise: Math.round(Number(f.free_delivery_rupees.value) * 100),
          min_order_paise: Math.round(Number(f.min_order_rupees.value) * 100),
          paused_reason: f.paused_reason.value,
          upi_id: f.upi_id.value.trim(),
          upi_payee_name: f.upi_payee_name.value.trim(),
          tagline: f.tagline.value,
        },
      });
      await loadStoreStatus();
      showToast("Store settings saved!", "success");
    } catch (err) { showToast(err.message, "error"); }
  });

  // Reject form
  document.getElementById("rejectForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/admin/orders/${state.rejectTargetCode}/action`, {
        method: "POST",
        body: { action: "reject", reason: e.target.reason.value },
      });
      closeModal("rejectModal");
      showToast(`Order ${state.rejectTargetCode} rejected. Stock restored & refund marked.`, "info");
      loadAdminOrders();
      loadAdminDashboard(true);
      checkAdminNewOrdersBadge();
    } catch (err) { showToast(err.message, "error"); }
  });

  // OTP delivery completion
  document.getElementById("otpForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const cod_collected = document.getElementById("otpCodCheckbox").checked;
    try {
      await api(`/api/delivery/orders/${state.otpTargetCode}/deliver`, {
        method: "POST",
        body: { otp: e.target.otp.value.trim(), cod_collected },
      });
      closeModal("otpModal");
      showToast(`Order ${state.otpTargetCode} delivered & verified!`, "success");
      loadDeliveryOrders();
    } catch (err) { showToast(err.message, "error"); }
  });
}

let deferredInstallPrompt = null;
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  deferredInstallPrompt = e;
  const btn = document.getElementById("installAppBtn");
  if (btn) {
    btn.classList.remove("hidden");
    btn.onclick = async () => {
      if (!deferredInstallPrompt) return;
      deferredInstallPrompt.prompt();
      await deferredInstallPrompt.userChoice;
      deferredInstallPrompt = null;
      btn.classList.add("hidden");
    };
  }
});

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}

document.addEventListener("DOMContentLoaded", init);
