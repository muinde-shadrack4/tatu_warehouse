/* ============================================================
   DEPOT//OS  —  Tatu Warehouse Management System
   app.js  —  Frontend Logic (API-connected)

   Specific Objectives:
     i.   Automate sorting of new inventory (insertion sort by bin/category)
     ii.  Calculate storage service fees based on hourly duration
     iii. Automate payroll processing (PAYE 15%, NHIF 2%, NSSF 1%)
     iv.  Generate transaction receipts upon payment

   Data flow:   UI  →  Api.*()  →  server (Python OOP/DSA)  →  JSON  →  render
   ============================================================ */

'use strict';

/* ----------------------------------------------------------
   CONFIG
---------------------------------------------------------- */
var API  = '/api';  /* python server — all endpoints under /api/ */
var POLL = 10000;    /* dashboard auto-refresh ms */

/* ----------------------------------------------------------
   STATE
---------------------------------------------------------- */
var State = {
  inv:         [],
  orders:      [],
  employees:   [],
  suppliers:   [],
  receipts:    [],
  attLog:      [],
  activity:    [],
  bins:        {},
  ordFilter:   'all',
  currentPage: 'dashboard',
  storageFees: {}   /* itemId → { bin, zone, ratePerHour, startTime } */
};

var BINS = [
  'A-01','A-02','A-03','A-04','A-05','A-06',
  'B-01','B-02','B-03','B-04','B-05','B-06',
  'C-01','C-02','C-03','C-04','C-05','C-06',
  'D-01','D-02','D-03','D-04','D-05','D-06'
];

/* Objective ii — zone storage rate (KES per hour) */
var ZONE_RATES = { 'A': 50, 'B': 40, 'C': 30, 'D': 20 };

/* ----------------------------------------------------------
   PAGE META
---------------------------------------------------------- */
var PAGE_TITLES = {
  dashboard:'Dashboard', tracking:'Live Tracking', inventory:'Inventory',
  orders:'Orders', receipts:'Receipts', employees:'Employees',
  attendance:'Attendance', payroll:'Payroll', suppliers:'Suppliers', reports:'Reports'
};
var PAGE_BTN = {
  dashboard:'+ New Item', tracking:'+ Add Item', inventory:'+ New Item',
  orders:'+ New Order', receipts:'+ New Order', employees:'+ Employee',
  attendance:'+ Employee', payroll:'+ Employee', suppliers:'+ Supplier', reports:'Refresh'
};
var PAGE_MODAL = {
  dashboard:'m-inv', tracking:'m-inv', inventory:'m-inv',
  orders:'m-ord', receipts:'m-ord', employees:'m-emp',
  attendance:'m-emp', payroll:'m-emp', suppliers:'m-sup', reports:null
};

/* ============================================================
   API LAYER
   All HTTP calls go through this object only.
   ============================================================ */
var Api = {
  _req: function(method, path, body) {
    var opts = { method: method, headers: {'Content-Type':'application/json'} };
    if (body) opts.body = JSON.stringify(body);
    return fetch(API + path, opts)
      .then(function(r){ return r.json(); })
      .catch(function(e){ return {success:false, error:e.message}; });
  },
  get:    function(p)   { return this._req('GET',    p, null); },
  post:   function(p,b) { return this._req('POST',   p, b); },
  patch:  function(p,b) { return this._req('PATCH',  p, b); },
  del:    function(p)   { return this._req('DELETE', p, null); },

  getDashboard:    function()     { return this.get('/dashboard'); },
  getInventory:    function(q)    { return this.get('/inventory'+(q?'?q='+encodeURIComponent(q):'')); },
  addInventory:    function(d)    { return this.post('/inventory',d); },
  updateStock:     function(id,q) { return this.patch('/inventory/'+id+'/stock',{quantity:q}); },
  deleteInventory: function(id)   { return this.del('/inventory/'+id); },
  getBinMap:       function()     { return this.get('/tracking/bin-map'); },
  locateItem:      function(q)    { return this.get('/tracking/locate?q='+encodeURIComponent(q)); },
  getOrders:       function(t)    { return this.get('/orders'+(t?'?type='+t:'')); },
  addOrder:        function(d)    { return this.post('/orders',d); },
  updateStatus:    function(id,s,a){ return this.patch('/orders/'+id+'/status',{status:s,auto_receipt:a}); },
  issueReceipt:    function(id)   { return this.post('/orders/'+id+'/receipt',{}); },
  deleteOrder:     function(id)   { return this.del('/orders/'+id); },
  getReceipts:     function()     { return this.get('/receipts'); },
  getReceipt:      function(id)   { return this.get('/receipts/'+id); },
  getEmployees:    function()     { return this.get('/employees'); },
  addEmployee:     function(d)    { return this.post('/employees',d); },
  deleteEmployee:  function(id)   { return this.del('/employees/'+id); },
  clockIn:         function(id)   { return this.post('/employees/'+id+'/clock-in',{}); },
  clockOut:        function(id)   { return this.post('/employees/'+id+'/clock-out',{}); },
  getAttendance:   function()     { return this.get('/attendance'); },
  getPayroll:      function()     { return this.get('/payroll'); },
  processPayroll:  function()     { return this.post('/payroll/process',{}); },
  getSuppliers:    function(q)    { return this.get('/suppliers'+(q?'?q='+encodeURIComponent(q):'')); },
  addSupplier:     function(d)    { return this.post('/suppliers',d); },
  deleteSupplier:  function(id)   { return this.del('/suppliers/'+id); },
  getReport:       function()     { return this.get('/reports'); }
};

/* ============================================================
   OBJECTIVE i — AUTOMATED INVENTORY SORTING
   Client-side insertion sort mirrors server-side DSA.
   New inventory auto-sorted by bin zone then number.
   ============================================================ */
var Sort = {

  /* Insertion sort — O(n²) stable, best for small warehouse datasets */
  insertion: function(arr, keyFn, desc) {
    arr = arr.slice();
    for (var i = 1; i < arr.length; i++) {
      var cur = arr[i], j = i - 1;
      while (j >= 0 && (desc ? keyFn(arr[j]) < keyFn(cur) : keyFn(arr[j]) > keyFn(cur))) {
        arr[j+1] = arr[j]; j--;
      }
      arr[j+1] = cur;
    }
    return arr;
  },

  /* Primary sort: bin location A-01 → D-06 */
  byBin: function(items) {
    return this.insertion(items, function(i){ return (i.bin_location||i.bin||'Z-99'); });
  },

  /* Secondary sort: category + name */
  byCategory: function(items) {
    return this.insertion(items, function(i){ return (i.category||'')+'|'+(i.name||''); });
  },

  /* Orders: newest first */
  ordersByDate: function(orders) {
    return this.insertion(orders, function(o){ return o.created_at||''; }, true);
  },

  /* Employees: role then name */
  byRole: function(emps) {
    return this.insertion(emps, function(e){ return (e.role||'')+'|'+(e.name||''); });
  }
};

/* ============================================================
   OBJECTIVE ii — STORAGE SERVICE FEE CALCULATION (HOURLY)
   Billing model: fee increments once per completed hour (like a
   parking meter). A partial hour in progress shows as "pending".

   Zone rates (KES per completed hour):
     Zone A = KES 50/hr  |  Zone B = KES 40/hr
     Zone C = KES 30/hr  |  Zone D = KES 20/hr

   Live ticker: fee display refreshes every 60 s automatically.
   ============================================================ */
