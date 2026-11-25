import { describe, it, expect } from 'vitest';
import { naturalSortCompare, naturalSortFiles } from '@/utils/naturalSort';

describe('naturalSort', () => {
  it('sorts page2 before page10 correctly', () => {
    expect(naturalSortCompare('page2.png', 'page10.png')).toBeLessThan(0);
    expect(naturalSortCompare('page10.png', 'page2.png')).toBeGreaterThan(0);
  });

  it('sorts an array of file objects in natural order', () => {
    const files = [
      { name: 'page10.png' },
      { name: 'page1.png' },
      { name: 'page20.png' },
      { name: 'page2.png' },
      { name: 'page3.jpg' },
    ];

    const sorted = naturalSortFiles(files);
    expect(sorted.map((f) => f.name)).toEqual([
      'page1.png',
      'page2.png',
      'page3.jpg',
      'page10.png',
      'page20.png',
    ]);
  });
});

