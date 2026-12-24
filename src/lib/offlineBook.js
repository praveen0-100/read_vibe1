// Saves a whole book on this device: its text, highlights and bookmarks, and its pictures.
import { api, fetchBlob } from '../api/client';
import { parseBlock, splitParagraphs } from './blocks';
import { keepKatex } from './equations';
import { offline } from './offline';

export async function saveBookOffline(docId) {
  const pkg = await api.documents.package(docId);
  const queue = [...(pkg.assets || [])];
  const worker = async () => {
    for (let a = queue.shift(); a; a = queue.shift()) {
      if (!(await offline.asset(docId, a.id))) await offline.saveAsset(docId, a.id, await fetchBlob(`/documents/${docId}/assets/${a.id}`)); // eslint-disable-line no-await-in-loop
    }
  };
  const hasEquations = (pkg.chapters || []).some((c) => splitParagraphs(c.content).some((p) => parseBlock(p)?.kind === 'equation'));
  await Promise.all([worker(), worker(), worker(), hasEquations && keepKatex()]);
  return offline.save(pkg); // last, so a book is only listed as saved once every picture is here
}