var StorageFee = {

  _ticker: null,   /* setInterval handle for live screen updates */

  startTracking: function(itemId, bin) {
    var zone = (bin || 'D').charAt(0).toUpperCase();
    State.storageFees[itemId] = {
      bin:         bin,
      zone:        zone,
      ratePerHour: ZONE_RATES[zone] || 20,
      startTime:   Date.now()
    };
  },

  stopTracking: function(itemId) {
    delete State.storageFees[itemId];
  },

  /* ----------------------------------------------------------
     HOURLY FEE — only completed hours are billed.
     completedHours = Math.floor(elapsed / 3600000)
     fee            = completedHours × ratePerHour
  ---------------------------------------------------------- */
  fromCreatedAt: function(bin, createdAt) {
    var zone     = (bin || 'D').charAt(0).toUpperCase();
    var rate     = ZONE_RATES[zone] || 20;
    var start    = createdAt ? new Date(createdAt).getTime() : Date.now();
    var elapsed  = Date.now() - start;                  /* ms elapsed      */
    var completed = Math.floor(elapsed / 3600000);      /* full hours only */
    return completed * rate;                            /* KES             */
  },

  /* Hours elapsed (decimal) — used for display "Xh Ym in current hour" */
  hoursElapsed: function(createdAt) {
    var start   = createdAt ? new Date(createdAt).getTime() : Date.now();
    var elapsed = (Date.now() - start) / 3600000;
    return elapsed;
  },

  /* Completed full hours billed */
  completedHours: function(createdAt) {
    var start   = createdAt ? new Date(createdAt).getTime() : Date.now();
    var elapsed = Date.now() - start;
    return Math.floor(elapsed / 3600000);
  },

  /* Minutes remaining until next hour rolls over */
  minutesToNextHour: function(createdAt) {
    var start   = createdAt ? new Date(createdAt).getTime() : Date.now();
    var elapsed = Date.now() - start;
    var msInCurrentHour = elapsed % 3600000;
    return Math.ceil((3600000 - msInCurrentHour) / 60000);
  },

  rateLabel: function(bin) {
    var zone = (bin || 'D').charAt(0).toUpperCase();
    return 'KES ' + (ZONE_RATES[zone] || 20) + '/hr';
  },

  fmt: function(fee) {
    return 'KES ' + fee.toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2
    });
  },

  /* Human-readable duration: "3h 25m" */
  duration: function(createdAt) {
    var start   = createdAt ? new Date(createdAt).getTime() : Date.now();
    var elapsed = Date.now() - start;
    var h = Math.floor(elapsed / 3600000);
    var m = Math.floor((elapsed % 3600000) / 60000);
    return h + 'h ' + m + 'm';
  },

  /* Full breakdown for all items — used in Reports */
  breakdown: function(items) {
    return items.map(function(item) {
      var bin       = item.bin_location || item.bin || '—';
      var zone      = (bin).charAt(0).toUpperCase();
      var rate      = ZONE_RATES[zone] || 20;
      var completed = StorageFee.completedHours(item.created_at);
      var fee       = completed * rate;
      var dur       = StorageFee.duration(item.created_at);
      var nextIn    = StorageFee.minutesToNextHour(item.created_at);
      return {
        sku:       item.sku,
        name:      item.name,
        bin:       bin,
        zone:      zone,
        rate:      rate,
        completed: completed,
        duration:  dur,
        next_in:   nextIn,
        fee:       fee
      };
    });
  },

  /* ----------------------------------------------------------
     LIVE TICKER
     Refreshes every 60 s so fee display stays current without
     needing a full page reload.
  ---------------------------------------------------------- */
  startTicker: function() {
    if (this._ticker) return;          /* already running */
    var self = this;
    this._ticker = setInterval(function() {
      self._tickFeeDisplays();
    }, 60000);                         /* every 60 seconds */
  },

  stopTicker: function() {
    if (this._ticker) { clearInterval(this._ticker); this._ticker = null; }
  },

  /* Update every visible fee value on screen without full re-render */
  _tickFeeDisplays: function() {
    /* Inventory page rows */
    document.querySelectorAll('[data-fee-item]').forEach(function(el) {
      var createdAt = el.getAttribute('data-created');
      var bin       = el.getAttribute('data-bin');
      if (!createdAt || !bin) return;
      var fee = StorageFee.fromCreatedAt(bin, createdAt);
      el.textContent = StorageFee.fmt(fee);
    });

    /* Tracking page fee display */
    var trackFee = document.getElementById('live-track-fee');
    if (trackFee) {
      var createdAt = trackFee.getAttribute('data-created');
      var bin       = trackFee.getAttribute('data-bin');
      if (createdAt && bin) {
        trackFee.textContent = StorageFee.fmt(StorageFee.fromCreatedAt(bin, createdAt));
      }
    }

    /* Reports fee table — just refresh if visible */
    if (State.currentPage === 'reports') {
      injectStorageFeeReport();
    }
  }
};

/* ============================================================
   OBJECTIVE iii — AUTOMATED PAYROLL PROCESSING
   Deductions: PAYE 15%  +  NHIF 2%  +  NSSF 1%
   ============================================================ */
var Payroll = {

  calc: function(emp) {
    var gross = Math.round((emp.total_hours||0) * (emp.hourly_rate||0) * 100) / 100;
    var paye  = Math.round(gross * 0.15 * 100) / 100;
    var nhif  = Math.round(gross * 0.02 * 100) / 100;
    var nssf  = Math.round(gross * 0.01 * 100) / 100;
    var ded   = Math.round((paye+nhif+nssf) * 100) / 100;
    return { gross:gross, paye:paye, nhif:nhif, nssf:nssf, deductions:ded,
             net: Math.round((gross-ded)*100)/100 };
  },

  summary: function(employees) {
    var g=0, d=0, n=0;
    employees.forEach(function(e){ var p=Payroll.calc(e); g+=p.gross; d+=p.deductions; n+=p.net; });
    return { gross:Math.round(g*100)/100, deductions:Math.round(d*100)/100,
             net:Math.round(n*100)/100, count:employees.length };
  },

  card: function(emp) {
    var p   = Payroll.calc(emp);
    var ini = (emp.name||'').split(' ').map(function(n){return n[0];}).join('').substring(0,2).toUpperCase();
    return '<div class="pay-card">' +
      '<div class="pay-card-head"><div>' +
        '<div class="pay-name">'  + emp.name + '</div>' +
        '<div class="pay-role">'  + (emp.role||'—') + ' &nbsp;·&nbsp; ' + (emp.shift||'—') + '</div>' +
      '</div><span class="badge b-purple">' + (emp.employee_code||emp.id) + '</span></div>' +
      row('Hours Worked', (emp.total_hours||0).toFixed(1)+'h @ KES '+(emp.hourly_rate||0).toLocaleString()+'/hr', '') +
      row('Gross Pay',    'KES '+p.gross.toLocaleString(),       'pay-row-val-gross') +
      row('PAYE (15%)',   '- KES '+p.paye.toLocaleString(),      'pay-row-val-paye') +
      row('NHIF (2%)',    '- KES '+p.nhif.toLocaleString(),      'pay-row-val-nhif') +
      row('NSSF (1%)',    '- KES '+p.nssf.toLocaleString(),      'pay-row-val-nssf') +
      '<div class="pay-total"><span>NET PAY</span><span>KES '+p.net.toLocaleString()+'</span></div>' +
    '</div>';
  }
};

