'use strict';

function asObject(value) {
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
}

function hasValidTenantListing(value) {
  const data = asObject(value);
  return typeof data.tenantName === 'string' && Boolean(data.tenantName.trim()) && Array.isArray(data.jobsPage);
}

function resolvedTenantIdentity(payload) {
  const root = asObject(payload);
  if (root.__error) return { tenantId: '', status: '', active: false };

  const data = asObject(root.data);
  const config = asObject(root.config || data.config);
  const tenant = asObject(root.tenant || data.tenant || config.tenant);
  const configTenant = asObject(config.tenant);
  const subdomain = asObject(root.subdomain || data.subdomain || config.subdomain);
  const sources = [tenant, configTenant, config, subdomain, data, root];
  const rawStatus = sources.map(item => item.status).find(value => value != null && String(value).trim());
  const status = String(rawStatus || '').trim().toLowerCase();
  const candidates = [
    subdomain.tenantId, subdomain.tenant_id, subdomain.id,
    tenant.tenantId, tenant.tenant_id, tenant.id,
    configTenant.tenantId, configTenant.tenant_id, configTenant.id,
    config.tenantId, config.tenant_id,
    data.tenantId, data.tenant_id, data.id,
    root.tenantId, root.tenant_id, root.id
  ];
  const tenantId = candidates
    .map(value => String(value || '').trim())
    .find(value => /^[a-z0-9][a-z0-9-]{1,99}$/i.test(value)) || '';

  return { tenantId, status, active: status === 'active' };
}

async function fetchTenantListing(slug, options) {
  const { api, resolveApi, headers, fetchJson } = options;
  const first = await fetchJson(api, { ...headers, 'X-Tenant': slug });
  if (!first || !first.__error) {
    return { data: first, tenantId: slug, resolvedAlias: false };
  }

  const status = Number(first.__status) || 0;
  if (status !== 404) {
    let tenantId = slug;
    if (status === 0 || status === 408 || status === 429 || status >= 500) {
      try {
        const config = await fetchJson(resolveApi + encodeURIComponent(slug), headers);
        const identity = resolvedTenantIdentity(config);
        if (identity.active && identity.tenantId) tenantId = identity.tenantId;
      } catch {}
    }
    return { data: first, tenantId, resolvedAlias: false };
  }

  const config = await fetchJson(resolveApi + encodeURIComponent(slug), headers);
  const identity = resolvedTenantIdentity(config);
  if (!identity.active || !identity.tenantId || identity.tenantId.toLowerCase() === slug.toLowerCase()) {
    return { data: first, tenantId: slug, resolvedAlias: false };
  }

  const retry = await fetchJson(api, { ...headers, 'X-Tenant': identity.tenantId });
  return { data: retry, tenantId: identity.tenantId, resolvedAlias: true };
}

function deduplicateTenants(tenants) {
  const byTenantId = new Map();
  for (const tenant of tenants) {
    const key = String(tenant.tenantId || tenant.slug || '').toLowerCase();
    if (!key) continue;
    const previous = byTenantId.get(key);
    if (!previous) {
      byTenantId.set(key, tenant);
      continue;
    }
    const previousIsCanonicalSlug = String(previous.slug || '').toLowerCase() === key;
    const currentIsCanonicalSlug = String(tenant.slug || '').toLowerCase() === key;
    if (previousIsCanonicalSlug && !currentIsCanonicalSlug) byTenantId.set(key, tenant);
  }
  return [...byTenantId.values()];
}

function cachedJobsForFailedTenants(previousJobs, failedTenants, currentJobs, successfulTenantIds = []) {
  const currentIds = new Set(currentJobs.map(job => String(job && job.id || '')));
  const successful = new Set(successfulTenantIds.map(value => String(value || '').trim().toLowerCase()));
  const failedIdentifiers = new Set();
  for (const tenant of failedTenants) {
    const identities = [tenant.slug, tenant.tenantId]
      .map(value => String(value || '').trim().toLowerCase())
      .filter(Boolean);
    if (identities.some(value => successful.has(value))) continue;
    for (const value of identities) {
      const identifier = String(value || '').trim().toLowerCase();
      if (identifier) failedIdentifiers.add(identifier);
    }
  }
  if (!failedIdentifiers.size) return [];

  return previousJobs.filter(job => {
    if (!job || typeof job !== 'object' || !job.id || currentIds.has(String(job.id))) return false;
    const idPrefix = String(job.id).split(':', 1)[0].toLowerCase();
    let publicSlug = '';
    try {
      const parsed = new URL(job.careerPage || job.url);
      const match = parsed.hostname.match(/^([a-z0-9-]+)\.inhire\.app$/i);
      if (match) publicSlug = match[1].toLowerCase();
    } catch {}
    if (successful.has(idPrefix) || (publicSlug && successful.has(publicSlug))) return false;
    return failedIdentifiers.has(idPrefix) || (publicSlug && failedIdentifiers.has(publicSlug));
  });
}

module.exports = {
  cachedJobsForFailedTenants,
  deduplicateTenants,
  fetchTenantListing,
  hasValidTenantListing,
  resolvedTenantIdentity
};
