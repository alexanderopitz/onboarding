// Builds the n8n credentials (plain-text JSON; `n8n import:credentials` stores
// them encrypted in the DB) from environment variables. The file only lives in
// a temporary directory and is deleted afterwards.
// The IDs are fixed because the workflow JSONs reference them.
const need = (k) => {
  const v = process.env[k];
  if (!v || v.length < 24) {
    console.error(`[n8n-credentials] ${k} is missing or too short`);
    process.exit(1);
  }
  return v;
};

const header = (id, name, headerName, value) => ({
  id, name, type: 'httpHeaderAuth', data: { name: headerName, value },
});

const credentials = [
  header('jmlAdApiCred0001', 'JML AD API', 'Authorization', `Bearer ${need('AD_API_TOKEN')}`),
  header('jmlZammadCred001', 'JML Zammad API', 'Authorization', `Token token=${need('ZAMMAD_API_TOKEN')}`),
  // Internal token: only the webhook gateway knows it and adds it after the HMAC check
  header('jmlWebhookCred01', 'JML Webhook (gateway)', 'X-JML-Token', need('JML_WEBHOOK_TOKEN')),
  // Zammad trigger -> approval workflow
  header('jmlZammadHook001', 'JML Zammad webhook (approvals)', 'Authorization', `Bearer ${need('ZAMMAD_WEBHOOK_TOKEN')}`),
  // Grafana alerting -> security alert workflow
  header('jmlAlertHook0001', 'JML Grafana alerts', 'Authorization', `Bearer ${need('ALERT_WEBHOOK_TOKEN')}`),
];

process.stdout.write(JSON.stringify(credentials, null, 2));
