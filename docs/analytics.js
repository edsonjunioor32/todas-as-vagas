(() => {
  'use strict';

  const MEASUREMENT_ID = 'G-BZS6WQQHDB';
  const CONSENT_KEY = 'todas-as-vagas-analytics-consent';
  let loaded = false;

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
      return '';
    }
  }

  function writeConsent(value) {
    try {
      localStorage.setItem(CONSENT_KEY, value);
    } catch {
      // Storage indisponível em modo restrito; mantém escolha apenas na sessão.
    }
  }

  function hasConsent() {
    if (browserOptedOut()) return false;
    // Coleta por padrão (decisão do Edson, 2026-12-30); só a recusa
    // salva do visitante ('denied') ou DNT/GPC do navegador bloqueiam.
    return readConsent() !== 'denied';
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
      status.textContent = granted
        ? 'Métricas anônimas de visita ativadas por padrão; você pode desativar.'
        : 'Métricas de visita desativadas por sua escolha.';
    }
    if (button) {
      button.setAttribute('aria-pressed', String(granted));
      button.textContent = granted ? 'Desativar métricas' : 'Permitir métricas';
      button.disabled = browserOptedOut();
      if (browserOptedOut()) {
        button.title = 'Seu navegador sinalizou preferência por não rastreamento (DNT/GPC).';
      }
    }
  }

  function initConsent() {
    const button = document.querySelector('#analyticsConsentToggle');
    if (button) {
      button.addEventListener('click', () => {
        const next = hasConsent() ? 'denied' : 'granted';
        writeConsent(next);
        if (next === 'granted') {
          window[`ga-disable-${MEASUREMENT_ID}`] = false;
          loadGoogleAnalytics();
        } else {
          window[`ga-disable-${MEASUREMENT_ID}`] = true;
        }
        syncConsentUi();
      });
    }
    syncConsentUi();
    if (hasConsent()) loadGoogleAnalytics();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initConsent);
  } else {
    initConsent();
  }
})();
