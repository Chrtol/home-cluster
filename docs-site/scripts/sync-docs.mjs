// Copies ../docs into Starlight's content folder. Starlight needs a `title` in
// frontmatter, so it is taken from each file's H1 and docs/ stays plain Markdown.
import { cp, mkdir, readdir, readFile, rm, stat, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const site = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const repo = path.resolve(site, '..');
const docs = path.join(repo, 'docs');
const out = path.join(site, 'src/content/docs');
const repoUrl = 'https://github.com/chrtol/home-cluster';

const errors = [];
const isDir = async (p) => (await stat(p).catch(() => null))?.isDirectory() ?? false;
const isFile = async (p) => (await stat(p).catch(() => null))?.isFile() ?? false;

function pageUrl(file) {
  const slug = path
    .relative(docs, file)
    .replace(/\.md$/, '')
    .replace(/(^|\/)README$/, '')
    .toLowerCase();
  return slug ? `/${slug}/` : '/';
}

async function rewriteLink(target, file) {
  if (/^([a-z][a-z0-9+.-]*:|#|\/)/i.test(target)) return target;
  const [, rel, hash] = target.match(/^([^#]*)(#.*)?$/);
  let abs = path.resolve(path.dirname(file), decodeURI(rel));
  if (abs === docs || abs.startsWith(docs + path.sep)) {
    if (await isDir(abs)) abs = path.join(abs, 'README.md');
    if (await isFile(abs)) return abs.endsWith('.md') ? pageUrl(abs) + (hash ?? '') : target;
  } else if (process.env.DOCS_ONLY || (await stat(abs).catch(() => null))) {
    // DOCS_ONLY: the image build has no access to the rest of the repo.
    return `${repoUrl}/blob/main/${path.relative(repo, abs)}${hash ?? ''}`;
  }
  errors.push(`${path.relative(repo, file)}: broken link ${target}`);
  return target;
}

async function convert(file) {
  const lines = (await readFile(file, 'utf8')).split('\n');
  const h1 = lines.findIndex((line) => line.trim() !== '');
  const title = lines[h1]?.match(/^# (.+?)\s*$/)?.[1];
  if (!title) {
    errors.push(`${path.relative(repo, file)}: must start with a "# Title" line`);
    return;
  }

  const body = [];
  let fence = null;
  for (const line of lines.slice(h1 + 1)) {
    const marker = line.match(/^\s*(`{3,}|~{3,})/)?.[1];
    if (marker && !fence) fence = marker;
    else if (marker?.startsWith(fence) && line.trim() === marker) fence = null;
    else if (!fence) {
      let result = '';
      let last = 0;
      for (const m of line.matchAll(/\]\(([^)\s]+)/g)) {
        result += line.slice(last, m.index) + `](${await rewriteLink(m[1], file)}`;
        last = m.index + m[0].length;
      }
      body.push(result + line.slice(last));
      continue;
    }
    body.push(line);
  }

  const rel = path.relative(docs, file);
  const dest = path.join(out, rel.replace(/README\.md$/, 'index.md'));
  const frontmatter = [
    '---',
    `title: ${JSON.stringify(title)}`,
    `editUrl: ${repoUrl}/edit/main/docs/${rel}`,
    '---',
  ];
  await mkdir(path.dirname(dest), { recursive: true });
  await writeFile(dest, [...frontmatter, ...body].join('\n'));
}

await rm(out, { recursive: true, force: true });
const entries = await readdir(docs, { recursive: true, withFileTypes: true });
for (const entry of entries.filter((e) => e.isFile())) {
  const file = path.join(entry.parentPath, entry.name);
  if (file.endsWith('.md')) await convert(file);
  else await cp(file, path.join(out, path.relative(docs, file)));
}

// Without docs/README.md, build a home page that links to every page.
if (!(await isFile(path.join(docs, 'README.md')))) {
  const pages = entries
    .filter((e) => e.isFile() && e.name.endsWith('.md'))
    .map((e) => path.join(e.parentPath, e.name))
    .sort();
  const links = await Promise.all(
    pages.map(async (file) => {
      const title = (await readFile(file, 'utf8')).match(/^# (.+?)\s*$/m)?.[1];
      return `- [${title}](${pageUrl(file)})`;
    }),
  );
  await mkdir(out, { recursive: true });
  await writeFile(
    path.join(out, 'index.md'),
    ['---', 'title: Home Cluster', 'editUrl: false', '---', '', ...links, ''].join('\n'),
  );
}

if (errors.length) {
  console.error(errors.join('\n'));
  process.exit(1);
}
