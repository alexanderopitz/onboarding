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

const credentials = [
  {
    id: 'jmlAdApiCred0001',
    name: 'JML AD API',
    type: 'httpHeaderAuth',
    data: { name: 'Authorization', value: `Bearer ${need('AD_API_TOKEN')}` },
  },
  {
    id: 'jmlZammadCred001',
    name: 'JML Zammad API',
    type: 'httpHeaderAuth',
    data: { name: 'Authorization', value: `Token token=${need('ZAMMAD_API_TOKEN')}` },
  },
  {
    id: 'jmlWebhookCred01',
    name: 'JML Webhook (HR system)',
    type: 'httpHeaderAuth',
    data: { name: 'X-JML-Token', value: need('JML_WEBHOOK_TOKEN') },
  },
];

process.stdout.write(JSON.stringify(credentials, null, 2));