function row(label, value, cls) {
  return '<div class="pay-row"><span>' + label + '</span><span class="pay-row-val ' + cls + '">' + value + '</span></div>';
}

/* ============================================================
   OBJECTIVE iv — TRANSACTION RECEIPT GENERATION
   VAT = 16% (Kenya standard)
   Auto-generates on order completion.
   ============================================================ */
var Receipt = {

  VAT: 0.16,

  render: function(r) {
    var tax = Math.round(Number(r.amount||0) * this.VAT * 100) / 100;
    var sub = Math.round((Number(r.amount||0) - tax) * 100) / 100;
    return '<div class="receipt-paper">' +
      '<div class="rec-head">' +
        '<div class="rec-logo">DEPOT//OS</div>' +
        '<div class="rec-co">TATU WAREHOUSE MANAGEMENT SYSTEM<br>Nairobi, Kenya &nbsp;|&nbsp; +254 700 000 000</div>' +
        '<div class="rec-date">' + (r.issued_at||r.created_at||'') + '</div>' +
      '</div>' +
      '<div class="rec-row"><span class="rec-row-label">Receipt No.</span><span class="rec-row-id">'   + (r.receipt_id||r.id||'—') + '</span></div>' +
      '<div class="rec-row"><span class="rec-row-label">Order Ref.</span><span>'                       + (r.order_id||'—')         + '</span></div>' +
      '<div class="rec-row"><span class="rec-row-label">Billed To</span><span class="rec-row-party">' + (r.party||'—')             + '</span></div>' +
      '<hr class="rec-divider">' +
      '<div class="rec-row"><span>' + (r.items_description||r.items||'—') + '</span><span>KES '+sub.toLocaleString()+'</span></div>' +
      '<hr class="rec-divider">' +
      '<div class="rec-row"><span class="rec-row-label">Subtotal</span><span>KES ' + sub.toLocaleString() + '</span></div>' +
      '<div class="rec-row"><span class="rec-row-label">VAT (16%)</span><span>KES ' + tax.toLocaleString() + '</span></div>' +
      '<div class="rec-total"><span>TOTAL PAID</span><span>KES ' + Number(r.amount||0).toLocaleString() + '</span></div>' +
      '<div class="rec-footer">PAYMENT RECEIVED &amp; CONFIRMED<br>THANK YOU FOR YOUR BUSINESS<br>GOODS ONCE SOLD NOT RETURNABLE</div>' +
    '</div>';
  },

  autoGenerate: function(orderId) {
    return Api.issueReceipt(orderId).then(function(res) {
      if (res.success) {
        toast('Receipt ' + (res.data.receipt_id||res.data.id) + ' generated', 'success');
        State.receipts.unshift(res.data);
        renderDashReceipts();
        updateDash();
      }
      return res;
    });
  }
};

/* ============================================================
   CLOCK
   ============================================================ */
function tickClock() {
  var d  = new Date();
  var ts = d.toLocaleTimeString('en-GB', {hour:'2-digit',minute:'2-digit',second:'2-digit'});
  var ds = d.toLocaleDateString('en-GB', {day:'2-digit',month:'short',year:'numeric'});
  el('sys-clock', ts + ' — ' + ds);
  el('tb-clock',  ts);
}
tickClock();
setInterval(tickClock, 1000);

/* ============================================================
   TOAST
   ============================================================ */
function toast(msg, type) {
  var t = document.getElementById('toast');
  if (!t) return;
  t.textContent = msg;
  var c = {success:'var(--green)',error:'var(--red)',warn:'var(--amber)',info:'var(--accent)'}[type] || 'var(--green)';
  t.style.borderColor = c;
  t.style.color       = c;
  t.style.display     = 'block';
  clearTimeout(t._tmr);
  t._tmr = setTimeout(function(){ t.style.display='none'; }, 3000);
}

/* ============================================================
   DASHBOARD
   ============================================================ */
function loadDashboard() {
  Api.getDashboard().then(function(res) {
    if (!res.success) return;
    var s = res.data.summary || {};
    el('d-skus',    s.total_skus       || 0);
    el('d-orders',  s.active_orders    || 0);
    el('d-emp',     s.total_employees  || 0);
    el('d-rec',     s.receipts_issued  || 0);
    el('d-occ',     s.occupied_bins    || 0);
    el('d-free',    s.free_bins        || 24);
    el('d-clocked', s.clocked_in       || 0);
    el('d-low',     s.low_stock        || 0);
    el('nb-inv',    s.total_skus       || 0);
    el('nb-ord',    s.active_orders    || 0);
    el('nb-emp',    s.total_employees  || 0);
    renderActivity(res.data.activity || []);
    renderDashReceipts();
  });
}
function updateDash() { loadDashboard(); }

function renderActivity(feed) {
  var div = document.getElementById('act-feed');
  if (!div) return;
  if (!feed || !feed.length) { div.innerHTML='<div class="empty">NO ACTIVITY YET</div>'; return; }
  div.innerHTML = feed.map(function(a) {
    return '<div class="feed-item">' +
      '<div class="feed-dot" style="background:'+(a.color||'var(--accent)')+'"></div>' +
      '<div class="feed-body"><div class="feed-msg">'+(a.message||a.msg||'')+'</div>' +
      '<div class="feed-time">'+(a.timestamp||a.time||'')+'</div></div></div>';
  }).join('');
}

function renderDashReceipts() {
  Api.getReceipts().then(function(res) {
    var div = document.getElementById('d-rec-list');
    if (!div) return;
    var recs = (res.success ? (res.data||[]) : []).slice(0,5);
    if (!recs.length) { div.innerHTML='<div class="rec-empty">No receipts yet</div>'; return; }
    div.innerHTML = recs.map(function(r) {
      return '<div class="rec-mini-row">' +
        '<span class="rec-mini-id">'+(r.receipt_id||r.id)+'</span>' +
        '<span class="rec-mini-party">'+(r.party||'—')+'</span>' +
        '<span class="rec-mini-amt">KES '+Number(r.amount||0).toLocaleString()+'</span>' +
      '</div>';
    }).join('');
  });
}

/* ============================================================
   TRACKING
   ============================================================ */
function loadBinMap() {
  Api.getBinMap().then(function(res) {
    if (!res.success) return;
    State.bins = res.data || {};
    renderBinMap();
  });
  Api.getInventory().then(function(res) {
    if (res.success) renderTrackTable(res.data || []);
  });
}

function renderBinMap() {
  var div = document.getElementById('bin-map');
  if (!div) return;
  div.innerHTML = BINS.map(function(b) {
    var sku = State.bins[b] || null;
    var cls = 'bin-cell ' + (sku ? 'occ' : 'free');
    return '<div class="'+cls+'" onclick="selectBin(\''+b+'\')">' +
      '<div class="bin-label">'+b+'</div>' +
      (sku ? '<div class="bin-sku">'+sku+'</div>' : '<div class="bin-free-txt">FREE</div>') +
    '</div>';
  }).join('');
}

