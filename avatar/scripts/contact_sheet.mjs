#!/usr/bin/env node
// Combines PNGs into one labelled grid.
// Usage: node avatar/scripts/contact_sheet.mjs out.png [--cols N] [--cell PX] a.png b.png ...
// Each cell is the image fitted into a PX square (default 256) on a dark grey
// background, with its file name (without extension) printed underneath.
import { basename, extname } from 'node:path';
import sharp from 'sharp';

const LABEL_H = 30;
const BG = { r: 40, g: 40, b: 44, alpha: 1 };

function usage(message) {
  if (message) console.error(`contact_sheet: ${message}`);
  console.error('usage: node contact_sheet.mjs out.png [--cols N] [--cell PX] a.png b.png ...');
  process.exit(2);
}

function parse(argv) {
  const [out, ...rest] = argv;
  if (!out || !out.endsWith('.png')) usage('first argument must be the output .png');
  let cols = null;
  let cell = 256;
  const inputs = [];
  for (let i = 0; i < rest.length; i++) {
    const a = rest[i];
    if (a === '--cols') cols = Number(rest[++i]);
    else if (a === '--cell') cell = Number(rest[++i]);
    else inputs.push(a);
  }
  if (inputs.length === 0) usage('no input PNGs');
  if (cols !== null && (!Number.isInteger(cols) || cols < 1)) usage('--cols must be a positive integer');
  if (!Number.isInteger(cell) || cell < 32) usage('--cell must be an integer >= 32');
  if (cols === null) cols = Math.ceil(Math.sqrt(inputs.length));
  return { out, cols, cell, inputs };
}

function escapeXml(s) {
  return s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' })[c]);
}

function labelSvg(text, width) {
  return Buffer.from(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${LABEL_H}">` +
      `<rect width="100%" height="100%" fill="rgb(${BG.r},${BG.g},${BG.b})"/>` +
      `<text x="${width / 2}" y="21" font-family="sans-serif" font-size="16" fill="#eee" ` +
      `text-anchor="middle">${escapeXml(text)}</text></svg>`,
  );
}

async function main() {
  const { out, cols, cell, inputs } = parse(process.argv.slice(2));
  const rows = Math.ceil(inputs.length / cols);
  const cellH = cell + LABEL_H;
  const width = cols * cell;
  const height = rows * cellH;

  const layers = [];
  for (let i = 0; i < inputs.length; i++) {
    const file = inputs[i];
    const img = await sharp(file)
      .resize(cell, cell, { fit: 'contain', background: BG })
      .flatten({ background: BG })
      .png()
      .toBuffer();
    const x = (i % cols) * cell;
    const y = Math.floor(i / cols) * cellH;
    const label = basename(file, extname(file));
    layers.push({ input: img, left: x, top: y });
    layers.push({ input: labelSvg(label, cell), left: x, top: y + cell });
  }

  await sharp({ create: { width, height, channels: 3, background: BG } })
    .composite(layers)
    .png()
    .toFile(out);
  console.log(`contact_sheet: wrote ${out} (${inputs.length} images, ${cols} cols, ${width}x${height})`);
}

main().catch((err) => {
  console.error(`contact_sheet: ${err.message}`);
  process.exit(1);
});
