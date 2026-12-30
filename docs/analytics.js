(() => {
  'use strict';

  const MEASUREMENT_ID = 'G-BZS6WQQHDB';
  const CONSENT_KEY = 'todas-as-vagas-analytics-consent';
  let loaded = false;
  let unsavedRefusal = false;

  window.dataLayer = window.dataLayer || [];
  if (typeof window.gtag !== 'function') {
    window.gtag = function gtag() {
      if (hasConsent()) {
        window.dataLayer.push(arguments);
      }
    };
  }

  function browserOptedOut() {
    return (
      navigator.doNotTrack === '1'
      || window.doNotTrack === '1'
      || navigator.globalPrivacyControl === true
    );
  }

  function readConsent() {
    try {
      return localStorage.getItem(CONSENT_KEY) || '';
    } catch {
      // Não assumir que não há recusa se não for possível ler a escolha.
      return 'unavailable';
    }
  }

  function writeConsent(value) {
    try {
      localStorage.setItem(CONSENT_KEY, value);
      unsavedRefusal = false;
    } catch {
      if (value === 'denied') unsavedRefusal = true;
    }
  }

  function hasConsent() {
    if (browserOptedOut() || unsavedRefusal) return false;
    const value = readConsent();
    return value === '' || value === 'granted';
  }

  function loadGoogleAnalytics() {
    if (loaded || !hasConsent()) return;
    loaded = true;
    const script = document.createElement('script');
    script.async = true;
    script.src = `https://www.googletagmanager.com/gtag/js?id=${MEASUREMENT_ID}`;
    document.head.append(script);
    window.gtag('js', new Date());
    window.gtag('config', MEASUREMENT_ID, { anonymize_ip: true });
  }

  function syncConsentUi() {
    const button = document.querySelector('#analyticsConsentToggle');
    const status = document.querySelector('#analyticsConsentStatus');
    const granted = hasConsent();
    if (status) {
      if (browserOptedOut()) {
        status.textContent = 'Métricas desativadas pela preferência do navegador.';
      } else if (readConsent() === 'unavailable') {
        status.textContent = 'Métricas desativadas. Não foi possível ler sua preferência.';
      } else if (unsavedRefusal) {
        status.textContent = 'Métricas desativadas nesta página. Não foi possível salvar sua escolha.';
      } else {
        status.textContent = granted
          ? 'Google Analytics mede visitas e interações por padrão. Você pode desativar.'
          : 'Métricas de visita desativadas por sua escolha.';
      }
    }
    if (button) {
      button.setAttribute('aria-pressed', String(granted));
      button.textContent = granted ? 'Desativar métricas' : 'Permitir métricas';
      button.disabled = browserOptedOut() || readConsent() === 'unavailable';
      if (browserOptedOut()) {
        button.title = 'Seu navegador sinalizou preferência por não rastreamento (DNT/GPC).';
      }
    }
  }

  function applyPreference() {
    const enabled = hasConsent();
    window[`ga-disable-${MEASUREMENT_ID}`] = !enabled;
    if (enabled) loadGoogleAnalytics();
    syncConsentUi();
  }

  function initConsent() {
    const button = document.querySelector('#analyticsConsentToggle');
    if (button) {
      button.addEventListener('click', () => {
        if (browserOptedOut()) return;
        writeConsent(hasConsent() ? 'denied' : 'granted');
        applyPreference();
      });
    }
    window.addEventListener('storage', (event) => {
      if (event.key === CONSENT_KEY || event.key === null) applyPreference();
    });
    applyPreference();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initConsent);
  } else {
    initConsent();
  }
})();