function selectBin(b) {
  document.querySelectorAll('.bin-cell').forEach(function(c){ c.classList.remove('sel'); });
  document.querySelectorAll('.bin-cell').forEach(function(c) {
    var lbl = c.querySelector('.bin-label');
    if (lbl && lbl.textContent === b) c.classList.add('sel');
  });
  Api.locateItem(b).then(function(res) {
    var div = document.getElementById('track-result');
    if (!div) return;
    if (res.success && res.data) {
      var item = res.data;
      var bin  = item.bin_location || b;
      var fee       = StorageFee.fromCreatedAt(bin, item.created_at);
      var completed = StorageFee.completedHours(item.created_at);
      var nextIn    = StorageFee.minutesToNextHour(item.created_at);
      var dur       = StorageFee.duration(item.created_at);
      div.innerHTML = '<div class="track-found">' +
        '<div class="track-found-bin">BIN '+b+' — OCCUPIED</div>' +
        '<div class="track-found-name">'+item.name+'</div>' +
        '<div class="track-found-meta">SKU: '+item.sku+' &nbsp;|&nbsp; Qty: '+item.quantity+' &nbsp;|&nbsp; '+item.category+'</div>' +
        '<div class="track-found-meta">Price: KES '+Number(item.unit_price||0).toLocaleString()+' &nbsp;|&nbsp; Supplier: '+(item.supplier||'—')+'</div>' +
        '<div class="track-fee-box">' +
          '<div class="fee-box-row"><span class="fee-box-lbl">RATE</span><span class="fee-box-val">'+StorageFee.rateLabel(bin)+'</span></div>' +
          '<div class="fee-box-row"><span class="fee-box-lbl">DURATION</span><span class="fee-box-val">'+dur+'</span></div>' +
          '<div class="fee-box-row"><span class="fee-box-lbl">BILLED HOURS</span><span class="fee-box-val">'+completed+' hr(s)</span></div>' +
          '<div class="fee-box-row"><span class="fee-box-lbl">NEXT CHARGE</span><span class="fee-box-val fee-next">in '+nextIn+' min</span></div>' +
          '<div class="fee-box-total"><span>STORAGE FEE DUE</span>' +
            '<span class="fee-val" id="live-track-fee" data-created="'+(item.created_at||'')+'" data-bin="'+bin+'">'+StorageFee.fmt(fee)+'</span>' +
          '</div>' +
        '</div>' +
      '</div>';
    } else {
      div.innerHTML = '<div class="track-free">BIN '+b+' — CURRENTLY FREE</div>';
    }
  });
}

function trackSearch() {
  var q = (document.getElementById('track-q')||{}).value||'';
  q = q.trim();
  var div = document.getElementById('track-result');
  if (!q) { if (div) div.innerHTML='<span class="track-hint">Enter a SKU or name to locate item on floor map</span>'; return; }
  Api.locateItem(q).then(function(res) {
    if (!div) return;
    if (res.success && res.data) {
      var item = res.data;
      var bin       = item.bin_location || '—';
      var fee       = StorageFee.fromCreatedAt(bin, item.created_at);
      var completed = StorageFee.completedHours(item.created_at);
      var nextIn    = StorageFee.minutesToNextHour(item.created_at);
      var dur       = StorageFee.duration(item.created_at);
      div.innerHTML = '<div class="track-found">' +
        '<div class="track-located">LOCATED</div>' +
        '<div class="track-found-name">'+item.name+' ('+item.sku+')</div>' +
        '<div class="track-found-meta">Bin: <span class="track-bin-hi">'+bin+'</span> &nbsp;|&nbsp; Qty: '+item.quantity+' &nbsp;|&nbsp; '+item.category+'</div>' +
        '<div class="track-fee-box">' +
          '<div class="fee-box-row"><span class="fee-box-lbl">RATE</span><span class="fee-box-val">'+StorageFee.rateLabel(bin)+'</span></div>' +
          '<div class="fee-box-row"><span class="fee-box-lbl">DURATION</span><span class="fee-box-val">'+dur+'</span></div>' +
          '<div class="fee-box-row"><span class="fee-box-lbl">BILLED HOURS</span><span class="fee-box-val">'+completed+' hr(s)</span></div>' +
          '<div class="fee-box-row"><span class="fee-box-lbl">NEXT CHARGE</span><span class="fee-box-val fee-next">in '+nextIn+' min</span></div>' +
          '<div class="fee-box-total"><span>STORAGE FEE DUE</span>' +
            '<span class="fee-val" id="live-track-fee" data-created="'+(item.created_at||'')+'" data-bin="'+bin+'">'+StorageFee.fmt(fee)+'</span>' +
          '</div>' +
        '</div>' +
      '</div>';
      document.querySelectorAll('.bin-cell').forEach(function(c) {
        var lbl = c.querySelector('.bin-label');
        if (lbl && lbl.textContent === bin) { c.classList.remove('occ','free'); c.classList.add('sel'); }
      });
    } else {
      div.innerHTML = '<div class="track-notfound">NOT FOUND: "'+q+'"</div>';
    }
  });
}

function renderTrackTable(items) {
  var tb = document.getElementById('track-tbody');
  if (!tb) return;
  /* Objective i — sort by bin before rendering */
  var sorted = Sort.byBin(items);
  if (!sorted.length) { tb.innerHTML='<tr><td colspan="5" class="empty">NO ITEMS</td></tr>'; return; }
  var dt = new Date().toLocaleDateString('en-GB');
  tb.innerHTML = sorted.map(function(item) {
    var bin = item.bin_location || '—';
    return '<tr>' +
      '<td class="tbl-id">'+item.sku+'</td>' +
      '<td class="td-name">'+item.name+'</td>' +
      '<td><span class="badge b-amber">'+bin+'</span></td>' +
      '<td>'+item.quantity+'</td>' +
      '<td class="td-date">'+dt+'</td>' +
    '</tr>';
  }).join('');
}

/* ============================================================
   INVENTORY  (Objective i — auto-sort on every load)
   ============================================================ */
function loadInventory() {
  Api.getInventory().then(function(res) {
    if (!res.success) return;
    State.inv = Sort.byBin(res.data || []);   /* AUTO-SORT */
    renderInv();
  });
}

function renderInv() {
  var tb = document.getElementById('inv-tbody');
  if (!tb) return;
  if (!State.inv.length) { tb.innerHTML='<tr><td colspan="9" class="empty">NO ITEMS — ADD YOUR FIRST SKU</td></tr>'; return; }
  tb.innerHTML = State.inv.map(function(item) {
    var bin = item.bin_location || '—';
    var pct = item.restock_threshold > 0 ? Math.min(100, Math.round((item.quantity/item.restock_threshold)*50)) : 100;
    var sc  = item.quantity===0 ? 'b-red' : item.quantity<=item.restock_threshold ? 'b-amber' : 'b-green';
    var sl  = item.quantity===0 ? 'OUT'   : item.quantity<=item.restock_threshold ? 'LOW'     : 'OK';
    var fc  = item.quantity===0 ? 'var(--red)' : item.quantity<=item.restock_threshold ? 'var(--amber)' : 'var(--green)';
    /* Objective ii — hourly storage fee per item row, live ticker updates */
    var fee       = StorageFee.fromCreatedAt(bin, item.created_at);
    var completed = StorageFee.completedHours(item.created_at);
    var nextIn    = StorageFee.minutesToNextHour(item.created_at);
    var dur       = StorageFee.duration(item.created_at);
    return '<tr>' +
      '<td class="tbl-id">'+item.sku+'</td>' +
      '<td class="td-name">'+item.name+'</td>' +
      '<td>'+item.category+'</td>' +
      '<td><span class="badge b-amber">'+bin+'</span></td>' +
      '<td><div class="td-qty">'+item.quantity+' units</div>' +
        '<div class="stock-bar"><div class="stock-fill" style="width:'+pct+'%;background:'+fc+'"></div></div></td>' +
      '<td class="td-price">KES '+Number(item.unit_price||0).toLocaleString()+'</td>' +
      '<td class="td-sup">'+(item.supplier||'—')+'</td>' +
      '<td><span class="badge '+sc+'">'+sl+'</span></td>' +
      '<td class="td-fee-cell">' +
        '<span class="fee-val" data-fee-item="'+item.id+'" data-created="'+(item.created_at||'')+'" data-bin="'+bin+'">' +
          StorageFee.fmt(fee) +
        '</span>' +
        '<div class="fee-meta">'+StorageFee.rateLabel(bin)+' · '+dur+'</div>' +
        '<div class="fee-meta fee-next">next charge in '+nextIn+'m</div>' +
      '</td>' +
      '<td>' +
        '<button class="btn btn-sm" onclick="adjStock(\''+item.id+'\','+item.quantity+')">ADJ</button> ' +
        '<button class="btn btn-sm btn-red" onclick="delInv(\''+item.id+'\')">DEL</button>' +
      '</td>' +
    '</tr>';
  }).join('');
}

