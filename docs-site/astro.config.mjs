import { readdirSync } from 'node:fs';
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';

// Built from the files in docs/, so new pages and folders need no change here.
const content = new URL('./src/content/docs/', import.meta.url);
const entries = readdirSync(content, { withFileTypes: true }).sort((a, b) =>
  a.name.localeCompare(b.name),
);
const pages = entries
  .filter((entry) => entry.isFile() && entry.name.endsWith('.md') && entry.name !== 'index.md')
  .map((entry) => ({ slug: entry.name.replace(/\.md$/, '').toLowerCase() }));
const sections = entries
  .filter((entry) => entry.isDirectory())
  .map(({ name }) => ({
    label: name[0].toUpperCase() + name.slice(1).replaceAll('-', ' '),
    items: [{ autogenerate: { directory: name } }],
  }));

export default defineConfig({
  integrations: [
    starlight({
      title: 'Home Cluster',
      customCss: ['./src/styles/custom.css'],
      social: [
        { icon: 'github', label: 'GitHub', href: 'https://github.com/chrtol/home-cluster' },
      ],
      sidebar: [{ label: 'Home', link: '/' }, ...pages, ...sections],
    }),
  ],
});
