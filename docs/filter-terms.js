(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = api;
  } else {
    root.TodasAsVagasFilterTerms = api;
  }
})(globalThis, function () {
  'use strict';

  function normalize(value) {
    return String(value || '')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .trim();
  }

  function parseExcludedTerms(value) {
    return [...new Set(String(value || '')
      .split(',')
      .map(normalize)
      .filter(Boolean))];
  }

  function matchesNormalizedExcludedTerm(normalizedText, terms) {
    if (!normalizedText || !Array.isArray(terms) || terms.length === 0) return false;
    return terms.some(term => normalizedText.includes(term));
  }

  function matchesExcludedTerm(searchableText, terms) {
    if (!Array.isArray(terms) || terms.length === 0) return false;
    return matchesNormalizedExcludedTerm(normalize(searchableText), terms);
  }

  return Object.freeze({
    parseExcludedTerms,
    matchesExcludedTerm,
    matchesNormalizedExcludedTerm
  });
});
