import { copyFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
export default class EvidenceReporter {
  onTestEnd(test, result) {
    if (result.status !== 'passed') return;
    for (const attachment of result.attachments) {
      if (attachment.body && ['region-parity.json', 'atlas-label-framing.json'].includes(attachment.name)) {
        const data = JSON.parse(attachment.body.toString());
        const name = attachment.name === 'region-parity.json' ? `region-parity-${data.viewport.width}.json` : attachment.name;
        writeFileSync(path.resolve('docs/design/atlas-v2/lighting-motion', name), JSON.stringify(data, null, 2) + '\n');
      }
      if (attachment.path && attachment.name.includes('first')) copyFileSync(attachment.path, path.resolve('docs/design/atlas-v2/lighting-motion', path.basename(attachment.path)));
    }
  }
}