function addInventory() {
  var sku=val('i-sku'), name=val('i-name');
  if (!sku||!name) { toast('SKU and product name required','error'); return; }
  Api.addInventory({
    sku:sku, name:name, category:val('i-cat')||'General',
    bin_location:val('i-bin')||'UNASSIGNED',
    quantity:parseInt(val('i-qty'))||0,
    restock_threshold:parseInt(val('i-thresh'))||10,
    unit_price:parseFloat(val('i-price'))||0,
    supplier:val('i-sup')||'—'
  }).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    cm('m-inv');
    clearFields(['i-sku','i-name','i-cat','i-bin','i-qty','i-thresh','i-price','i-sup']);
    StorageFee.startTracking(res.data.id, res.data.bin_location);
    toast('Item added: '+name);
    loadInventory(); loadBinMap(); updateDash();
  });
}

function adjStock(itemId, current) {
  var n = prompt('New quantity (current: '+current+'):',current);
  if (n===null) return;
  var q = parseInt(n);
  if (isNaN(q)||q<0) { toast('Invalid quantity','error'); return; }
  Api.updateStock(itemId,q).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    toast('Stock updated');
    loadInventory(); updateDash();
  });
}

function delInv(itemId) {
  if (!confirm('Delete this item?')) return;
  Api.deleteInventory(itemId).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    StorageFee.stopTracking(itemId);
    toast('Item removed','warn');
    loadInventory(); loadBinMap(); updateDash();
  });
}

/* ============================================================
   ORDERS
   ============================================================ */
function loadOrders(type) {
  var t = type || (State.ordFilter==='all' ? null : State.ordFilter);
  Api.getOrders(t).then(function(res) {
    if (!res.success) return;
    State.orders = Sort.ordersByDate(res.data||[]);
    renderOrders();
  });
}

function renderOrders() {
  var tb = document.getElementById('ord-tbody');
  if (!tb) return;
  var list = State.ordFilter==='all' ? State.orders
    : State.orders.filter(function(o){ return o.order_type===State.ordFilter; });
  if (!list.length) { tb.innerHTML='<tr><td colspan="8" class="empty">NO ORDERS</td></tr>'; return; }
  tb.innerHTML = list.map(function(o) {
    var tb2  = o.order_type==='inbound'  ? '<span class="badge b-blue">INBOUND</span>' : '<span class="badge b-amber">OUTBOUND</span>';
    var sb   = o.status==='completed'    ? '<span class="badge b-green">DONE</span>'
             : o.status==='processing'   ? '<span class="badge b-blue">PROC</span>'
             : '<span class="badge b-amber">PENDING</span>';
    /* Objective iv — receipt only on completed orders */
    var rb   = o.status==='completed'
      ? '<button class="btn btn-sm btn-cyan" onclick="generateReceipt(\''+o.id+'\')">RECEIPT</button>'
      : '<span class="td-dash">—</span>';
    var date = o.created_at ? new Date(o.created_at).toLocaleDateString('en-GB') : '—';
    return '<tr>' +
      '<td class="tbl-id">'+(o.order_id||o.id)+'</td>' +
      '<td>'+tb2+'</td>' +
      '<td class="td-name">'+(o.party||'—')+'</td>' +
      '<td>'+(o.items_description||'—')+'</td>' +
      '<td class="td-price">'+Number(o.value||0).toLocaleString()+'</td>' +
      '<td class="td-date">'+date+'</td>' +
      '<td>'+sb+'</td>' +
      '<td>'+rb+'</td>' +
    '</tr>';
  }).join('');
}

function addOrder() {
  var party = val('o-party');
  if (!party) { toast('Party name required','error'); return; }
  var status  = val('o-status')||'pending';
  var autoRec = val('o-genrec')==='yes' && status==='completed';
  Api.addOrder({
    order_type:val('o-type')||'inbound', party:party,
    items_description:val('o-items')||'—',
    value:parseFloat(val('o-val'))||0,
    status:status, auto_receipt:autoRec
  }).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    cm('m-ord');
    clearFields(['o-party','o-items','o-val']);
    if (res.data.receipt) { toast('Order logged + receipt generated','success'); loadReceipts(); }
    else { toast('Order logged: '+(res.data.order_id||res.data.id)); }
    loadOrders(); updateDash();
  });
}

function ordTab(filter, tabEl) {
  State.ordFilter = filter;
  document.querySelectorAll('.tab').forEach(function(t){ t.classList.remove('active'); });
  tabEl.classList.add('active');
  loadOrders(filter==='all'?null:filter);
}

function generateReceipt(orderId) {
  /* Objective iv — generate receipt on payment */
  Receipt.autoGenerate(orderId).then(function() { loadReceipts(); });
}

/* ============================================================
   RECEIPTS  (Objective iv)
   ============================================================ */
function loadReceipts() {
  Api.getReceipts().then(function(res) {
    if (!res.success) return;
    State.receipts = res.data || [];
    renderReceiptsList();
  });
}

function renderReceiptsList() {
  var tb = document.getElementById('rec-tbody');
  if (!tb) return;
  if (!State.receipts.length) { tb.innerHTML='<tr><td colspan="6" class="empty">NO RECEIPTS</td></tr>'; return; }
  tb.innerHTML = State.receipts.map(function(r,i) {
    var date = r.created_at ? new Date(r.created_at).toLocaleDateString('en-GB') : (r.issued_at||'—');
    return '<tr>' +
      '<td class="tbl-id td-cyan">'+(r.receipt_id||r.id)+'</td>' +
      '<td class="td-date">'+(r.order_id||'—')+'</td>' +
      '<td class="td-name">'+(r.party||'—')+'</td>' +
      '<td class="td-price">'+Number(r.amount||0).toLocaleString()+'</td>' +
      '<td class="td-date">'+date+'</td>' +
      '<td><button class="btn btn-sm btn-cyan" onclick="previewRec('+i+')">VIEW</button></td>' +
    '</tr>';
  }).join('');
}

function previewRec(i) {
  var r   = State.receipts[i];
  var div = document.getElementById('rec-preview');
  if (!div||!r) return;
  div.innerHTML = Receipt.render(r);   /* Objective iv — full printable receipt */
}

