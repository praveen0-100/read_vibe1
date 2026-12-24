import { describe, expect, it } from 'vitest';
import { parseBlock, spokenText, splitParagraphs, translatable } from '../lib/blocks';

const ID = 'a'.repeat(32);
const TABLE = '| Name | Price |\n| --- | --- |\n| Tea \\| milk | 20 |\n| Coffee |  |';

describe('blocks in chapter text', () => {
  it('reads pictures, tables and equations', () => {
    expect(parseBlock(`![A map](asset:${ID}#640x480)`)).toMatchObject({ kind: 'image', caption: 'A map', id: ID, width: 640, height: 480 });
    expect(parseBlock(`![](asset:${ID})`)).toMatchObject({ kind: 'image', caption: '', width: null });
    expect(parseBlock(TABLE).rows).toEqual([['Name', 'Price'], ['Tea | milk', '20'], ['Coffee', '']]);
    expect(parseBlock('$$ x^2 $$')).toEqual({ kind: 'equation', latex: 'x^2' });
  });
  it('leaves ordinary text alone', () => {
    for (const p of ['Plain words.', '| just a pipe', '$$', '![web](https://x.y/z.png)', '']) expect(parseBlock(p)).toBeNull();
  });
  it('keeps paragraph numbers and table lines', () => {
    const ps = splitParagraphs(`One\nline.\n\n${TABLE}\n\nThree.`);
    expect(ps).toEqual(['One line.', TABLE, 'Three.']);
  });
  it('announces blocks instead of reading them out', () => {
    expect(spokenText(`![A map](asset:${ID})`)).toBe('Picture: A map');
    expect(spokenText(`![](asset:${ID})`)).toBe('');
    expect(spokenText(TABLE, 'ta')).toMatch(/அட்டவணை/);
    expect(spokenText(TABLE, 'fr')).toBe('');
    expect(spokenText('Hello.')).toBe('Hello.');
  });
  it('translates words but not numbers, and rebuilds the same shape', () => {
    const t = translatable(TABLE);
    expect(t.texts).toEqual(['Name', 'Price', 'Tea | milk', 'Coffee']);
    const built = t.build(t.texts.map((x) => x.toUpperCase()));
    expect(parseBlock(built).rows).toEqual([['NAME', 'PRICE'], ['TEA | MILK', '20'], ['COFFEE', '']]);
    expect(translatable('## Title').build(['Titre'])).toBe('## Titre');
    expect(translatable('$$ x $$').texts).toEqual([]);
    expect(translatable(`![A map](asset:${ID}#1x2)`).build(['Une [carte]'])).toBe(`![Une carte](asset:${ID}#1x2)`);
  });
});
