// Laeuft IM n8n-Container (per stdin): exportiert alle JML-Workflows und entfernt
// instanzspezifische Felder (Owner/Projekt, Zeitstempel, Versionszaehler), damit
// die JSONs ohne persoenliche Daten versioniert und geteilt werden koennen.
const { execSync } = require('child_process');
const fs = require('fs');

const RAW = '/tmp/jml-export-raw';
const OUT = '/tmp/jml-export';
const FILES = {
  jmlErrorHandler1: '00-jml-fehlerbehandlung.json',
  jmlJoinerFlow001: '01-jml-joiner.json',
  jmlMoverFlow0001: '02-jml-mover.json',
  jmlLeaverFlow001: '03-jml-leaver.json',
};
const DROP = ['createdAt', 'updatedAt', 'shared', 'activeVersionId', 'versionCounter', 'triggerCount',
  'versionMetadata', 'staticData', 'isArchived', 'sourceWorkflowId', 'nodeGroups', 'meta', 'description'];

fs.rmSync(RAW, { recursive: true, force: true });
fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });
execSync(`n8n export:workflow --all --separate --pretty --output=${RAW}/`, { stdio: 'ignore' });

for (const file of fs.readdirSync(RAW)) {
  const wf = JSON.parse(fs.readFileSync(`${RAW}/${file}`, 'utf8'));
  const target = FILES[wf.id];
  if (!target) continue; // nur JML-Workflows
  for (const k of DROP) delete wf[k];
  wf.tags = [];
  fs.writeFileSync(`${OUT}/${target}`, JSON.stringify(wf, null, 2) + '\n');
  console.log(`exportiert: ${target}`);
}