/* ============================================================
   EMPLOYEES
   ============================================================ */
function loadEmployees() {
  Api.getEmployees().then(function(res) {
    if (!res.success) return;
    State.employees = Sort.byRole(res.data||[]);   /* Objective i — auto-sort */
    renderEmployees();
    renderAttendanceList();
  });
}

function renderEmployees() {
  var grid = document.getElementById('emp-grid');
  if (!grid) return;
  if (!State.employees.length) { grid.innerHTML='<div class="empty span-full">NO EMPLOYEES REGISTERED</div>'; return; }
  grid.innerHTML = State.employees.map(function(e,i) {
    var ini = (e.name||'').split(' ').map(function(n){return n[0];}).join('').substring(0,2).toUpperCase();
    var sb  = e.clocked_in ? '<span class="badge b-green">ON SHIFT</span>' : '<span class="badge b-amber">OFF SHIFT</span>';
    return '<div class="emp-card">' +
      '<div class="emp-card-head"><div class="emp-avatar">'+ini+'</div>' +
      '<div class="emp-info"><div class="emp-name">'+e.name+'</div><div class="emp-id-lbl">'+(e.employee_code||e.id)+'</div></div>'+sb+'</div>' +
      '<div class="emp-details">' +
        '<div class="emp-row"><span>ROLE:</span><span class="emp-row-val">'+(e.role||'—')+'</span></div>' +
        '<div class="emp-row"><span>BAY:</span><span class="emp-row-val-bay">'+(e.bay||'—')+'</span></div>' +
        '<div class="emp-row"><span>SHIFT:</span><span class="emp-row-val">'+(e.shift||'—')+'</span></div>' +
        '<div class="emp-row"><span>RATE:</span><span class="emp-row-val-rate">KES '+Number(e.hourly_rate||0).toLocaleString()+'/hr</span></div>' +
        '<div class="emp-row"><span>HOURS:</span><span class="emp-row-val-hours">'+Number(e.total_hours||0).toFixed(1)+'h</span></div>' +
        '<div class="emp-row"><span>PHONE:</span><span class="emp-row-val">'+(e.phone||'—')+'</span></div>' +
      '</div>' +
      '<div class="emp-actions"><button class="btn btn-sm btn-red" onclick="delEmployee(\''+e.id+'\')">REMOVE</button></div>' +
    '</div>';
  }).join('');
}

function addEmployee() {
  var name=val('e-name'), code=val('e-id');
  if (!name||!code) { toast('Name and Employee ID required','error'); return; }
  var username=val('e-username'), password=val('e-password');
  if (username && password.length < 6) { toast('Password must be at least 6 characters','error'); return; }
  var payload = {
    name:name, employee_code:code,
    role:val('e-role')||'Warehouse Worker',
    bay:val('e-bay')||'—',
    hourly_rate:parseFloat(val('e-rate'))||250,
    shift:val('e-shift')||'Day (06:00-14:00)',
    phone:val('e-phone')||'—', national_id:val('e-nid')||'—'
  };
  if (username && password) {
    payload.username = username;
    payload.password = password;
  }
  Api.addEmployee(payload).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    cm('m-emp');
    clearFields(['e-name','e-id','e-bay','e-rate','e-phone','e-nid','e-username','e-password']);
    var msg = res.data.login_created
      ? 'Employee registered with portal access: '+name
      : 'Employee registered (no portal login): '+name;
    toast(msg);
    loadEmployees(); updateDash();
  });
}

function delEmployee(id) {
  if (!confirm('Remove this employee?')) return;
  Api.deleteEmployee(id).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    toast('Employee removed','warn');
    loadEmployees(); updateDash();
  });
}

function setEmpLogin(empId, empName) {
  var username = prompt('Portal username for ' + empName + ':');
  if (!username || !username.trim()) return;
  var password = prompt('Portal password (min 6 chars):');
  if (!password || password.length < 6) { toast('Password must be at least 6 characters','error'); return; }
  fetch('/api/auth/create-user', {
    method:'POST',
    headers:{'Content-Type':'application/json'},
    credentials:'include',
    body: JSON.stringify({
      username: username.trim(),
      password: password,
      employee_id: empId,
      role: 'employee'
    })
  })
  .then(function(r){ return r.json(); })
  .then(function(res) {
    if (!res.success) { toast(res.error || 'Failed to create login','error'); return; }
    toast('Login created for ' + empName + ' — username: ' + username.trim());
  })
  .catch(function(){ toast('Server error','error'); });
}

/* ============================================================
   ATTENDANCE
   ============================================================ */
function renderAttendanceList() {
  var div = document.getElementById('att-list');
  if (!div) return;
  if (!State.employees.length) { div.innerHTML='<div class="empty">NO EMPLOYEES — REGISTER STAFF FIRST</div>'; return; }
  div.innerHTML = State.employees.map(function(e) {
    var ini = (e.name||'').split(' ').map(function(n){return n[0];}).join('').substring(0,2).toUpperCase();
    var btn = e.clocked_in
      ? '<button class="btn btn-sm btn-red"   onclick="clockOut(\''+e.id+'\')">CLOCK OUT</button>'
      : '<button class="btn btn-sm btn-green" onclick="clockIn(\''+e.id+'\')">CLOCK IN</button>';
    var tin = e.clocked_in && e.clock_in_time
      ? '<span class="att-clocked-in">'+new Date(e.clock_in_time).toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit'})+'</span>'
      : '<span class="att-clocked-off">—</span>';
    return '<div class="att-row">' +
      '<div class="att-avatar">'+ini+'</div>' +
      '<div class="att-name-wrap"><div class="att-name">'+e.name+'</div><div class="att-role">'+(e.role||'—')+' · '+(e.bay||'—')+'</div></div>' +
      '<div class="att-time-col">'+tin+'</div>' +
      '<div class="att-hours-col">'+Number(e.total_hours||0).toFixed(1)+'h</div>' +
      '<div class="att-btn-col">'+btn+'</div>' +
    '</div>';
  }).join('');
}

function clockIn(id) {
  Api.clockIn(id).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    toast((res.data.name||'Employee')+' clocked in');
    loadEmployees(); updateDash();
  });
}

function clockOut(id) {
  Api.clockOut(id).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    var h = res.data.hours_worked ? Number(res.data.hours_worked).toFixed(1) : '?';
    toast((res.data.name||'Employee')+' clocked out: '+h+'h');
    loadEmployees(); loadAttendanceLog(); updateDash();
  });
}

function loadAttendanceLog() {
  Api.getAttendance().then(function(res) {
    if (!res.success) return;
    State.attLog = res.data || [];
    renderAttLog();
  });
}

function renderAttLog() {
  var tb = document.getElementById('att-log');
  if (!tb) return;
  if (!State.attLog.length) { tb.innerHTML='<tr><td colspan="6" class="empty">NO RECORDS</td></tr>'; return; }
  tb.innerHTML = State.attLog.map(function(a) {
    return '<tr>' +
      '<td class="td-name">'+(a.employee_name||a.name||'—')+'</td>' +
      '<td>'+(a.role||'—')+'</td>' +
      '<td class="td-clock-in">'+(a.clock_in||'—')+'</td>' +
      '<td class="td-clock-out">'+(a.clock_out||'—')+'</td>' +
      '<td class="td-hours">'+Number(a.hours||0).toFixed(2)+'h</td>' +
      '<td class="td-date">'+(a.date||'—')+'</td>' +
    '</tr>';
  }).join('');
}

