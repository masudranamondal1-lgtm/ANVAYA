/** Requests to the local service. An error carries the service's own sentence, ready to show. */
async function answer(r: Response): Promise<any> {
  const body = await r.json().catch(() => ({ error: `${r.status} ${r.statusText}` }));
  if (!r.ok || body.error) throw new Error(body.error ?? 'No answer.');
  return body.data;
}
const post = (path: string, body: BodyInit) => fetch(path, { method: 'POST', headers: { 'X-Anvaya': '1' }, body }).then(answer);

export const call = <T = any>(name: string, args: object = {}): Promise<T> => post(`/api/${name}`, JSON.stringify(args));
export const upload = (file: File, pages: boolean) => post(`/upload?name=${encodeURIComponent(file.name)}&pages=${pages ? 1 : 0}`, file);
export const bringDatabase = (file: File) => post('/database', file);
export const oldPages = (): Promise<string> => post('/pages', '');
export function download(name: string, args: object = {}) {
  const a = document.createElement('a');
  a.href = `/file/${name}?q=${encodeURIComponent(JSON.stringify(args))}`;
  a.download = '';
  a.click();
}
