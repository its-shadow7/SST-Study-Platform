import fs from 'node:fs';
import path from 'node:path';

const NOTE_ID_RE = /^[a-z0-9][a-z0-9-]{2,63}$/;

function extractAttrValues(html, attrName) {
  const re = new RegExp(`${attrName}\\s*=\\s*["']([^"']*)["']`, 'gi');
  const values = [];
  let m;
  while ((m = re.exec(html)) !== null) {
    values.push(m[1]);
  }
  return values;
}

function findDuplicates(items) {
  const seen = new Set();
  const dups = new Set();
  for (const item of items) {
    if (seen.has(item)) dups.add(item);
    seen.add(item);
  }
  return Array.from(dups);
}

const QUALITY_SECTIONS = [
  { name: 'learning objectives', pattern: /\blearning\s+objectives?\b/i },
  { name: 'prerequisites', pattern: /\bprerequisites?\b/i },
  { name: 'worked example', pattern: /\bworked\s+examples?\b/i },
  { name: 'misconceptions', pattern: /\b(?:common\s+)?misconceptions?\b/i },
  { name: 'takeaways', pattern: /\b(?:key\s+)?takeaways?\b/i },
  { name: 'references', pattern: /\breferences?\b/i },
];

export function validateLectureDir(lectureDir, expectedId = null, options = {}) {
  const strictQuality = Boolean(options?.strictQuality);
  const errors = [];
  const warnings = [];
  let metadata = null;

  if (!fs.existsSync(lectureDir)) {
    return {
      ok: false,
      errors: [`Lecture directory does not exist: ${lectureDir}`],
      warnings,
      metadata,
    };
  }

  // 1. Validate lecture.json
  const metaPath = path.join(lectureDir, 'lecture.json');
  if (!fs.existsSync(metaPath)) {
    errors.push('Missing lecture.json metadata file.');
  } else {
    try {
      metadata = JSON.parse(fs.readFileSync(metaPath, 'utf8'));
      if (!metadata || typeof metadata !== 'object') {
        errors.push('lecture.json must contain a JSON object.');
      } else {
        if (!metadata.note_id || !NOTE_ID_RE.test(String(metadata.note_id))) {
          errors.push('lecture.json.note_id must match ^[a-z0-9][a-z0-9-]{2,63}$.');
        }
        if (expectedId && metadata.note_id !== expectedId) {
          errors.push(`lecture.json.note_id ("${metadata.note_id}") does not match expected ID "${expectedId}".`);
        }
        if (!metadata.title || typeof metadata.title !== 'string') {
          errors.push('lecture.json.title is required.');
        }
        if (!metadata.subject_code || typeof metadata.subject_code !== 'string') {
          errors.push('lecture.json.subject_code is required.');
        }
        if (!metadata.term || typeof metadata.term !== 'string') {
          errors.push('lecture.json.term is required.');
        }
        if (metadata.bridge_protocol_version !== 1) {
          errors.push('lecture.json.bridge_protocol_version must be 1.');
        }
      }
    } catch (err) {
      errors.push(`Invalid JSON in lecture.json: ${err.message}`);
    }
  }

  // 2. Validate index.html
  const htmlPath = path.join(lectureDir, 'index.html');
  if (!fs.existsSync(htmlPath)) {
    errors.push('Missing index.html entry file.');
  } else {
    const html = fs.readFileSync(htmlPath, 'utf8');
    if (!/<!doctype\s+html>/i.test(html)) {
      errors.push('index.html must start with <!doctype html>.');
    }
    if (!/<meta[^>]+name=["']viewport["']/i.test(html)) {
      errors.push('index.html must include a responsive <meta name="viewport"> tag.');
    }

    const rootMatches = html.match(/data-sst-lecture-root\b/g) || [];
    if (rootMatches.length !== 1) {
      errors.push(`index.html must define exactly one data-sst-lecture-root (found ${rootMatches.length}).`);
    }

    const sectionIds = extractAttrValues(html, 'data-sst-section-id');
    if (sectionIds.length === 0) {
      errors.push('index.html must define at least one data-sst-section-id.');
    }
    if (sectionIds.some((id) => !id.trim())) {
      errors.push('Empty data-sst-section-id attribute found in index.html.');
    }
    const dupSections = findDuplicates(sectionIds);
    if (dupSections.length > 0) {
      errors.push(`Duplicate data-sst-section-id values: ${dupSections.join(', ')}`);
    }

    const blockIds = extractAttrValues(html, 'data-sst-block-id');
    if (blockIds.length === 0) {
      errors.push('index.html must define at least one data-sst-block-id.');
    }
    if (blockIds.some((id) => !id.trim())) {
      errors.push('Empty data-sst-block-id attribute found in index.html.');
    }
    const dupBlocks = findDuplicates(blockIds);
    if (dupBlocks.length > 0) {
      errors.push(`Duplicate data-sst-block-id values: ${dupBlocks.join(', ')}`);
    }

    // Check for external or protocol-relative URLs in script/link/img/video/audio/iframe/source
    const resourceRe =
      /<(?:script|link|img|video|audio|iframe|source)\b[^>]*\b(?:src|href)\s*=\s*["']([^"']+)["'][^>]*>/gi;
    let rm;
    while ((rm = resourceRe.exec(html)) !== null) {
      const ref = rm[1].trim();
      if (/^(?:https?:)?\/\//i.test(ref)) {
        errors.push(`External or protocol-relative URL is forbidden in lecture HTML: "${ref}". Store assets locally.`);
        continue;
      }
      if (ref.startsWith('/') && !ref.startsWith('//')) {
        warnings.push(`Root-relative asset path "${ref}" may break under versioned prefixes; prefer "./assets/...".`);
      }
      if (ref.startsWith('./')) {
        const cleanRef = ref.split('?')[0].split('#')[0];
        const directPath = path.join(lectureDir, cleanRef);
        const publicPath = path.join(lectureDir, 'public', cleanRef);
        if (!fs.existsSync(directPath) && !fs.existsSync(publicPath)) {
          errors.push(`Missing local asset referenced by index.html: "${ref}"`);
        }
      }
    }

    // Check <img> elements for non-empty alt attributes
    const imgRe = /<img\b([^>]*)>/gi;
    let imgMatch;
    while ((imgMatch = imgRe.exec(html)) !== null) {
      const attrs = imgMatch[1];
      const altMatch = attrs.match(/\balt\s*=\s*(?:"([^"]*)"|'([^']*)')/i);
      const altValue = altMatch ? (altMatch[1] ?? altMatch[2] ?? '').trim() : '';
      if (!altValue) {
        const msg = `Image element is missing a non-empty alt attribute: ${imgMatch[0].slice(0, 80)}`;
        if (strictQuality) {
          errors.push(msg);
        } else {
          warnings.push(msg);
        }
      }
    }

    // Check structural pedagogical sections (warnings by default, errors with --strict-quality)
    const strippedHtml = html
      .replace(/<script[\s\S]*?<\/script>/gi, ' ')
      .replace(/<style[\s\S]*?<\/style>/gi, ' ')
      .replace(/<[^>]+>/g, ' ');
    const searchableText = `${sectionIds.join(' ')} ${strippedHtml}`;
    for (const section of QUALITY_SECTIONS) {
      if (!section.pattern.test(searchableText)) {
        const msg = `Lecture HTML is missing structural pedagogical section: "${section.name}".`;
        if (strictQuality) {
          errors.push(msg);
        } else {
          warnings.push(msg);
        }
      }
    }
  }

  // 3. Validate entry script & @sst/lecture-bridge import
  const tsEntry = path.join(lectureDir, 'src', 'main.ts');
  const jsEntry = path.join(lectureDir, 'src', 'main.js');
  const entryPath = fs.existsSync(tsEntry) ? tsEntry : fs.existsSync(jsEntry) ? jsEntry : null;
  if (!entryPath) {
    errors.push('Missing entry script src/main.ts (or src/main.js).');
  } else {
    const entrySrc = fs.readFileSync(entryPath, 'utf8');
    if (!entrySrc.includes('@sst/lecture-bridge')) {
      errors.push(`${path.basename(entryPath)} must import @sst/lecture-bridge.`);
    }
  }

  return {
    ok: errors.length === 0,
    errors,
    warnings,
    metadata,
  };
}