/* ============================================================
   PAYROLL  (Objective iii — automated payroll)
   ============================================================ */
function loadPayroll() {
  Api.getPayroll().then(function(res) {
    if (!res.success) return;
    State.employees = res.data || [];
    renderPayrollList();
  });
}

function renderPayrollList() {
  var div = document.getElementById('payroll-list');
  if (!div) return;
  if (!State.employees.length) { div.innerHTML='<div class="empty">NO EMPLOYEES — REGISTER STAFF AND LOG ATTENDANCE</div>'; return; }
  /* Objective iii — auto-calculate PAYE, NHIF, NSSF per employee */
  div.innerHTML = State.employees.map(function(e){ return Payroll.card(e); }).join('');
  /* Update summary totals */
  var s = Payroll.summary(State.employees);
  el('py-gross', 'KES '+s.gross.toLocaleString());
  el('py-ded',   'KES '+s.deductions.toLocaleString());
  el('py-net',   'KES '+s.net.toLocaleString());
  el('py-count', s.count);
}

function processPayroll() {
  if (!State.employees.length) { toast('No employees registered','error'); return; }
  Api.processPayroll().then(function(res) {
    if (!res.success) { toast('Payroll failed','error'); return; }
    var s = res.data;
    el('py-gross', 'KES '+Number(s.total_gross||0).toLocaleString());
    el('py-ded',   'KES '+Number(s.total_deductions||0).toLocaleString());
    el('py-net',   'KES '+Number(s.total_net||0).toLocaleString());
    el('py-count', s.employee_count||0);
    toast('Payroll processed for '+(s.employee_count||0)+' employee(s)','success');
    loadPayroll();
  });
}

/* ============================================================
   SUPPLIERS
   ============================================================ */
function loadSuppliers() {
  Api.getSuppliers().then(function(res) {
    if (!res.success) return;
    State.suppliers = res.data||[];
    renderSuppliers();
  });
}

function renderSuppliers() {
  var grid = document.getElementById('sup-grid');
  if (!grid) return;
  if (!State.suppliers.length) { grid.innerHTML='<div class="empty span-full">NO SUPPLIERS REGISTERED</div>'; return; }
  grid.innerHTML = State.suppliers.map(function(s) {
    return '<div class="sup-card">' +
      '<div class="sup-card-head"><div class="sup-name">'+(s.company_name||'—')+'</div><span class="badge b-green">ACTIVE</span></div>' +
      '<div class="sup-cat">'+(s.category||'—')+'</div>' +
      '<div class="sup-details">' +
        '<div class="sup-row">CONTACT: <span class="sup-row-val">'+(s.contact_person||'—')+'</span></div>' +
        '<div class="sup-row">EMAIL: <span class="sup-row-email">'+(s.email||'—')+'</span></div>' +
        '<div class="sup-row">PHONE: <span class="sup-row-val">'+(s.phone||'—')+'</span></div>' +
      '</div>' +
      '<button class="btn btn-sm btn-red" onclick="delSupplier(\''+s.id+'\')">REMOVE</button>' +
    '</div>';
  }).join('');
}

function addSupplier() {
  var name = val('s-name');
  if (!name) { toast('Company name required','error'); return; }
  Api.addSupplier({
    company_name:name, contact_person:val('s-contact')||'—',
    email:val('s-email')||'—', category:val('s-cat')||'General', phone:val('s-phone')||'—'
  }).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    cm('m-sup');
    clearFields(['s-name','s-contact','s-email','s-cat','s-phone']);
    toast('Supplier registered: '+name);
    loadSuppliers();
  });
}

function delSupplier(id) {
  if (!confirm('Remove this supplier?')) return;
  Api.deleteSupplier(id).then(function(res) {
    if (!res.success) { toast(res.error||'Failed','error'); return; }
    toast('Supplier removed','warn');
    loadSuppliers();
  });
}

/* ============================================================
   REPORTS
   ============================================================ */
function loadReports() {
  Api.getReport().then(function(res) {
    if (!res.success) return;
    var d    = res.data;
    var inv  = d.inventory || {};
    var ord  = d.orders    || {};
    el('r-units', inv.total_units  || 0);
    el('r-done',  ord.completed    || 0);
    el('r-rev',   'KES '+Number(ord.total_revenue||0).toLocaleString());
    el('r-oos',   inv.out_of_stock || 0);

    var ctb = document.getElementById('cat-tbody');
    var cats = inv.by_category || [];
    if (ctb) {
      ctb.innerHTML = !cats.length ? '<tr><td colspan="5" class="empty">NO DATA</td></tr>'
        : cats.map(function(c) {
            return '<tr><td class="td-name">'+(c.category||'—')+'</td><td>'+(c.count||0)+'</td><td>'+(c.units||0)+'</td>' +
              '<td>'+(c.low_stock>0?'<span class="badge b-amber">'+c.low_stock+'</span>':'<span class="badge b-green">0</span>')+'</td>' +
              '<td class="td-price">'+Math.round(c.value||0).toLocaleString()+'</td></tr>';
          }).join('');
    }

    var stb  = document.getElementById('staff-tbody');
    var roles = (d.workforce||{}).by_role || [];
    if (stb) {
      stb.innerHTML = !roles.length ? '<tr><td colspan="4" class="empty">NO STAFF DATA</td></tr>'
        : roles.map(function(r) {
            return '<tr><td class="td-name">'+(r.role||'—')+'</td><td>'+(r.count||0)+'</td>' +
              '<td class="td-hours">'+Number(r.total_hours||0).toFixed(1)+'h</td>' +
              '<td class="td-price">'+Math.round(r.total_cost||0).toLocaleString()+'</td></tr>';
          }).join('');
    }

    /* Objective ii — inject storage fee report section */
    injectStorageFeeReport();
  });
}

function injectStorageFeeReport() {
  var page = document.getElementById('page-reports');
  if (!page) return;
  if (!document.getElementById('storage-fee-card')) {
    var card       = document.createElement('div');
    card.className = 'card';
    card.id        = 'storage-fee-card';
    card.innerHTML = '<div class="sec-title">Storage Service Fees</div><div id="storage-fee-body"></div>';
    page.appendChild(card);
  }
  Api.getInventory().then(function(res) {
    var body = document.getElementById('storage-fee-body');
    if (!body) return;
    if (!res.success || !res.data.length) {
      body.innerHTML = '<div class="empty">NO ITEMS IN STORAGE</div>';
      return;
    }
    var bd    = StorageFee.breakdown(res.data);
    var total = bd.reduce(function(s,r){ return s+r.fee; }, 0);
    body.innerHTML =
      '<table class="tbl"><thead><tr>' +
        '<th>SKU</th><th>Product</th><th>Bin</th><th>Rate</th><th>Duration</th><th>Billed Hrs</th><th>Next Charge</th><th>Fee (KES)</th>' +
      '</tr></thead><tbody>' +
      bd.map(function(r) {
        return '<tr>' +
          '<td class="tbl-id">'+r.sku+'</td>' +
          '<td class="td-name">'+r.name+'</td>' +
          '<td><span class="badge b-amber">'+r.bin+'</span></td>' +
          '<td class="td-date">KES '+r.rate+'/hr</td>' +
          '<td class="td-hours">'+r.duration+'</td>' +
          '<td class="td-hours">'+r.completed+' hr(s)</td>' +
          '<td class="fee-next">in '+r.next_in+' min</td>' +
          '<td class="fee-amt" data-fee-item="'+r.sku+'" data-created="" data-bin="'+r.bin+'">KES '+r.fee.toLocaleString(undefined,{minimumFractionDigits:2})+'</td>' +
        '</tr>';
      }).join('') +
      '</tbody><tfoot><tr>' +
        '<td colspan="7" class="tfoot-label">TOTAL STORAGE FEES DUE</td>' +
        '<td class="fee-total">KES '+total.toLocaleString(undefined,{minimumFractionDigits:2})+'</td>' +
      '</tr></tfoot></table>';
  });
}

