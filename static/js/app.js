/* CardioCare HIS — front-end behaviour
   Dark mode, animated counters, favourite hearts, services instant
   filter, register role toggle, demo-account fill, back-to-top. */
(function () {
  'use strict';

  /* ------------------------------------------------ Dark mode */
  var THEME_KEY = 'cardio-theme';
  var AR = document.documentElement.lang === 'ar';
  var L = AR ? { light: 'التبديل للوضع الفاتح', dark: 'التبديل للوضع الداكن',
                 favRemove: 'إزالة من المفضلة', favAdd: 'إضافة للمفضلة',
                 service: ' خدمة', services: ' خدمات',
                 showPw: 'إظهار كلمة المرور', hidePw: 'إخفاء كلمة المرور' }
             : { light: 'Switch to light mode', dark: 'Switch to dark mode',
                 favRemove: 'Remove from favourites', favAdd: 'Add to favourites',
                 service: ' service', services: ' services',
                 showPw: 'Show password', hidePw: 'Hide password' };
  var root = document.documentElement;

  function currentTheme() {
    return root.getAttribute('data-bs-theme') === 'dark' ? 'dark' : 'light';
  }

  function applyTheme(theme) {
    root.setAttribute('data-bs-theme', theme);
    try { localStorage.setItem(THEME_KEY, theme); } catch (e) { /* ignore */ }
    var toggle = document.getElementById('themeToggle');
    if (toggle) {
      toggle.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
      toggle.title = theme === 'dark' ? L.light : L.dark;
    }
  }

  // Honour a saved choice (the inline script in base.html already applied
  // it before paint; this keeps the toggle state in sync).
  try {
    var saved = localStorage.getItem(THEME_KEY);
    if (saved === 'dark' || saved === 'light') { applyTheme(saved); }
  } catch (e) { /* ignore */ }

  var themeToggle = document.getElementById('themeToggle');
  if (themeToggle) {
    themeToggle.setAttribute('aria-pressed', currentTheme() === 'dark' ? 'true' : 'false');
    themeToggle.addEventListener('click', function () {
      applyTheme(currentTheme() === 'dark' ? 'light' : 'dark');
    });
  }

  /* ------------------------------------------------ Language */
  try {
    localStorage.setItem('cardio-lang', AR ? 'ar' : 'en');
  } catch (e) { /* ignore */ }

  /* ------------------------------------------------ Animated counters */
  function animateCounter(el) {
    var target = parseFloat(el.getAttribute('data-target')) || 0;
    var suffix = el.getAttribute('data-suffix') || '';
    var duration = 1400;
    var start = null;

    function frame(timestamp) {
      if (!start) { start = timestamp; }
      var progress = Math.min((timestamp - start) / duration, 1);
      // ease-out cubic
      var eased = 1 - Math.pow(1 - progress, 3);
      var value = Math.round(target * eased);
      el.textContent = value.toLocaleString('en-US') + suffix;
      if (progress < 1) { window.requestAnimationFrame(frame); }
    }
    window.requestAnimationFrame(frame);
  }

  var counters = document.querySelectorAll('.counter[data-target]');
  if (counters.length) {
    if ('IntersectionObserver' in window) {
      var counterObserver = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            animateCounter(entry.target);
            counterObserver.unobserve(entry.target);
          }
        });
      }, { threshold: 0.35 });
      counters.forEach(function (el) { counterObserver.observe(el); });
    } else {
      counters.forEach(animateCounter);
    }
  }

  /* ------------------------------------------------ Reveal on scroll */
  var revealEls = document.querySelectorAll('.reveal');
  if (revealEls.length && 'IntersectionObserver' in window) {
    var revealObserver = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('revealed');
          revealObserver.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12 });
    revealEls.forEach(function (el) { revealObserver.observe(el); });
  } else {
    revealEls.forEach(function (el) { el.classList.add('revealed'); });
  }

  /* ------------------------------------------------ Favourite hearts
     Visual feedback only: the enclosing form still POSTs to the server,
     which is the source of truth for the saved state. */
  document.querySelectorAll('.fav-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var icon = btn.querySelector('i');
      var nowActive = !btn.classList.contains('is-favourite');
      btn.classList.toggle('is-favourite', nowActive);
      btn.classList.remove('fav-pop');
      void btn.offsetWidth; // restart the pop animation
      btn.classList.add('fav-pop');
      if (icon) {
        icon.classList.toggle('bi-heart-fill', nowActive);
        icon.classList.toggle('bi-heart', !nowActive);
      }
      btn.setAttribute('aria-pressed', nowActive ? 'true' : 'false');
      btn.title = nowActive ? L.favRemove : L.favAdd;
    });
  });

  /* ------------------------------------------------ Services instant filter
     Optional client-side narrowing of the cards already on the page.
     The GET form remains the server-side search (works without JS). */
  var searchInput = document.getElementById('serviceSearch');
  if (searchInput) {
    var cards = Array.prototype.slice.call(
      document.querySelectorAll('#serviceGrid .service-card-wrap'));
    var noResults = document.getElementById('serviceNoResults');
    var resultCount = document.getElementById('serviceResultCount');

    searchInput.addEventListener('input', function () {
      var term = searchInput.value.trim().toLowerCase();
      var visible = 0;
      cards.forEach(function (wrap) {
        var haystack = (wrap.getAttribute('data-search') || '').toLowerCase();
        var show = !term || haystack.indexOf(term) !== -1;
        wrap.classList.toggle('d-none', !show);
        if (show) { visible += 1; }
      });
      if (noResults) { noResults.classList.toggle('d-none', visible !== 0); }
      if (resultCount) {
        resultCount.textContent = visible + (visible === 1 ? L.service : L.services);
      }
    });
  }

  /* ------------------------------------------------ Register role toggle */
  var roleInputs = document.querySelectorAll('input[name="role"]');
  var patientFields = document.getElementById('patientFields');
  var doctorFields = document.getElementById('doctorFields');
  if (roleInputs.length && patientFields && doctorFields) {
    var setRequired = function (section, required) {
      section.querySelectorAll('[data-required]').forEach(function (field) {
        field.required = required;
      });
    };
    var syncRole = function () {
      var checked = document.querySelector('input[name="role"]:checked');
      var role = checked ? checked.value : 'patient';
      var isDoctor = role === 'doctor';
      patientFields.classList.toggle('d-none', isDoctor);
      doctorFields.classList.toggle('d-none', !isDoctor);
      setRequired(patientFields, !isDoctor);
      setRequired(doctorFields, isDoctor);
      document.querySelectorAll('.role-option').forEach(function (option) {
        var input = option.querySelector('input[name="role"]');
        option.classList.toggle('role-selected', !!input && input.checked);
      });
    };
    roleInputs.forEach(function (input) {
      input.addEventListener('change', syncRole);
    });
    syncRole();
  }

  /* ------------------------------------------------ Demo account fill (login) */
  document.querySelectorAll('.demo-account').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var email = document.getElementById('email');
      var password = document.getElementById('password');
      if (email) { email.value = btn.getAttribute('data-demo-email') || ''; }
      if (password) { password.value = btn.getAttribute('data-demo-password') || ''; }
      if (password) { password.focus(); }
    });
  });

  /* ------------------------------------------------ Password visibility */
  document.querySelectorAll('[data-toggle-password]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var field = document.getElementById(btn.getAttribute('data-toggle-password'));
      if (!field) { return; }
      var show = field.type === 'password';
      field.type = show ? 'text' : 'password';
      var icon = btn.querySelector('i');
      if (icon) {
        icon.classList.toggle('bi-eye', !show);
        icon.classList.toggle('bi-eye-slash', show);
      }
      btn.setAttribute('aria-label', show ? L.hidePw : L.showPw);
    });
  });

  /* ------------------------------------------------ Confirm dialogs */
  document.querySelectorAll('form[data-confirm]').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      if (!window.confirm(form.getAttribute('data-confirm'))) {
        event.preventDefault();
      }
    });
  });

  /* ------------------------------------------------ Navbar shadow + back to top */
  var navbar = document.querySelector('.app-navbar');
  var backToTop = document.getElementById('backToTop');
  function onScroll() {
    var y = window.scrollY || window.pageYOffset;
    if (navbar) { navbar.classList.toggle('navbar-scrolled', y > 8); }
    if (backToTop) { backToTop.classList.toggle('visible', y > 420); }
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  if (backToTop) {
    backToTop.addEventListener('click', function () {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
  }

  /* ------------------------------------------------ Auto-dismiss success flashes */
  document.querySelectorAll('.flash-alert.alert-success').forEach(function (alertEl) {
    window.setTimeout(function () {
      if (window.bootstrap && window.bootstrap.Alert) {
        window.bootstrap.Alert.getOrCreateInstance(alertEl).close();
      }
    }, 6000);
  });
})();
