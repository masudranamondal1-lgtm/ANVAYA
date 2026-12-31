import { call } from './api';
import type { Category, Corpus, Doc, Entity, Method, Names, Project } from './types';

type Toast = { id: number; text: string; bad?: boolean; undo?: () => unknown };

/** What every screen shares. */
export const app = $state({
  ready: false,
  failed: '',
  version: '',
  folder: '',
  settings: { language: 'en', theme_mode: 'Warm Ivory', reading_font_size: 1.15, reading_line_height: 1.8, reading_width: 800 } as Record<string, any>,
  page: 'library',
  params: {} as Record<string, any>,
  visit: 0,
  doc: '' as string,
  scope: 'all',
  projects: [] as Project[],
  corpora: [] as Corpus[],
  documents: [] as Doc[],
  entities: [] as Entity[],
  categories: [] as Category[],
  methods: {} as Record<string, Method>,
  toasts: [] as Toast[],
});

let themes: Record<string, Record<string, string>> = {};
let phrases: Record<string, string> = {};
let categoriesBn: Record<string, string> = {};
export const themeNames = () => Object.keys(themes);
export const themeIndex = () => Math.max(0, themeNames().indexOf(app.settings.theme_mode));

// ---------------------------------------------------------------- language
const DIGITS = '০১২৩৪৫৬৭৮৯';
export const num = (n: number | string) =>
  app.settings.language === 'bn' ? String(n).replace(/\d/g, (d) => DIGITS[+d]) : typeof n === 'number' ? n.toLocaleString('en') : n;
/** A phrase of the interface; the English text is the key (locales/phrases.bn.json). */
export function tr(text: string, values: Record<string, string | number> = {}): string {
  const found = app.settings.language === 'bn' ? (phrases[text] ?? text) : text;
  return found.replace(/\{(\w+)\}/g, (all, k) => (k in values ? (typeof values[k] === 'number' ? num(values[k]) : String(values[k])) : all));
}
export const label = (names: Names | undefined): string => (!names ? '' : typeof names === 'string' ? names : (names[app.settings.language] ?? names.en ?? Object.values(names)[0]));
export const categoryName = (name: string | null) => (!name ? '—' : app.settings.language === 'bn' ? (categoriesBn[name] ?? name) : name);

export function valueName(methodId: string, category: string, value: string): string {
  const c = app.methods[methodId]?.categories.find((x) => x.key === category);
  return label(c?.values?.find((v) => v.key === value)?.name) || value;
}
export function featureName(methodId: string, category: string, value: string): string {
  const c = app.methods[methodId]?.categories.find((x) => x.key === category);
  return `${label(c?.name) || category}: ${valueName(methodId, category, value)}`;
}

// ---------------------------------------------------------------- messages
let next = 1;
export function say(text: string, extra: Partial<Toast> = {}) {
  const t = { id: next++, text, ...extra };
  app.toasts = [...app.toasts.slice(-1), t];     // never more than two: they lie over the panel
  setTimeout(() => dismiss(t.id), extra.undo || extra.bad ? 9000 : 4000);
}
export const dismiss = (id: number) => (app.toasts = app.toasts.filter((t) => t.id !== id));
/** Run something; show its error instead of failing silently. Returns undefined if it failed. */
export async function attempt<T>(work: () => Promise<T>): Promise<T | undefined> {
  try {
    return await work();
  } catch (e) {
    say(tr((e as Error).message), { bad: true });
    return undefined;
  }
}

// ---------------------------------------------------------------- moving about
export function go(page: string, params: Record<string, any> = {}) {
  if (params.doc) app.doc = params.doc;
  app.params = params;
  app.page = page;
  app.visit++;
}
export const openPassage = (doc: string, pid: string | null) => go('reader', { doc, pid });

// ---------------------------------------------------------------- loading
export function applySettings() {
  const c = themes[app.settings.theme_mode] ?? Object.values(themes)[0];
  const root = document.documentElement;
  for (const [k, v] of Object.entries(c)) root.style.setProperty(`--${k.replaceAll('_', '-')}`, v);
  root.style.colorScheme = c.base;
  root.lang = app.settings.language;
}
export async function saveSettings(values: Record<string, any>) {
  Object.assign(app.settings, values);
  applySettings();
  const saved = await attempt(() => call('save_settings', { values }));
  if (saved) Object.assign(app.settings, saved);
}
export async function loadLibrary() {
  const l = await call('library');
  app.projects = l.projects;
  app.corpora = l.corpora;
  const times = new Map<string, number>();
  for (const d of l.documents) times.set(d.title, (times.get(d.title) ?? 0) + 1);
  app.documents = l.documents.map((d: Doc) => ({ ...d, label: times.get(d.title)! > 1 ? `${d.title} (${d.doc_id})` : d.title }));
  if (!app.documents.some((d) => d.doc_id === app.doc)) app.doc = app.documents[0]?.doc_id ?? '';
  if (app.scope !== 'all' && !scopeDocs().length) app.scope = 'all';
}
export async function loadEntities() {
  const e = await call('entities');
  app.entities = e.entities;
  app.categories = e.categories;
}
export async function loadMethods() {
  const m = await call('methods');
  app.methods = Object.fromEntries(m.methods.map((x: Method) => [x.id, x]));
  for (const n of m.notes) say(tr('A method file could not be used: {note}', { note: n }), { bad: true });
}
export async function start() {
  const b = await call('boot');
  themes = b.themes;
  phrases = b.phrases;
  categoriesBn = b.categories_bn;
  app.version = b.version;
  app.folder = b.folder;
  Object.assign(app.settings, b.settings);
  applySettings();
  await Promise.all([loadLibrary(), loadEntities(), loadMethods()]);
  app.ready = true;
}

/** The texts chosen under "Texts": all, p:<project>, c:<corpus> or d:<document>. */
export function scopeDocs(): string[] {
  const [kind, id] = app.scope.split(':');
  const corpora = app.corpora.filter((c) => String(c.project_id) === id).map((c) => c.corpus_id);
  return app.documents
    .filter((d) => kind === 'all' || (kind === 'd' ? d.doc_id === id : kind === 'c' ? String(d.corpus_id) === id : corpora.includes(d.corpus_id ?? -1)))
    .map((d) => d.doc_id);
}
export const docTitle = (id: string) => app.documents.find((d) => d.doc_id === id)?.label ?? id;
