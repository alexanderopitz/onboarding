// Erzeugt die n8n-Credentials (Klartext-JSON, wird von `n8n import:credentials`
// verschluesselt in der DB abgelegt) aus Umgebungsvariablen. Die Datei landet
// nur in einem temporaeren Verzeichnis und wird danach geloescht.
// Die IDs sind fest, weil die Workflow-JSONs sie referenzieren.
const need = (k) => {
  const v = process.env[k];
  if (!v || v.length < 24) {
    console.error(`[n8n-credentials] ${k} fehlt oder ist zu kurz`);
    process.exit(1);
  }
  return v;
};

const credentials = [
  {
    id: 'jmlAdApiCred0001',
    name: 'JML AD-API',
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
    name: 'JML Webhook (HR-System)',
    type: 'httpHeaderAuth',
    data: { name: 'X-JML-Token', value: need('JML_WEBHOOK_TOKEN') },
  },
];

process.stdout.write(JSON.stringify(credentials, null, 2));