/* ============================================================
   NAVIGATION
   ============================================================ */
var PAGE_LOADERS = {
  dashboard:  loadDashboard,
  tracking:   loadBinMap,
  inventory:  loadInventory,
  orders:     loadOrders,
  receipts:   loadReceipts,
  employees:  loadEmployees,
  attendance: function(){ loadEmployees(); loadAttendanceLog(); },
  payroll:    loadPayroll,
  suppliers:  loadSuppliers,
  reports:    loadReports
};

function goTo(page, navEl) {
  document.querySelectorAll('.page').forEach(function(p){ p.classList.remove('active'); });
  document.querySelectorAll('.nav-item').forEach(function(n){ n.classList.remove('active'); });
  var pageEl = document.getElementById('page-'+page);
  if (pageEl) pageEl.classList.add('active');
  if (navEl)  navEl.classList.add('active');
  State.currentPage = page;
  el('page-title', PAGE_TITLES[page]||page);
  var btnEl = document.getElementById('primary-btn');
  if (btnEl) btnEl.textContent = PAGE_BTN[page]||'+ NEW';
  if (PAGE_LOADERS[page]) PAGE_LOADERS[page]();
}

function openPrimary() {
  if (State.currentPage==='reports') { loadReports(); toast('Reports refreshed','info'); return; }
  var m = PAGE_MODAL[State.currentPage];
  if (m) { var o=document.getElementById(m); if(o) o.classList.add('open'); }
}
function openSecondary() {}
function cm(id) { var o=document.getElementById(id); if(o) o.classList.remove('open'); }

/* ============================================================
   HELPERS
   ============================================================ */
function el(id, text) { var e=document.getElementById(id); if(e) e.textContent=text; }
function val(id)      { var e=document.getElementById(id); return e?e.value.trim():''; }
function clearFields(ids) { ids.forEach(function(id){ var e=document.getElementById(id); if(e) e.value=''; }); }

/* ============================================================
   INJECTED CSS — classes used only in JS-generated HTML
   ============================================================ */
(function(){
  var s = document.createElement('style');
  s.textContent = [
    '.feed-body{flex:1}',
    '.td-name{color:var(--text);font-weight:500}',
    '.td-price{font-family:var(--mono);color:var(--green)}',
    '.td-sup{color:var(--text3)}',
    '.td-qty{color:var(--text)}',
    '.td-date{font-family:var(--mono);font-size:10px;color:var(--text3)}',
    '.td-cyan{color:var(--cyan)}',
    '.td-dash{color:var(--text3);font-size:10px;font-family:var(--mono)}',
    '.td-clock-in{font-family:var(--mono);color:var(--green)}',
    '.td-clock-out{font-family:var(--mono);color:var(--red)}',
    '.td-hours{font-family:var(--mono);color:var(--cyan)}',
    '.rec-date{font-size:11px;color:var(--text2);margin-top:8px;font-family:var(--mono)}',
    '.rec-mini-row{display:flex;justify-content:space-between;font-size:11px;padding:4px 0;border-bottom:1px solid var(--border)}',
    '.rec-mini-row:last-child{border-bottom:none}',
    '.rec-mini-id{font-family:var(--mono);color:var(--cyan)}',
    '.rec-mini-party{color:var(--text2)}',
    '.rec-mini-amt{font-family:var(--mono);color:var(--green)}',
    '.track-found{display:flex;flex-direction:column;gap:6px}',
    '.track-found-bin{font-family:var(--mono);font-size:10px;color:var(--amber);letter-spacing:1.5px}',
    '.track-found-name{font-size:13px;font-weight:600;color:var(--text)}',
    '.track-found-meta{font-family:var(--mono);font-size:10px;color:var(--text3)}',
    '.track-located{font-family:var(--mono);font-size:10px;color:var(--accent);letter-spacing:1.5px}',
    '.track-bin-hi{color:var(--amber);font-size:13px;font-weight:700}',
    '.track-free{font-family:var(--mono);font-size:11px;color:var(--green)}',
    '.track-notfound{font-family:var(--mono);font-size:11px;color:var(--red)}',
    '.track-fee{font-family:var(--mono);font-size:10px;color:var(--text3);margin-top:4px;padding-top:4px;border-top:1px solid var(--border)}',
    '.fee-val{color:var(--cyan);font-weight:700}',
    '.fee-rate{color:var(--text3)}',
    '.fee-amt{font-family:var(--mono);font-size:11px;color:var(--cyan);padding:10px 12px;border-bottom:1px solid var(--border)}',
    '.fee-total{font-family:var(--mono);font-size:12px;font-weight:700;color:var(--cyan);padding:8px 12px}',
    '.fee-next{color:var(--amber);font-family:var(--mono);font-size:10px}',
    '.fee-meta{font-family:var(--mono);font-size:9px;color:var(--text3);margin-top:2px}',
    '.td-fee-cell{min-width:140px}',
    /* Fee box used in tracking panel */
    '.track-fee-box{background:var(--bg3);border:1px solid var(--border2);border-radius:3px;padding:10px 12px;margin-top:8px}',
    '.fee-box-row{display:flex;justify-content:space-between;font-family:var(--mono);font-size:10px;padding:2px 0}',
    '.fee-box-lbl{color:var(--text3);letter-spacing:1px}',
    '.fee-box-val{color:var(--text2)}',
    '.fee-box-total{display:flex;justify-content:space-between;font-family:var(--mono);font-size:12px;font-weight:700;color:var(--cyan);padding-top:8px;margin-top:6px;border-top:1px solid var(--border2)}',
    '.pay-row-val-gross{color:var(--text)}',
    '.pay-row-val-paye{color:var(--red)}',
    '.pay-row-val-nhif{color:var(--amber)}',
    '.pay-row-val-nssf{color:var(--amber)}'
  ].join('');
  document.head.appendChild(s);
})();

/* ============================================================
   INIT
   ============================================================ */
document.addEventListener('DOMContentLoaded', function() {
  document.querySelectorAll('.overlay').forEach(function(m) {
    m.addEventListener('click', function(e){ if(e.target===m) m.classList.remove('open'); });
  });
  loadDashboard();
  setInterval(loadDashboard, POLL);
  StorageFee.startTicker();   /* live hourly fee updates every 60s */
});
/* ============================================================
   AUTH — Admin panel protection + logout
   ============================================================ */

// Check admin is logged in on every page load
fetch('/api/auth/me', {credentials:'include'})
  .then(function(r){ return r.json(); })
  .then(function(res) {
    if (!res.success || res.data.role !== 'admin') {
      window.location.href = '/';
    }
  })
  .catch(function(){ window.location.href = '/'; });

function adminLogout() {
  fetch('/api/auth/logout', {method:'POST', credentials:'include'})
    .then(function(){ window.location.href = '/'; });
}